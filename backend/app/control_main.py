"""
Control API
The always-on, lightweight, public-facing API.
Runs on a tiny EC2 instance (t3.micro/t4g.micro) or could be Lambda.

Responsibilities:
  - API-key auth
  - Accept image uploads → S3
  - Wake the GPU worker instance on demand
  - Forward the job to the GPU worker once it's reachable
  - Let the frontend poll job status from DynamoDB
  - Serve presigned result URLs

This process does NOT do any AI inference itself.
"""

import logging
import time
import threading
from typing import List, Optional

from fastapi import FastAPI, HTTPException, Header, Form, Depends
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
import httpx

from app.settings import settings
from app.services.s3_storage import S3Storage
from app.services.job_store import JobStore, JobRecord
from app.services.ec2_manager import EC2Manager

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger("frs.control")

app = FastAPI(title="Face Reconstruction Studio — Control API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # tighten to your CloudFront domain in production
    allow_methods=["*"],
    allow_headers=["*"],
)

storage = S3Storage(bucket=settings.aws.s3_bucket, region=settings.aws.region)
job_store = JobStore(table_name=settings.aws.jobs_table, region=settings.aws.region)

import os
GPU_INSTANCE_ID = os.environ.get("GPU_INSTANCE_ID", "")
WORKER_PORT = int(os.environ.get("WORKER_PORT", "8001"))

ec2_manager: Optional[EC2Manager] = (
    EC2Manager(GPU_INSTANCE_ID, region=settings.aws.region) if GPU_INSTANCE_ID else None
)


def require_api_key(x_api_key: str = Header(default="")):
    """Single-user auth — shared secret passed in a header."""
    if not settings.aws.api_key:
        # No key configured — allow (useful for local dev). In prod, always set API_KEY.
        return
    if x_api_key != settings.aws.api_key:
        raise HTTPException(status_code=401, detail="Invalid or missing API key")


class CreateJobResponse(BaseModel):
    job_id: str
    upload_urls: dict  # {"target": presigned_url, "reference_0": ..., ...}


class JobStatusResponse(BaseModel):
    job_id: str
    status: str
    progress_pct: int
    progress_message: str
    result_url: Optional[str] = None
    error: Optional[str] = None
    metrics: Optional[dict] = None


class StartProcessingRequest(BaseModel):
    mode: str
    num_references: int
    identity_strength: float = 0.85
    realism_strength: float = 0.75
    restoration_strength: float = 0.70
    blend_strength: float = 0.80
    num_steps: int = 30
    seed: int = -1


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/jobs", response_model=CreateJobResponse, dependencies=[Depends(require_api_key)])
def create_job(num_references: int = Form(...)):
    """
    Create a new job and return presigned S3 upload URLs for the target
    image and each reference image. The frontend uploads directly to S3
    using these URLs (no image bytes pass through this API).
    """
    job_id = S3Storage.new_job_id()

    target_key = S3Storage.job_key(job_id, "target", "target.png")
    upload_urls = {
        "target": storage.presigned_put_url(target_key, "image/png",
                                             settings.aws.presigned_url_ttl)
    }
    for i in range(num_references):
        ref_key = S3Storage.job_key(job_id, "references", f"ref_{i}.png")
        upload_urls[f"reference_{i}"] = storage.presigned_put_url(
            ref_key, "image/png", settings.aws.presigned_url_ttl
        )

    job_store.create(JobRecord(job_id=job_id, status="pending",
                                progress_message="Waiting for uploads"))
    logger.info("Created job %s with %d reference slot(s)", job_id, num_references)

    return CreateJobResponse(job_id=job_id, upload_urls=upload_urls)


@app.post("/jobs/{job_id}/start", dependencies=[Depends(require_api_key)])
def start_processing(job_id: str, req: StartProcessingRequest):
    """
    Called once the frontend has finished uploading images directly to S3.
    Wakes the GPU instance (if needed) and dispatches the job to it.
    """
    existing = job_store.get(job_id)
    if existing is None:
        raise HTTPException(status_code=404, detail="Job not found")

    if ec2_manager is None:
        raise HTTPException(status_code=500, detail="GPU_INSTANCE_ID not configured on server")

    job_store.update(
        job_id,
        status="starting_instance",
        progress_pct=1,
        progress_message="Waking up GPU instance…",
        mode=req.mode,
        params={
            "identity_strength": req.identity_strength,
            "realism_strength": req.realism_strength,
            "restoration_strength": req.restoration_strength,
            "blend_strength": req.blend_strength,
            "num_steps": req.num_steps,
            "seed": req.seed,
        },
    )

    reference_keys = [
        S3Storage.job_key(job_id, "references", f"ref_{i}.png")
        for i in range(req.num_references)
    ]
    target_key = S3Storage.job_key(job_id, "target", "target.png")

    # Kick off start + dispatch in a background thread so this endpoint returns instantly
    threading.Thread(
        target=_wake_and_dispatch,
        args=(job_id, req, reference_keys, target_key),
        daemon=True,
    ).start()

    return {"status": "starting", "job_id": job_id}


def _wake_and_dispatch(job_id: str, req: StartProcessingRequest,
                        reference_keys: List[str], target_key: str):
    """Background thread: ensure GPU instance is up, then POST the job to its worker API."""
    try:
        state = ec2_manager.ensure_running()
        logger.info("Instance state for job %s: %s", job_id, state)

        if state != "running":
            job_store.update(job_id, progress_message="Starting GPU instance (this can take ~60-90s)…")
            ok = ec2_manager.wait_until_running(timeout_s=180)
            if not ok:
                job_store.set_failed(job_id, "Timed out waiting for GPU instance to start")
                return

        ip = ec2_manager.get_public_ip()
        if not ip:
            job_store.set_failed(job_id, "GPU instance has no public IP")
            return

        # Wait for the worker FastAPI process to respond to /health
        # (it may still be loading models even though the EC2 instance is "running")
        job_store.update(job_id, progress_message="Waiting for AI models to load…")
        worker_url = f"http://{ip}:{WORKER_PORT}"
        if not _wait_for_worker_health(worker_url, timeout_s=180):
            job_store.set_failed(job_id, "GPU worker did not become healthy in time")
            return

        # Dispatch the actual job
        payload = {
            "job_id": job_id,
            "mode": req.mode,
            "reference_keys": reference_keys,
            "target_key": target_key,
            "identity_strength": req.identity_strength,
            "realism_strength": req.realism_strength,
            "restoration_strength": req.restoration_strength,
            "blend_strength": req.blend_strength,
            "num_steps": req.num_steps,
            "seed": req.seed,
        }
        with httpx.Client(timeout=10.0) as client:
            resp = client.post(f"{worker_url}/jobs", json=payload)
            resp.raise_for_status()

        logger.info("Dispatched job %s to worker at %s", job_id, worker_url)

    except Exception as e:
        logger.exception("Failed to wake/dispatch job %s", job_id)
        job_store.set_failed(job_id, f"Dispatch error: {e}")


def _wait_for_worker_health(worker_url: str, timeout_s: int = 180, poll_interval_s: int = 3) -> bool:
    deadline = time.time() + timeout_s
    with httpx.Client(timeout=5.0) as client:
        while time.time() < deadline:
            try:
                resp = client.get(f"{worker_url}/health")
                if resp.status_code == 200:
                    return True
            except Exception:
                pass
            time.sleep(poll_interval_s)
    return False


@app.get("/jobs/{job_id}", response_model=JobStatusResponse, dependencies=[Depends(require_api_key)])
def get_job_status(job_id: str):
    """Polled by the frontend to show progress and retrieve the final result URL."""
    record = job_store.get(job_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Job not found")

    result_url = None
    if record.get("status") == "completed" and record.get("result_key"):
        result_url = storage.presigned_get_url(
            record["result_key"], settings.aws.presigned_url_ttl
        )

    return JobStatusResponse(
        job_id=job_id,
        status=record.get("status", "unknown"),
        progress_pct=record.get("progress_pct", 0),
        progress_message=record.get("progress_message", ""),
        result_url=result_url,
        error=record.get("error"),
        metrics=record.get("metrics"),
    )


@app.delete("/jobs/{job_id}", dependencies=[Depends(require_api_key)])
def delete_job(job_id: str):
    """Clean up S3 assets and the DynamoDB record for a job."""
    storage.delete_prefix(f"jobs/{job_id}/")
    job_store.delete(job_id)
    return {"status": "deleted", "job_id": job_id}


@app.get("/instance/status", dependencies=[Depends(require_api_key)])
def instance_status():
    """Lets the frontend show 'GPU instance: running/stopped' in the UI."""
    if ec2_manager is None:
        return {"state": "not_configured"}
    return {"state": ec2_manager.get_state()}

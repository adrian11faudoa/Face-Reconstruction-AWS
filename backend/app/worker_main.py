"""
GPU Worker API
Runs ON the EC2 GPU instance. Receives a job from the control API,
pulls images from S3, runs the AI pipeline, pushes the result back to S3,
and updates DynamoDB job status directly.

This process is started by systemd when the instance boots (see infra/modules/compute)
and is only reachable from the control API's security group — not public.
"""

import logging
import threading
import traceback
from contextlib import asynccontextmanager
from typing import Optional

from fastapi import FastAPI, BackgroundTasks
from pydantic import BaseModel

from app.settings import settings
from app.core_ai.pipeline import ProcessingPipeline, ProcessRequest, ProcessMode
from app.ai_utils.image_utils import load_image_from_bytes, encode_image_to_bytes
from app.services.s3_storage import S3Storage
from app.services.job_store import JobStore

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger("frs.worker")


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Pre-warm the pipeline at boot so the first real job doesn't pay the model-load cost."""
    logger.info("Worker starting up — pre-warming pipeline in background thread")
    threading.Thread(target=get_pipeline, daemon=True).start()
    yield
    logger.info("Worker shutting down")


app = FastAPI(title="Face Reconstruction Studio — GPU Worker", lifespan=lifespan)

# Pipeline is loaded once at startup and reused across jobs (models stay warm in VRAM)
_pipeline: Optional[ProcessingPipeline] = None
_pipeline_lock = threading.Lock()


def get_pipeline() -> ProcessingPipeline:
    global _pipeline
    if _pipeline is None:
        with _pipeline_lock:
            if _pipeline is None:
                logger.info("Initializing AI pipeline (loading models)…")
                _pipeline = ProcessingPipeline(settings=settings)
                logger.info("Pipeline ready.")
    return _pipeline


class JobSubmission(BaseModel):
    job_id: str
    mode: str                      # face_swap | reconstruction | full_generation
    reference_keys: list[str]      # S3 keys
    target_key: str                # S3 key
    identity_strength: float = 0.85
    realism_strength: float = 0.75
    restoration_strength: float = 0.70
    blend_strength: float = 0.80
    num_steps: int = 30
    seed: int = -1


@app.get("/health")
def health():
    """Used by the control API and EC2 health checks to confirm the worker is ready."""
    return {"status": "ok", "pipeline_loaded": _pipeline is not None}


@app.post("/warmup")
def warmup():
    """Explicitly trigger model loading (called right after boot, before any real job)."""
    get_pipeline()
    return {"status": "warm"}


@app.post("/jobs")
def submit_job(job: JobSubmission, background_tasks: BackgroundTasks):
    """
    Accept a job and process it in the background.
    Returns immediately; status/result are written to DynamoDB + S3.
    """
    background_tasks.add_task(_run_job, job)
    return {"status": "accepted", "job_id": job.job_id}


def _run_job(job: JobSubmission):
    """Executed in a background thread on the worker. Never raises — always updates job_store if at all possible."""
    job_store = None
    try:
        job_store = JobStore(table_name=settings.aws.jobs_table, region=settings.aws.region)
        storage = S3Storage(bucket=settings.aws.s3_bucket, region=settings.aws.region)

        job_store.update(job.job_id, status="processing", progress_pct=2,
                          progress_message="Downloading images…")

        # Download reference images
        reference_images = []
        for key in job.reference_keys:
            data = storage.download_bytes(key)
            if data is None:
                raise RuntimeError(f"Failed to download reference image: {key}")
            img = load_image_from_bytes(data)
            if img is None:
                raise RuntimeError(f"Failed to decode reference image: {key}")
            reference_images.append(img)

        target_data = storage.download_bytes(job.target_key)
        if target_data is None:
            raise RuntimeError(f"Failed to download target image: {job.target_key}")
        target_image = load_image_from_bytes(target_data)
        if target_image is None:
            raise RuntimeError("Failed to decode target image")

        mode_map = {
            "face_swap": ProcessMode.FACE_SWAP,
            "reconstruction": ProcessMode.RECONSTRUCTION,
            "full_generation": ProcessMode.FULL_GENERATION,
        }
        if job.mode not in mode_map:
            raise ValueError(f"Invalid mode: {job.mode!r} (expected one of {list(mode_map)})")
        process_mode = mode_map[job.mode]

        request = ProcessRequest(
            target_image=target_image,
            reference_images=reference_images,
            mode=process_mode,
            identity_strength=job.identity_strength,
            realism_strength=job.realism_strength,
            restoration_strength=job.restoration_strength,
            blend_strength=job.blend_strength,
            num_steps=job.num_steps,
            seed=job.seed,
        )

        def progress_cb(pct: int, msg: str):
            # Scale pipeline's 0-100 into 5-95 to leave room for download/upload steps
            scaled = 5 + int(pct * 0.90)
            job_store.set_progress(job.job_id, scaled, msg)

        pipeline = get_pipeline()
        result = pipeline.process(request, progress_callback=progress_cb)

        if not result.success:
            job_store.set_failed(job.job_id, result.error or "Unknown processing error")
            return

        job_store.update(job.job_id, progress_pct=96, progress_message="Uploading result…")
        result_bytes = encode_image_to_bytes(result.result_image, ext=".png", quality=95)
        if result_bytes is None:
            raise RuntimeError("Failed to encode result image")

        result_key = S3Storage.job_key(job.job_id, "results", "output.png")
        storage.upload_bytes(result_key, result_bytes, content_type="image/png")

        metrics_dict = result.metrics.to_dict() if result.metrics else None
        job_store.set_completed(job.job_id, result_key, metrics_dict)
        logger.info("Job %s completed successfully", job.job_id)

    except Exception as e:
        logger.error("Job %s failed: %s\n%s", job.job_id, e, traceback.format_exc())
        if job_store is not None:
            try:
                job_store.set_failed(job.job_id, str(e))
            except Exception:
                logger.exception("Failed to even record job failure for %s", job.job_id)
        else:
            logger.error(
                "job_store could not be constructed — job %s failure cannot be recorded "
                "in DynamoDB. Check AWS credentials/region/table name on the worker instance.",
                job.job_id,
            )

"""
Idle Shutdown Lambda
Triggered on a schedule (e.g. every 5 minutes via EventBridge).
Stops the GPU EC2 instance if there has been no active/recent job for IDLE_MINUTES.

Deployed via Terraform (infra/modules/lambda).
"""

import os
import time
import logging
import boto3

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("idle_shutdown")

REGION = os.environ.get("AWS_REGION", "us-east-1")
INSTANCE_ID = os.environ["GPU_INSTANCE_ID"]
JOBS_TABLE = os.environ["JOBS_TABLE"]
IDLE_MINUTES = int(os.environ.get("IDLE_MINUTES", "15"))

ec2 = boto3.client("ec2", region_name=REGION)
dynamodb = boto3.resource("dynamodb", region_name=REGION)
table = dynamodb.Table(JOBS_TABLE)


def _instance_state() -> str:
    resp = ec2.describe_instances(InstanceIds=[INSTANCE_ID])
    reservations = resp.get("Reservations", [])
    if not reservations or not reservations[0]["Instances"]:
        return "unknown"
    return reservations[0]["Instances"][0]["State"]["Name"]


def _has_recent_activity(idle_seconds: int) -> bool:
    """
    Scan the jobs table for any job that is actively processing,
    or was updated within the idle window.
    For a single-user app the table is small, so a full scan is fine.
    """
    now = time.time()
    cutoff = now - idle_seconds

    resp = table.scan()
    items = resp.get("Items", [])

    for item in items:
        status = item.get("status")
        updated_at = float(item.get("updated_at", 0))

        if status in ("pending", "starting_instance", "processing"):
            logger.info("Job %s is active (status=%s) — instance stays up",
                        item.get("job_id"), status)
            return True

        if updated_at > cutoff:
            logger.info("Job %s updated recently (%.0fs ago) — instance stays up",
                        item.get("job_id"), now - updated_at)
            return True

    return False


def handler(event, context):
    state = _instance_state()
    logger.info("Instance %s state: %s", INSTANCE_ID, state)

    if state != "running":
        logger.info("Instance not running — nothing to do")
        return {"action": "none", "state": state}

    idle_seconds = IDLE_MINUTES * 60
    if _has_recent_activity(idle_seconds):
        logger.info("Recent activity detected — leaving instance running")
        return {"action": "none", "state": state, "reason": "active_or_recent_job"}

    logger.info("No activity in the last %d minute(s) — stopping instance", IDLE_MINUTES)
    ec2.stop_instances(InstanceIds=[INSTANCE_ID])
    return {"action": "stopped", "state": state}

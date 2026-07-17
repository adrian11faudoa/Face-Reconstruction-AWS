"""
Job Tracking Service (DynamoDB)
Tracks processing job status so the frontend can poll while the
GPU instance boots and while a job runs.
"""

import logging
import time
from dataclasses import dataclass, asdict, field
from typing import Optional, Dict, Any
from decimal import Decimal

logger = logging.getLogger(__name__)


@dataclass
class JobRecord:
    job_id: str
    status: str = "pending"       # pending | starting_instance | processing | completed | failed
    mode: str = "face_swap"
    progress_pct: int = 0
    progress_message: str = "Queued"
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)
    result_key: Optional[str] = None
    error: Optional[str] = None
    metrics: Optional[Dict[str, Any]] = None
    params: Optional[Dict[str, Any]] = None


def _to_decimal(obj):
    """Recursively convert floats to Decimal for DynamoDB compatibility."""
    if isinstance(obj, float):
        return Decimal(str(obj))
    if isinstance(obj, dict):
        return {k: _to_decimal(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_to_decimal(v) for v in obj]
    return obj


def _from_decimal(obj):
    """Recursively convert Decimal back to float/int for JSON serialization."""
    if isinstance(obj, Decimal):
        return float(obj) if obj % 1 != 0 else int(obj)
    if isinstance(obj, dict):
        return {k: _from_decimal(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_from_decimal(v) for v in obj]
    return obj


class JobStore:
    """DynamoDB-backed job status store."""

    def __init__(self, table_name: str, region: str = "us-east-1"):
        import boto3

        self.table_name = table_name
        self._dynamodb = boto3.resource("dynamodb", region_name=region)
        self._table = self._dynamodb.Table(table_name)

    def create(self, job: JobRecord) -> None:
        item = _to_decimal(asdict(job))
        self._table.put_item(Item=item)
        logger.info("Job created: %s", job.job_id)

    def get(self, job_id: str) -> Optional[Dict[str, Any]]:
        resp = self._table.get_item(Key={"job_id": job_id})
        item = resp.get("Item")
        if item is None:
            return None
        return _from_decimal(item)

    def update(self, job_id: str, **fields) -> None:
        """Patch specific fields on a job record."""
        fields["updated_at"] = time.time()
        update_expr_parts = []
        expr_values = {}
        expr_names = {}
        for i, (k, v) in enumerate(fields.items()):
            placeholder = f":v{i}"
            name_placeholder = f"#k{i}"
            update_expr_parts.append(f"{name_placeholder} = {placeholder}")
            expr_values[placeholder] = _to_decimal(v)
            expr_names[name_placeholder] = k

        update_expr = "SET " + ", ".join(update_expr_parts)
        self._table.update_item(
            Key={"job_id": job_id},
            UpdateExpression=update_expr,
            ExpressionAttributeValues=expr_values,
            ExpressionAttributeNames=expr_names,
        )

    def set_progress(self, job_id: str, pct: int, message: str) -> None:
        self.update(job_id, progress_pct=pct, progress_message=message, status="processing")

    def set_completed(self, job_id: str, result_key: str, metrics: Optional[Dict[str, Any]]) -> None:
        self.update(
            job_id,
            status="completed",
            progress_pct=100,
            progress_message="Done",
            result_key=result_key,
            metrics=metrics or {},
        )

    def set_failed(self, job_id: str, error: str) -> None:
        self.update(job_id, status="failed", error=error, progress_message="Failed")

    def delete(self, job_id: str) -> None:
        self._table.delete_item(Key={"job_id": job_id})

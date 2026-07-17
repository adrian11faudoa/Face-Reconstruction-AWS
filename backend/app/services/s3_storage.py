"""
S3 Storage Service
Handles upload/download of reference photos, target images, and results.
"""

import logging
import uuid
from typing import Optional

logger = logging.getLogger(__name__)


class S3Storage:
    """Thin wrapper around boto3 S3 client for job-scoped image storage."""

    def __init__(self, bucket: str, region: str = "us-east-1"):
        import boto3

        self.bucket = bucket
        self._client = boto3.client("s3", region_name=region)

    def upload_bytes(self, key: str, data: bytes, content_type: str = "image/png") -> str:
        """Upload raw bytes to S3 under the given key. Returns the S3 key."""
        self._client.put_object(
            Bucket=self.bucket,
            Key=key,
            Body=data,
            ContentType=content_type,
        )
        logger.info("Uploaded s3://%s/%s (%d bytes)", self.bucket, key, len(data))
        return key

    def download_bytes(self, key: str) -> Optional[bytes]:
        """Download an object's bytes from S3."""
        try:
            resp = self._client.get_object(Bucket=self.bucket, Key=key)
            return resp["Body"].read()
        except Exception as e:
            logger.error("Failed to download s3://%s/%s: %s", self.bucket, key, e)
            return None

    def delete(self, key: str) -> bool:
        try:
            self._client.delete_object(Bucket=self.bucket, Key=key)
            return True
        except Exception as e:
            logger.warning("Failed to delete s3://%s/%s: %s", self.bucket, key, e)
            return False

    def delete_prefix(self, prefix: str) -> int:
        """Delete all objects under a key prefix (e.g. an entire job folder). Returns count deleted."""
        count = 0
        paginator = self._client.get_paginator("list_objects_v2")
        for page in paginator.paginate(Bucket=self.bucket, Prefix=prefix):
            objects = [{"Key": o["Key"]} for o in page.get("Contents", [])]
            if objects:
                self._client.delete_objects(Bucket=self.bucket, Delete={"Objects": objects})
                count += len(objects)
        logger.info("Deleted %d object(s) under prefix %s", count, prefix)
        return count

    def presigned_get_url(self, key: str, expires_in: int = 3600) -> str:
        """Generate a presigned URL for downloading an object (e.g. result image)."""
        return self._client.generate_presigned_url(
            "get_object",
            Params={"Bucket": self.bucket, "Key": key},
            ExpiresIn=expires_in,
        )

    def presigned_put_url(self, key: str, content_type: str, expires_in: int = 3600) -> str:
        """Generate a presigned URL for direct browser-to-S3 upload."""
        return self._client.generate_presigned_url(
            "put_object",
            Params={"Bucket": self.bucket, "Key": key, "ContentType": content_type},
            ExpiresIn=expires_in,
        )

    @staticmethod
    def job_key(job_id: str, category: str, filename: str) -> str:
        """
        Build a consistent S3 key for job assets.
        category: 'references' | 'target' | 'results'
        """
        return f"jobs/{job_id}/{category}/{filename}"

    @staticmethod
    def new_job_id() -> str:
        return uuid.uuid4().hex[:12]

#!/bin/bash
# Packages backend/ into a tarball and uploads it to S3 under deploy/backend.tar.gz.
# Run this BEFORE applying Terraform for the first time, and again any time
# you change backend code (then redeploy via scripts/redeploy_control.sh /
# scripts/redeploy_worker.sh to pick up the change without a full re-bootstrap).
#
# Usage: ./scripts/package_and_upload_backend.sh <s3-bucket-name>

set -euo pipefail

if [ $# -lt 1 ]; then
  echo "Usage: $0 <s3-bucket-name>"
  exit 1
fi

BUCKET="$1"
ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BACKEND_DIR="$ROOT_DIR/backend"
TMP_TAR="/tmp/frs-backend.tar.gz"

echo "Packaging $BACKEND_DIR ..."
tar -czf "$TMP_TAR" \
  --exclude="__pycache__" \
  --exclude="*.pyc" \
  --exclude="models/weights/*.pth" \
  --exclude="models/weights/*.onnx" \
  -C "$ROOT_DIR" backend

echo "Uploading to s3://$BUCKET/deploy/backend.tar.gz ..."
aws s3 cp "$TMP_TAR" "s3://$BUCKET/deploy/backend.tar.gz"

echo "Done. New EC2 instances will pick this up on next boot."
echo "To update an already-running instance, SSH in and run:"
echo "  sudo aws s3 cp s3://$BUCKET/deploy/backend.tar.gz /opt/frs/backend.tar.gz"
echo "  cd /opt/frs && sudo tar -xzf backend.tar.gz"
echo "  sudo systemctl restart frs-control   # or frs-worker"

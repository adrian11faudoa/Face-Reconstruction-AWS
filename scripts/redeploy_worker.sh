#!/bin/bash
# Redeploys updated backend code to the GPU worker instance.
# The instance must be RUNNING for this to work (start it first if stopped).
#
# Usage: ./scripts/redeploy_worker.sh <worker-ip> <ssh-key-path> <s3-bucket>

set -euo pipefail

if [ $# -lt 3 ]; then
  echo "Usage: $0 <worker-ip> <ssh-key-path> <s3-bucket>"
  exit 1
fi

IP="$1"
KEY="$2"
BUCKET="$3"

echo "Redeploying GPU worker on $IP ..."
ssh -i "$KEY" "ubuntu@$IP" bash -s << EOF
set -e
sudo aws s3 cp s3://$BUCKET/deploy/backend.tar.gz /opt/frs/backend.tar.gz
cd /opt/frs
sudo tar -xzf backend.tar.gz
cd backend
sudo /opt/frs/backend/venv/bin/pip install -r requirements-worker.txt --break-system-packages || \
  sudo /opt/frs/backend/venv/bin/pip install -r requirements-worker.txt
sudo systemctl restart frs-worker
echo "Restarted frs-worker"
EOF

echo "Done."

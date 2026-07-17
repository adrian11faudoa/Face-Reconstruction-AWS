#!/bin/bash
# Redeploys updated backend code to the already-running control instance
# without a full Terraform re-apply / instance replacement.
#
# Usage: ./scripts/redeploy_control.sh <control-ip> <ssh-key-path> <s3-bucket>

set -euo pipefail

if [ $# -lt 3 ]; then
  echo "Usage: $0 <control-ip> <ssh-key-path> <s3-bucket>"
  exit 1
fi

IP="$1"
KEY="$2"
BUCKET="$3"

echo "Redeploying control API on $IP ..."
ssh -i "$KEY" "ubuntu@$IP" bash -s << EOF
set -e
sudo aws s3 cp s3://$BUCKET/deploy/backend.tar.gz /opt/frs/backend.tar.gz
cd /opt/frs
sudo tar -xzf backend.tar.gz
cd backend
sudo /opt/frs/backend/venv/bin/pip install -r requirements-control.txt
sudo systemctl restart frs-control
echo "Restarted frs-control"
EOF

echo "Done."

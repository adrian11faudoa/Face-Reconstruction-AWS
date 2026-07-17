#!/bin/bash
# Builds the React frontend and syncs it to S3, then invalidates CloudFront.
#
# Usage: ./scripts/deploy_frontend.sh <frontend-bucket> <cloudfront-distribution-id>
#
# Requires VITE_API_BASE_URL and VITE_API_KEY to be set in frontend/.env.local
# (or exported in your shell) before building, since Vite bakes them in at build time.

set -euo pipefail

if [ $# -lt 2 ]; then
  echo "Usage: $0 <frontend-bucket> <cloudfront-distribution-id>"
  exit 1
fi

BUCKET="$1"
DIST_ID="$2"
ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
FRONTEND_DIR="$ROOT_DIR/frontend"

cd "$FRONTEND_DIR"

if [ ! -f ".env.local" ] && [ -z "${VITE_API_BASE_URL:-}" ]; then
  echo "WARNING: No .env.local found and VITE_API_BASE_URL not set."
  echo "Copy .env.example to .env.local and fill in your control API URL + key first."
  exit 1
fi

echo "Installing dependencies..."
npm install

echo "Building..."
npm run build

echo "Syncing dist/ to s3://$BUCKET ..."
aws s3 sync dist/ "s3://$BUCKET" --delete

echo "Invalidating CloudFront cache..."
aws cloudfront create-invalidation --distribution-id "$DIST_ID" --paths "/*"

echo "Done. Changes will be live within a minute or two."

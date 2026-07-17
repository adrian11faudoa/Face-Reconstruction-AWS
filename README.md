# Face Reconstruction Studio — AWS Edition

A web-based, cloud-hosted version of Face Reconstruction Studio. The desktop
PySide6 UI has been replaced with a React web app; the same AI pipeline
(InsightFace, Stable Diffusion inpainting, GFPGAN/CodeFormer) now runs on an
on-demand GPU instance that automatically starts when you submit a job and
stops itself after a period of inactivity, so you only pay for GPU time you
actually use.

---

## Architecture

```
                         ┌─────────────────────────┐
   Browser  ───────────▶ │  CloudFront + S3         │  React app (static)
                         │  (frontend/)              │
                         └────────────┬──────────────┘
                                      │ HTTPS (API calls)
                                      ▼
                         ┌─────────────────────────┐
                         │  Control API (EC2 t3.micro)│  always-on, cheap
                         │  - API key auth           │
                         │  - presigned S3 URLs      │
                         │  - wakes GPU instance      │
                         │  - job status polling      │
                         └────────────┬──────────────┘
                                      │ wakes / dispatches job
                                      ▼
                         ┌─────────────────────────┐
                         │  GPU Worker (EC2 g4dn.xlarge)│  stopped by default
                         │  - runs the AI pipeline    │  auto-starts on demand
                         │  - InsightFace, SD, GFPGAN │  auto-stops when idle
                         └────────────┬──────────────┘
                                      │
                    ┌─────────────────┴─────────────────┐
                    ▼                                   ▼
            ┌───────────────┐                  ┌──────────────────┐
            │   S3 bucket    │                  │   DynamoDB        │
            │ (images, job   │                  │ (job status,      │
            │  results)      │                  │  progress, used    │
            └───────────────┘                  │  by idle-shutdown) │
                                                └──────────────────┘
                                      ▲
                                      │ checks every 5 min
                         ┌─────────────────────────┐
                         │  Lambda: idle shutdown    │
                         │  (EventBridge schedule)   │
                         └─────────────────────────┘
```

**Why two EC2 instances instead of one?** The control API needs to be
always-on to respond quickly and wake the GPU, but it costs almost nothing
on a `t3.micro` (~$7/month). The GPU instance (`g4dn.xlarge`, ~$0.53/hour)
is only running while you're actually processing images — for occasional
personal use this can mean a few dollars a month instead of ~$380/month for
a 24/7 GPU instance.

---

## Project Layout

```
frs_aws/
├── backend/
│   ├── app/
│   │   ├── control_main.py      # Always-on control API (FastAPI)
│   │   ├── worker_main.py       # GPU worker API (FastAPI) — runs the pipeline
│   │   ├── settings.py          # Env-var-driven settings
│   │   ├── core_ai/             # Unchanged AI pipeline (ported from desktop app)
│   │   ├── ai_utils/            # Image I/O + metrics (Qt code removed)
│   │   └── services/
│   │       ├── s3_storage.py    # S3 upload/download/presigned URLs
│   │       ├── job_store.py     # DynamoDB job status tracking
│   │       └── ec2_manager.py   # Start/stop/poll the GPU instance
│   ├── lambda_idle_shutdown/
│   │   └── handler.py           # Stops the GPU instance after inactivity
│   ├── requirements-control.txt # Lightweight deps (no AI/GPU libs)
│   └── requirements-worker.txt  # Full AI stack (torch, diffusers, insightface…)
├── frontend/
│   ├── src/
│   │   ├── App.jsx              # Main app, mirrors the desktop 4-panel layout
│   │   ├── components/          # ReferencePanel, TargetImagePanel, PreviewPanel, ControlsPanel
│   │   ├── api/client.js        # Talks to the control API
│   │   └── styles.css           # Same dark theme as the desktop app
│   └── package.json
├── infra/                       # Terraform (matches your AetherQuest IaC pattern)
│   ├── main.tf, variables.tf, outputs.tf
│   └── modules/
│       ├── network/             # VPC, subnet, IGW
│       ├── storage/              # S3 bucket + DynamoDB table
│       ├── compute/               # Security groups, IAM, both EC2 instances
│       ├── lambda/                # Idle-shutdown function + EventBridge schedule
│       └── frontend/              # S3 + CloudFront for the React app
└── scripts/
    ├── package_and_upload_backend.sh
    ├── redeploy_control.sh
    ├── redeploy_worker.sh
    └── deploy_frontend.sh
```

---

## What changed vs. the desktop app

| Desktop (PySide6) | AWS Edition |
|---|---|
| `ui/main_window.py` + panels | React `App.jsx` + components, same 4-panel layout |
| Local file dialogs | Browser file input + drag-and-drop |
| `QThread` background worker | Job dispatched to GPU instance, polled via DynamoDB |
| Runs on your GPU, always available | GPU instance starts on-demand (~60-90s cold start) |
| `core/`, `utils/` | `app/core_ai/`, `app/ai_utils/` — **logic unchanged**, only import paths updated and Qt-only helpers removed |
| No auth needed (local app) | Single shared API key header (`X-API-Key`) |

The actual AI pipeline — face detection, identity building, generation,
blending, restoration — is the same code, untouched in its logic.

---

## Deployment

### 1. Prerequisites

- AWS account with billing enabled
- [Terraform](https://developer.hashicorp.com/terraform/downloads) ≥ 1.5
- AWS CLI configured (`aws configure`)
- An EC2 key pair in your target region (for SSH access)
- A [HuggingFace token](https://huggingface.co/settings/tokens) (for downloading the Stable Diffusion inpainting model)
- Node.js ≥ 18 (for building the frontend)

### 2. Provision infrastructure

```bash
cd infra
cp terraform.tfvars.example terraform.tfvars
# Edit terraform.tfvars: set ssh_key_name, my_ip_cidr, api_key, hf_token

terraform init
terraform apply
```

This creates the VPC, S3 buckets, DynamoDB table, both EC2 instances (the
GPU one starts running once for initial model downloads — expect 10-20
minutes the first boot), the idle-shutdown Lambda, and the CloudFront
distribution.

Note the outputs:
```bash
terraform output
```

### 3. Deploy backend code

The EC2 instances' user-data scripts expect a `backend.tar.gz` in S3. Package and upload it:

```bash
cd ..
./scripts/package_and_upload_backend.sh $(cd infra && terraform output -raw s3_bucket_name)
```

If you already applied Terraform before uploading this, redeploy to the running instances:

```bash
CONTROL_IP=$(cd infra && terraform output -raw control_api_public_ip)
BUCKET=$(cd infra && terraform output -raw s3_bucket_name)
./scripts/redeploy_control.sh "$CONTROL_IP" ~/.ssh/my-ec2-keypair.pem "$BUCKET"

# Start the GPU instance first if it's stopped, then:
WORKER_IP=<gpu-instance-public-ip>   # find it in the EC2 console once running
./scripts/redeploy_worker.sh "$WORKER_IP" ~/.ssh/my-ec2-keypair.pem "$BUCKET"
```

### 4. Deploy frontend

```bash
cd frontend
cp .env.example .env.local
# Edit .env.local:
#   VITE_API_BASE_URL=http://<control_api_public_ip>:8000
#   VITE_API_KEY=<same value as terraform.tfvars api_key>
cd ..

./scripts/deploy_frontend.sh \
  $(cd infra && terraform output -raw frontend_bucket_name) \
  $(cd infra && terraform output -raw frontend_cloudfront_distribution_id)
```

### 5. Open the app

```bash
cd infra && terraform output frontend_cloudfront_domain
```

Open that URL in your browser. First job submission will take ~60-90
seconds while the GPU instance wakes up — subsequent jobs within the idle
window are immediate.

---

## Cost estimate (single-user, occasional use)

| Resource | Cost |
|---|---|
| Control instance (t3.micro, 24/7) | ~$7.50/month |
| GPU instance (g4dn.xlarge, on-demand) | ~$0.53/hour — only while processing + idle buffer |
| S3 storage | Pennies (job assets auto-expire after 7 days) |
| DynamoDB | Pay-per-request, effectively free at this scale |
| CloudFront + S3 (frontend) | Pennies |
| Lambda (idle check every 5 min) | Free tier covers this easily |

For someone running a handful of jobs a week with the default 15-minute
idle timeout, expect **$10-20/month** total, dominated by the always-on
control instance plus a few hours of GPU time.

To reduce further: lower `idle_minutes` in `terraform.tfvars` (e.g. to 5),
or stop the GPU instance manually via the EC2 console when you know you're
done for the day.

---

## Security notes for a personal deployment

- The control API security group currently allows the API on port 8000
  from anywhere (`0.0.0.0/0`), relying on the `X-API-Key` header for auth.
  For stronger protection, restrict the security group to `my_ip_cidr`
  too, or put CloudFront + WAF in front of it.
- SSH to both instances is restricted to `my_ip_cidr` from `terraform.tfvars`.
- The GPU worker is **not** publicly reachable — only the control
  instance's security group can reach port 8001.
- Rotate `api_key` periodically; it's the only thing standing between the
  public internet and your control API.

---

## Local development

You can run both APIs locally without AWS for development (S3/DynamoDB
calls will need real AWS credentials and resources to succeed, but you can
point at the same bucket/table created by Terraform):

```bash
cd backend
python -m venv venv && source venv/bin/activate
pip install -r requirements-control.txt
# For the worker, on a machine with an NVIDIA GPU:
pip install -r requirements-worker.txt

export AWS_REGION=us-east-1
export S3_BUCKET=<your-bucket>
export JOBS_TABLE=<your-table>
export API_KEY=local-dev-key
export GPU_INSTANCE_ID=<your-gpu-instance-id>

uvicorn app.control_main:app --reload --port 8000
# In another terminal, on a GPU machine:
uvicorn app.worker_main:app --reload --port 8001
```

```bash
cd frontend
cp .env.example .env.local   # point VITE_API_BASE_URL at localhost:8000
npm install
npm run dev
```

"""
Server-side application settings.
Pulled from environment variables (set via EC2 user-data / systemd / .env).
"""

import os
import logging
from pathlib import Path
from dataclasses import dataclass, field

logger = logging.getLogger(__name__)

ROOT = Path(__file__).parent.parent
MODELS_DIR = Path(os.environ.get("MODELS_DIR", str(ROOT / "models" / "weights")))


@dataclass
class ProcessingConfig:
    use_gpu: bool = os.environ.get("USE_GPU", "true").lower() == "true"
    num_inference_steps: int = int(os.environ.get("DEFAULT_STEPS", "30"))
    guidance_scale: float = float(os.environ.get("DEFAULT_GUIDANCE", "7.5"))


@dataclass
class ModelConfig:
    insightface_model: str = "buffalo_l"
    gfpgan_model: str = "GFPGANv1.4.pth"
    codeformer_model: str = "codeformer.pth"
    inpaint_model: str = os.environ.get(
        "INPAINT_MODEL", "stabilityai/stable-diffusion-2-inpainting"
    )
    controlnet_model: str = "lllyasviel/control_v11p_sd15_openpose"
    ip_adapter_model: str = "h94/IP-Adapter-FaceID"


@dataclass
class AWSConfig:
    region: str = os.environ.get("AWS_REGION", "us-east-1")
    s3_bucket: str = os.environ.get("S3_BUCKET", "")
    jobs_table: str = os.environ.get("JOBS_TABLE", "frs-jobs")
    api_key: str = os.environ.get("API_KEY", "")  # single-user shared secret
    presigned_url_ttl: int = int(os.environ.get("PRESIGNED_URL_TTL", "3600"))


@dataclass
class AppSettings:
    processing: ProcessingConfig = field(default_factory=ProcessingConfig)
    models: ModelConfig = field(default_factory=ModelConfig)
    aws: AWSConfig = field(default_factory=AWSConfig)

    @property
    def models_dir(self) -> Path:
        return MODELS_DIR

    @property
    def root_dir(self) -> Path:
        return ROOT


settings = AppSettings()

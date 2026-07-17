#!/usr/bin/env python3
"""
Model Download Script (AWS Worker Edition)
Downloads GFPGAN/CodeFormer/inswapper/RealESRGAN weights to models/weights/.

This is invoked automatically by the GPU worker's EC2 user-data script on
first boot (see infra/modules/compute/templates/gpu_worker_userdata.sh.tftpl).
It can also be run manually after SSHing into the worker instance:

    cd /opt/frs/backend
    source venv/bin/activate
    python3 scripts/download_models.py

InsightFace's buffalo_l and the Stable Diffusion inpainting weights are
downloaded separately by worker_main.py / the user-data script itself
(via huggingface_hub caching), not by this script.
"""

import logging
import urllib.request
from pathlib import Path

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("download_models")

ROOT = Path(__file__).parent.parent
WEIGHTS_DIR = ROOT / "models" / "weights"
WEIGHTS_DIR.mkdir(parents=True, exist_ok=True)

# ─── Model registry ─────────────────────────────────────────────────────────
MODELS = [
    {
        "name": "GFPGANv1.4",
        "file": "GFPGANv1.4.pth",
        "url": "https://github.com/TencentARC/GFPGAN/releases/download/v1.3.4/GFPGANv1.4.pth",
        "size_mb": 332,
        "required": True,
    },
    {
        "name": "CodeFormer",
        "file": "codeformer.pth",
        "url": "https://github.com/sczhou/CodeFormer/releases/download/v0.1.0/codeformer.pth",
        "size_mb": 375,
        "required": False,
    },
    {
        "name": "InsightFace inswapper_128",
        "file": "inswapper_128.onnx",
        "url": "https://huggingface.co/deepinsight/inswapper/resolve/main/inswapper_128.onnx",
        "size_mb": 256,
        "required": True,
    },
    {
        "name": "RealESRGAN x4plus",
        "file": "RealESRGAN_x4plus.pth",
        "url": "https://github.com/xinntao/Real-ESRGAN/releases/download/v0.1.0/RealESRGAN_x4plus.pth",
        "size_mb": 64,
        "required": False,
    },
]


def _progress_hook(count, block_size, total_size):
    if total_size <= 0:
        return
    downloaded = count * block_size
    pct = min(100, int(downloaded * 100 / total_size))
    mb = downloaded / (1024 * 1024)
    total_mb = total_size / (1024 * 1024)
    print(f"\r  [{pct:3d}%] {mb:.1f} / {total_mb:.1f} MB", end="", flush=True)


def download_file(url: str, dest: Path, name: str) -> bool:
    """Download a file with progress display."""
    if dest.exists():
        logger.info("Already exists: %s — skipping", dest.name)
        return True

    logger.info("Downloading %s …", name)
    logger.info("  URL: %s", url)
    logger.info("  Dest: %s", dest)

    try:
        urllib.request.urlretrieve(url, dest, reporthook=_progress_hook)
        print()  # newline after progress
        logger.info("✓ Downloaded: %s (%.1f MB)", name, dest.stat().st_size / 1e6)
        return True
    except Exception as e:
        print()
        logger.error("✗ Failed to download %s: %s", name, e)
        if dest.exists():
            dest.unlink()
        return False


def main():
    print("=" * 60)
    print("  Face Reconstruction Studio (AWS) — Model Downloader")
    print("=" * 60)
    print(f"  Target directory: {WEIGHTS_DIR}\n")

    results = {}

    for model in MODELS:
        dest = WEIGHTS_DIR / model["file"]
        ok = download_file(model["url"], dest, model["name"])
        results[model["name"]] = ok
        if not ok and model.get("required"):
            logger.warning("Required model failed: %s", model["name"])

    print("\n" + "=" * 60)
    print("  Download Summary")
    print("=" * 60)
    for name, ok in results.items():
        status = "✓" if ok else "✗"
        print(f"  {status}  {name}")

    failed = [n for n, ok in results.items() if not ok]
    if failed:
        print(f"\n  ⚠  {len(failed)} model(s) failed. Some features may use fallbacks.")
    else:
        print("\n  All models downloaded successfully!")

    print("=" * 60)


if __name__ == "__main__":
    main()

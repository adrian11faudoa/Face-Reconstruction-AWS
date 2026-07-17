"""
Image utility functions — headless/server variant.
Qt-specific conversions removed; byte-buffer helpers added for API use.
"""

import logging
from pathlib import Path
from typing import Optional, Tuple
import numpy as np

logger = logging.getLogger(__name__)

SUPPORTED_READ = {".jpg", ".jpeg", ".png", ".bmp", ".tiff", ".tif", ".webp"}
SUPPORTED_WRITE = {".png", ".jpg", ".jpeg", ".tiff", ".tif", ".webp"}


def load_image(path: str) -> Optional[np.ndarray]:
    """Load an image from disk. Returns BGR numpy array or None on failure."""
    import cv2

    p = Path(path)
    if not p.exists():
        logger.error("Image not found: %s", path)
        return None

    if p.suffix.lower() not in SUPPORTED_READ:
        logger.error("Unsupported image format: %s", p.suffix)
        return None

    img = cv2.imread(str(p))
    if img is None:
        logger.error("cv2 failed to read: %s", path)
        return None

    logger.debug("Loaded image %s — shape=%s", p.name, img.shape)
    return img


def load_image_from_bytes(data: bytes) -> Optional[np.ndarray]:
    """Decode an image from raw bytes (e.g. an uploaded file body). Returns BGR array."""
    import cv2

    arr = np.frombuffer(data, dtype=np.uint8)
    img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    if img is None:
        logger.error("cv2 failed to decode image bytes (%d bytes)", len(data))
        return None
    return img


def encode_image_to_bytes(image: np.ndarray, ext: str = ".png", quality: int = 95) -> Optional[bytes]:
    """Encode a BGR numpy array to bytes for upload/response without touching disk."""
    import cv2

    ext = ext if ext.startswith(".") else f".{ext}"
    params = []
    if ext in (".jpg", ".jpeg"):
        params = [cv2.IMWRITE_JPEG_QUALITY, quality]
    elif ext == ".png":
        params = [cv2.IMWRITE_PNG_COMPRESSION, max(0, min(9, (100 - quality) // 10))]
    elif ext == ".webp":
        params = [cv2.IMWRITE_WEBP_QUALITY, quality]

    ok, buf = cv2.imencode(ext, image, params)
    if not ok:
        logger.error("Failed to encode image to %s", ext)
        return None
    return buf.tobytes()


def save_image(image: np.ndarray, path: str, quality: int = 95) -> bool:
    """Save a BGR image to disk."""
    import cv2

    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    ext = p.suffix.lower()

    params = []
    if ext in (".jpg", ".jpeg"):
        params = [cv2.IMWRITE_JPEG_QUALITY, quality]
    elif ext == ".png":
        params = [cv2.IMWRITE_PNG_COMPRESSION, max(0, min(9, (100 - quality) // 10))]
    elif ext == ".webp":
        params = [cv2.IMWRITE_WEBP_QUALITY, quality]

    ok = cv2.imwrite(str(p), image, params)
    if ok:
        logger.info("Saved image to %s", path)
    else:
        logger.error("Failed to save image to %s", path)
    return ok


def resize_keep_aspect(
    image: np.ndarray, max_dim: int
) -> Tuple[np.ndarray, float]:
    """
    Resize image so that the longest dimension equals max_dim.
    Returns (resized_image, scale_factor).
    """
    import cv2

    h, w = image.shape[:2]
    scale = min(max_dim / h, max_dim / w)
    if scale >= 1.0:
        return image.copy(), 1.0

    new_w, new_h = int(w * scale), int(h * scale)
    resized = cv2.resize(image, (new_w, new_h), interpolation=cv2.INTER_LANCZOS4)
    return resized, scale


def validate_image(image: np.ndarray) -> Tuple[bool, str]:
    """Validate that an image is usable."""
    if image is None:
        return False, "Image is None"
    if image.ndim != 3 or image.shape[2] != 3:
        return False, f"Unexpected shape: {image.shape}"
    if image.shape[0] < 32 or image.shape[1] < 32:
        return False, f"Image too small: {image.shape[:2]}"
    return True, "OK"

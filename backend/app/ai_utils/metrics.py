"""
Quality Metrics Module
Computes identity similarity, face quality, lighting consistency, and blend quality scores.
"""

import logging
from dataclasses import dataclass
from typing import Optional
import numpy as np

logger = logging.getLogger(__name__)


@dataclass
class QualityMetrics:
    identity_similarity: float = 0.0    # 0-1
    face_quality: float = 0.0           # 0-1
    lighting_consistency: float = 0.0   # 0-1
    blend_quality: float = 0.0          # 0-1

    @property
    def overall(self) -> float:
        weights = [0.4, 0.25, 0.2, 0.15]
        scores = [
            self.identity_similarity,
            self.face_quality,
            self.lighting_consistency,
            self.blend_quality,
        ]
        return sum(w * s for w, s in zip(weights, scores))

    def to_dict(self) -> dict:
        return {
            "identity_similarity": round(self.identity_similarity, 3),
            "face_quality": round(self.face_quality, 3),
            "lighting_consistency": round(self.lighting_consistency, 3),
            "blend_quality": round(self.blend_quality, 3),
            "overall": round(self.overall, 3),
        }


class MetricsCalculator:
    """Calculates quality metrics for processed images."""

    # Class-level cache: shared across all instances to avoid re-loading the model
    _face_app = None
    _face_app_loaded: bool = False

    def __init__(self, face_detector=None):
        self._detector = face_detector

    @classmethod
    def _get_face_app(cls):
        """Lazily initialize and cache the FaceAnalysis app (loaded once per process)."""
        if cls._face_app_loaded:
            return cls._face_app   # May be None if insightface unavailable
        cls._face_app_loaded = True
        try:
            from insightface.app import FaceAnalysis
            app = FaceAnalysis(name="buffalo_l", providers=["CPUExecutionProvider"])
            app.prepare(ctx_id=-1, det_size=(640, 640))
            cls._face_app = app
            logger.info("MetricsCalculator: FaceAnalysis cached")
        except Exception as e:
            logger.debug("MetricsCalculator: FaceAnalysis unavailable: %s", e)
            cls._face_app = None
        return cls._face_app

    def compute(
        self,
        result_image: np.ndarray,
        original_image: np.ndarray,
        identity_profile,
        face_mask: Optional[np.ndarray] = None,
    ) -> QualityMetrics:
        """
        Compute all quality metrics for the result image.

        Args:
            result_image: The processed output image
            original_image: The original target image
            identity_profile: IdentityProfile of the source identity
            face_mask: Optional mask of the face region

        Returns:
            QualityMetrics object
        """
        metrics = QualityMetrics()

        metrics.identity_similarity = self._compute_identity_similarity(
            result_image, identity_profile
        )
        metrics.face_quality = self._compute_face_quality(result_image, face_mask)
        metrics.lighting_consistency = self._compute_lighting_consistency(
            result_image, original_image, face_mask
        )
        metrics.blend_quality = self._compute_blend_quality(
            result_image, original_image, face_mask
        )

        logger.debug("Metrics: %s", metrics.to_dict())
        return metrics

    def _compute_identity_similarity(self, image: np.ndarray, identity_profile) -> float:
        """Compute cosine similarity between result face and identity profile."""
        if identity_profile is None or not identity_profile.is_valid:
            return 0.0

        app = self._get_face_app()
        if app is None:
            return 0.5  # Unknown — insightface not available

        try:
            import cv2
            rgb = cv2.cvtColor(image, cv2.COLOR_BGR2RGB)
            faces = app.get(rgb)

            if not faces:
                return 0.0

            best = max(faces, key=lambda f: f.det_score)
            if not hasattr(best, "normed_embedding"):
                return 0.0

            sim = identity_profile.similarity(best.normed_embedding)
            # Cosine similarity is [-1, 1]; map to [0, 1]
            return float(max(0.0, min(1.0, (sim + 1) / 2)))

        except Exception as e:
            logger.debug("Identity similarity failed: %s", e)
            return 0.5

    def _compute_face_quality(
        self, image: np.ndarray, face_mask: Optional[np.ndarray]
    ) -> float:
        """Estimate face quality using Laplacian variance (sharpness)."""
        import cv2

        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        if face_mask is not None and face_mask.any():
            # Crop to face bounding box for focused sharpness measurement
            ys, xs = np.where(face_mask > 0)
            y1, y2 = int(ys.min()), int(ys.max())
            x1, x2 = int(xs.min()), int(xs.max())
            face_region = gray[y1:y2, x1:x2]
            if face_region.size == 0:
                face_region = gray
        else:
            face_region = gray

        lap_var = float(cv2.Laplacian(face_region, cv2.CV_64F).var())
        # Normalize: 0 = blurry, 1 = sharp (500 is empirically a good sharp image)
        quality = min(1.0, lap_var / 500.0)
        return quality

    def _compute_lighting_consistency(
        self,
        result: np.ndarray,
        original: np.ndarray,
        face_mask: Optional[np.ndarray],
    ) -> float:
        """
        Measure how well the face region's lighting matches the surrounding scene.
        """
        import cv2

        if face_mask is None or not face_mask.any():
            return 0.7

        result_lab = cv2.cvtColor(result, cv2.COLOR_BGR2LAB).astype(np.float32)
        orig_lab = cv2.cvtColor(original, cv2.COLOR_BGR2LAB).astype(np.float32)

        face_bool = face_mask > 0
        surround_bool = ~face_bool

        if not face_bool.any() or not surround_bool.any():
            return 0.7

        face_l = result_lab[:, :, 0][face_bool]
        surround_l = orig_lab[:, :, 0][surround_bool]

        face_mean, face_std = float(face_l.mean()), float(face_l.std())
        sur_mean, sur_std = float(surround_l.mean()), float(surround_l.std())

        mean_diff = abs(face_mean - sur_mean) / 255.0
        std_diff = abs(face_std - sur_std) / 64.0

        consistency = max(0.0, 1.0 - mean_diff - std_diff * 0.5)
        return float(min(1.0, consistency))

    def _compute_blend_quality(
        self,
        result: np.ndarray,
        original: np.ndarray,
        face_mask: Optional[np.ndarray],
    ) -> float:
        """
        Measure blend quality by checking seam visibility at mask boundary.
        """
        import cv2

        if face_mask is None or not face_mask.any():
            return 0.7

        mask_u8 = (face_mask > 0).astype(np.uint8) * 255
        edge = cv2.Canny(mask_u8, 100, 200)

        if not edge.any():
            return 1.0

        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 7))
        seam_region = cv2.dilate(edge, kernel)

        result_px = result[seam_region > 0].astype(np.float32)
        orig_px = original[seam_region > 0].astype(np.float32)

        if len(result_px) == 0:
            return 0.7

        diff = np.abs(result_px - orig_px).mean() / 255.0
        blend_q = max(0.0, 1.0 - diff * 3.0)
        return float(min(1.0, blend_q))

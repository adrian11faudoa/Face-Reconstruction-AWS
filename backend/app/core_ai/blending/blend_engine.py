"""
Face Blending Engine
Implements seamless face blending with color matching, feathering,
histogram transfer, and Poisson image editing.
"""

import logging
from typing import Optional
import numpy as np

logger = logging.getLogger(__name__)


class BlendingEngine:
    """
    Advanced blending pipeline for seamless face integration.
    
    Pipeline:
    1. Create feathered alpha mask
    2. Color/histogram matching
    3. Poisson seamless cloning
    4. Edge correction
    5. Final composite
    """

    def blend(
        self,
        base_image: np.ndarray,
        face_image: np.ndarray,
        face_mask: np.ndarray,
        blend_strength: float = 0.85,
        method: str = "seamless",
    ) -> np.ndarray:
        """
        Blend face_image into base_image using face_mask.
        
        Args:
            base_image: Original BGR image
            face_image: Generated/swapped face BGR image (same size as base_image)
            face_mask: Binary/grayscale mask (H, W), 255 = face region
            blend_strength: 0-1, how strongly to apply the blend
            method: "seamless", "poisson", "alpha", or "histogram"
            
        Returns:
            Blended BGR image
        """
        import cv2

        # Ensure same size
        if base_image.shape != face_image.shape:
            face_image = cv2.resize(face_image, (base_image.shape[1], base_image.shape[0]))

        mask = face_mask.copy()
        if mask.max() > 1:
            mask = (mask > 127).astype(np.uint8) * 255

        if method == "seamless" or method == "poisson":
            result = self._seamless_clone(base_image, face_image, mask)
        else:
            result = self._alpha_blend(base_image, face_image, mask, blend_strength)

        # Apply blend_strength: interpolate between base and result
        if blend_strength < 1.0:
            alpha = blend_strength
            result = cv2.addWeighted(base_image, 1.0 - alpha, result, alpha, 0)

        return result

    def _seamless_clone(
        self, base: np.ndarray, src: np.ndarray, mask: np.ndarray
    ) -> np.ndarray:
        """Apply Poisson seamless cloning."""
        import cv2

        # Find center of mask
        moments = cv2.moments(mask)
        if moments["m00"] < 1:
            return self._alpha_blend(base, src, mask, 1.0)

        cx = int(moments["m10"] / moments["m00"])
        cy = int(moments["m01"] / moments["m00"])
        center = (cx, cy)

        try:
            result = cv2.seamlessClone(src, base, mask, center, cv2.NORMAL_CLONE)
            logger.debug("Poisson seamless clone applied at (%d, %d)", cx, cy)
            return result
        except cv2.error as e:
            logger.warning("Seamless clone failed: %s — using alpha blend", e)
            return self._alpha_blend(base, src, mask, 1.0)

    def _alpha_blend(
        self, base: np.ndarray, src: np.ndarray, mask: np.ndarray, strength: float
    ) -> np.ndarray:
        """Feathered alpha blending."""
        import cv2

        # Create feathered mask
        feather_mask = self._feather_mask(mask, feather_radius=20)
        alpha = (feather_mask.astype(np.float32) / 255.0) * strength
        alpha3 = np.stack([alpha] * 3, axis=-1)

        result = (src.astype(np.float32) * alpha3 + base.astype(np.float32) * (1 - alpha3))
        return result.clip(0, 255).astype(np.uint8)

    def _feather_mask(self, mask: np.ndarray, feather_radius: int = 20) -> np.ndarray:
        """Create a feathered (soft-edged) mask using Gaussian blur."""
        import cv2

        mask_float = mask.astype(np.float32)
        feathered = cv2.GaussianBlur(mask_float, (0, 0), feather_radius)
        # Normalize to [0, 255]
        feathered = np.clip(feathered, 0, 255).astype(np.uint8)
        return feathered

    def color_match(
        self, source: np.ndarray, target: np.ndarray, mask: Optional[np.ndarray] = None
    ) -> np.ndarray:
        """
        Match the color distribution of source to target (histogram matching).
        
        Args:
            source: Image to modify
            target: Reference image for color
            mask: Optional mask of region to sample from target
            
        Returns:
            Color-matched version of source
        """
        import cv2

        src_lab = cv2.cvtColor(source, cv2.COLOR_BGR2LAB).astype(np.float32)
        tgt_lab = cv2.cvtColor(target, cv2.COLOR_BGR2LAB).astype(np.float32)

        if mask is not None:
            mask_bool = mask > 127
            tgt_pixels = tgt_lab[mask_bool]
        else:
            tgt_pixels = tgt_lab.reshape(-1, 3)

        result = src_lab.copy()
        for c in range(3):
            src_mean, src_std = src_lab[:, :, c].mean(), src_lab[:, :, c].std() + 1e-8
            tgt_mean, tgt_std = tgt_pixels[:, c].mean(), tgt_pixels[:, c].std() + 1e-8
            result[:, :, c] = (src_lab[:, :, c] - src_mean) * (tgt_std / src_std) + tgt_mean

        result = np.clip(result, 0, 255).astype(np.uint8)
        return cv2.cvtColor(result, cv2.COLOR_LAB2BGR)

    def match_lighting(
        self, face: np.ndarray, scene: np.ndarray, face_mask: np.ndarray
    ) -> np.ndarray:
        """
        Adjust face lighting to match scene lighting conditions.
        Analyzes ambient light direction and intensity.
        """
        import cv2

        # Sample scene lighting from surrounding area
        scene_gray = cv2.cvtColor(scene, cv2.COLOR_BGR2GRAY).astype(np.float32)
        face_mask_inv = cv2.bitwise_not(face_mask)
        scene_region = scene_gray[face_mask_inv > 0]

        if len(scene_region) == 0:
            return face

        scene_brightness = float(scene_region.mean())
        face_gray = cv2.cvtColor(face, cv2.COLOR_BGR2GRAY).astype(np.float32)
        face_mask_bool = face_mask > 0
        face_brightness = float(face_gray[face_mask_bool].mean()) if face_mask_bool.any() else 128.0

        if face_brightness < 1:
            return face

        # Scale face brightness to match scene
        scale = scene_brightness / face_brightness
        scale = np.clip(scale, 0.5, 2.0)

        adjusted = face.astype(np.float32) * scale
        return np.clip(adjusted, 0, 255).astype(np.uint8)

    def create_face_mask(
        self,
        image: np.ndarray,
        face_detection,
        expand_ratio: float = 1.3,
        shape: str = "ellipse",
    ) -> np.ndarray:
        """
        Create a face mask from a detection bounding box.
        
        Args:
            image: BGR image
            face_detection: FaceDetection object with bbox
            expand_ratio: How much to expand the face region
            shape: "ellipse" or "rect"
            
        Returns:
            Binary mask (H, W), 255 = face region
        """
        import cv2

        h, w = image.shape[:2]
        mask = np.zeros((h, w), dtype=np.uint8)

        x1, y1, x2, y2 = face_detection.bbox.astype(int)
        cx, cy = (x1 + x2) // 2, (y1 + y2) // 2
        fw, fh = int((x2 - x1) * expand_ratio / 2), int((y2 - y1) * expand_ratio / 2)
        # Guard: ellipse axes must be >= 1 pixel
        fw, fh = max(fw, 1), max(fh, 1)

        # Clamp to image bounds
        ex1, ey1 = max(0, cx - fw), max(0, cy - fh)
        ex2, ey2 = min(w, cx + fw), min(h, cy + fh)

        if shape == "ellipse":
            ax = max(1, min(fw, w // 2))
            ay = max(1, min(fh, h // 2))
            cv2.ellipse(mask, (cx, cy), (ax, ay), 0, 0, 360, 255, -1)
        else:
            mask[ey1:ey2, ex1:ex2] = 255

        # Slight feathering
        mask = cv2.GaussianBlur(mask, (21, 21), 10)
        _, mask = cv2.threshold(mask, 10, 255, cv2.THRESH_BINARY)
        return mask

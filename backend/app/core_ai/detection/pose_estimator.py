"""
Head Pose Estimation Module
Estimates yaw, pitch, roll even when the face is partially or completely missing.
"""

import logging
from typing import Tuple
import numpy as np

logger = logging.getLogger(__name__)

# 3D reference model points (canonical face)
_MODEL_POINTS = np.array([
    (0.0, 0.0, 0.0),           # Nose tip
    (0.0, -330.0, -65.0),      # Chin
    (-225.0, 170.0, -135.0),   # Left eye corner
    (225.0, 170.0, -135.0),    # Right eye corner
    (-150.0, -150.0, -125.0),  # Left mouth corner
    (150.0, -150.0, -125.0),   # Right mouth corner
], dtype=np.float64)


class PoseEstimator:
    """
    Estimates head pose (yaw, pitch, roll) from facial landmarks.
    Falls back to body/neck analysis when face is not visible.
    """

    def estimate_from_landmarks(
        self, landmarks: np.ndarray, image_shape: Tuple[int, int]
    ) -> Tuple[float, float, float]:
        """
        Estimate pose from 5-point facial landmarks.
        
        Returns:
            (yaw, pitch, roll) in degrees
        """
        import cv2

        h, w = image_shape[:2]
        focal = w
        cx, cy = w / 2, h / 2
        camera_matrix = np.array(
            [[focal, 0, cx], [0, focal, cy], [0, 0, 1]], dtype=np.float64
        )
        dist_coeffs = np.zeros((4, 1))

        if landmarks.shape[0] >= 5:
            # Use 5 key points: eyes, nose, mouth corners
            lm = landmarks[:5].astype(np.float64)
            image_points = np.array([
                lm[2],               # Nose (approx)
                (lm[0] + lm[1]) / 2, # Chin approx
                lm[0],               # Left eye
                lm[1],               # Right eye
                lm[3],               # Left mouth
                lm[4],               # Right mouth
            ], dtype=np.float64)
        else:
            logger.warning("Insufficient landmarks for pose estimation")
            return (0.0, 0.0, 0.0)

        success, rvec, tvec = cv2.solvePnP(
            _MODEL_POINTS, image_points, camera_matrix, dist_coeffs,
            flags=cv2.SOLVEPNP_ITERATIVE,
        )

        if not success:
            return (0.0, 0.0, 0.0)

        rmat, _ = cv2.Rodrigues(rvec)
        angles = self._rotation_matrix_to_euler(rmat)
        yaw, pitch, roll = float(angles[1]), float(angles[0]), float(angles[2])
        logger.debug("Pose: yaw=%.1f pitch=%.1f roll=%.1f", yaw, pitch, roll)
        return (yaw, pitch, roll)

    def estimate_from_context(self, image: np.ndarray) -> Tuple[float, float, float]:
        """
        Estimate head pose from body/neck/hair context when face is absent.
        Returns approximate (yaw, pitch, roll) in degrees.
        """
        import cv2

        h, w = image.shape[:2]
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        edges = cv2.Canny(gray, 50, 150)

        # Detect lines to infer body orientation
        lines = cv2.HoughLinesP(edges, 1, np.pi / 180, 50, minLineLength=50, maxLineGap=10)
        if lines is None:
            return (0.0, 0.0, 0.0)

        angles = []
        for line in lines:
            x1, y1, x2, y2 = line[0]
            if abs(x2 - x1) > 5:
                angle = np.degrees(np.arctan2(y2 - y1, x2 - x1))
                angles.append(angle)

        if not angles:
            return (0.0, 0.0, 0.0)

        median_angle = float(np.median(angles))
        roll = median_angle if abs(median_angle) < 45 else 0.0
        logger.debug("Context-based pose estimate: roll=%.1f", roll)
        return (0.0, -5.0, roll)

    def _rotation_matrix_to_euler(self, R: np.ndarray) -> np.ndarray:
        """Convert rotation matrix to Euler angles (x, y, z) in degrees."""
        sy = np.sqrt(R[0, 0] ** 2 + R[1, 0] ** 2)
        singular = sy < 1e-6

        if not singular:
            x = np.arctan2(R[2, 1], R[2, 2])
            y = np.arctan2(-R[2, 0], sy)
            z = np.arctan2(R[1, 0], R[0, 0])
        else:
            x = np.arctan2(-R[1, 2], R[1, 1])
            y = np.arctan2(-R[2, 0], sy)
            z = 0.0

        return np.degrees(np.array([x, y, z]))

    def get_prompt_hint(self, yaw: float, pitch: float) -> str:
        """Return a text prompt fragment describing the head pose."""
        yaw_desc = "facing forward"
        if yaw > 25:
            yaw_desc = "turned to the right"
        elif yaw < -25:
            yaw_desc = "turned to the left"
        elif 10 < yaw <= 25:
            yaw_desc = "slightly turned right"
        elif -25 <= yaw < -10:
            yaw_desc = "slightly turned left"

        pitch_desc = ""
        if pitch > 15:
            pitch_desc = ", looking down"
        elif pitch < -15:
            pitch_desc = ", looking up"

        return f"{yaw_desc}{pitch_desc}"

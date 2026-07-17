"""
Face Detection Module
Uses InsightFace for robust face detection and landmark extraction.
"""

import logging
from dataclasses import dataclass
from typing import List, Optional, Tuple
import numpy as np

logger = logging.getLogger(__name__)


@dataclass
class FaceDetection:
    """Represents a detected face with its properties."""
    bbox: np.ndarray          # [x1, y1, x2, y2]
    landmarks: np.ndarray     # 5-point or 68-point landmarks
    confidence: float
    embedding: Optional[np.ndarray] = None
    age: Optional[int] = None
    gender: Optional[str] = None
    pose: Optional[Tuple[float, float, float]] = None  # yaw, pitch, roll
    mask: Optional[np.ndarray] = None

    @property
    def center(self) -> Tuple[float, float]:
        x1, y1, x2, y2 = self.bbox
        return ((x1 + x2) / 2, (y1 + y2) / 2)

    @property
    def size(self) -> Tuple[float, float]:
        x1, y1, x2, y2 = self.bbox
        return (x2 - x1, y2 - y1)

    @property
    def area(self) -> float:
        w, h = self.size
        return w * h


class FaceDetector:
    """
    Multi-backend face detector with InsightFace as primary.
    Falls back to OpenCV Haar cascades if InsightFace unavailable.
    """

    def __init__(self, use_gpu: bool = True, model_name: str = "buffalo_l"):
        self.use_gpu = use_gpu
        self.model_name = model_name
        self._app = None
        self._fallback = None
        self._initialize()

    def _initialize(self):
        """Initialize InsightFace or fallback detector."""
        try:
            import insightface
            from insightface.app import FaceAnalysis

            provider = "CUDAExecutionProvider" if self.use_gpu else "CPUExecutionProvider"
            self._app = FaceAnalysis(
                name=self.model_name,
                providers=[provider, "CPUExecutionProvider"],
            )
            self._app.prepare(ctx_id=0 if self.use_gpu else -1, det_size=(640, 640))
            logger.info("InsightFace initialized (GPU=%s)", self.use_gpu)
        except ImportError:
            logger.warning("InsightFace not available, using OpenCV fallback")
            self._init_fallback()
        except Exception as e:
            logger.warning("InsightFace init failed: %s — using fallback", e)
            self._init_fallback()

    def _init_fallback(self):
        """Initialize OpenCV Haar cascade as fallback."""
        import cv2
        cascade_path = cv2.data.haarcascades + "haarcascade_frontalface_default.xml"
        self._fallback = cv2.CascadeClassifier(cascade_path)
        logger.info("OpenCV fallback detector initialized")

    def detect(self, image: np.ndarray) -> List[FaceDetection]:
        """
        Detect all faces in an image.
        
        Args:
            image: BGR numpy array (H, W, 3)
            
        Returns:
            List of FaceDetection objects sorted by confidence descending
        """
        if self._app is not None:
            return self._detect_insightface(image)
        return self._detect_opencv(image)

    def _detect_insightface(self, image: np.ndarray) -> List[FaceDetection]:
        """Detect faces using InsightFace."""
        import cv2
        rgb = cv2.cvtColor(image, cv2.COLOR_BGR2RGB)
        faces = self._app.get(rgb)

        detections = []
        for face in faces:
            bbox = face.bbox.astype(int)
            lm = face.kps if hasattr(face, "kps") else None
            pose = None
            if hasattr(face, "pose"):
                pose = tuple(face.pose)
            det = FaceDetection(
                bbox=bbox,
                landmarks=lm,
                confidence=float(face.det_score),
                embedding=face.normed_embedding if hasattr(face, "normed_embedding") else None,
                age=int(face.age) if hasattr(face, "age") else None,
                gender="male" if (hasattr(face, "gender") and face.gender == 1) else "female",
                pose=pose,
            )
            detections.append(det)

        detections.sort(key=lambda d: d.confidence, reverse=True)
        logger.debug("InsightFace detected %d face(s)", len(detections))
        return detections

    def _detect_opencv(self, image: np.ndarray) -> List[FaceDetection]:
        """Detect faces using OpenCV Haar cascade."""
        import cv2
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        faces = self._fallback.detectMultiScale(gray, 1.1, 4, minSize=(30, 30))

        detections = []
        for (x, y, w, h) in faces:
            bbox = np.array([x, y, x + w, y + h])
            cx, cy = x + w // 2, y + h // 2
            lm = np.array([[cx, y + h // 4], [cx, cy], [cx, cy + h // 4],
                           [x + w // 4, cy + h // 3], [x + 3 * w // 4, cy + h // 3]])
            det = FaceDetection(bbox=bbox, landmarks=lm, confidence=0.8)
            detections.append(det)

        logger.debug("OpenCV detected %d face(s)", len(detections))
        return detections

    def detect_largest(self, image: np.ndarray) -> Optional[FaceDetection]:
        """Return the largest detected face."""
        detections = self.detect(image)
        if not detections:
            return None
        return max(detections, key=lambda d: d.area)

    def detect_head_region(self, image: np.ndarray) -> Optional[np.ndarray]:
        """
        Attempt to locate a head region even when face is not visible.
        Uses skin tone analysis and contour detection.
        
        Returns bbox [x1, y1, x2, y2] or None
        """
        import cv2

        h, w = image.shape[:2]
        hsv = cv2.cvtColor(image, cv2.COLOR_BGR2HSV)

        # Skin tone mask (broad range)
        lower = np.array([0, 15, 50], dtype=np.uint8)
        upper = np.array([25, 170, 255], dtype=np.uint8)
        mask = cv2.inRange(hsv, lower, upper)

        # Morphological cleanup
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (15, 15))
        mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel)
        mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, kernel)

        contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        if not contours:
            return None

        largest = max(contours, key=cv2.contourArea)
        x, y, cw, ch = cv2.boundingRect(largest)

        # Expand region slightly
        pad = int(min(cw, ch) * 0.15)
        x1 = max(0, x - pad)
        y1 = max(0, y - pad)
        x2 = min(w, x + cw + pad)
        y2 = min(h, y + ch + pad)

        logger.debug("Head region estimated at [%d,%d,%d,%d]", x1, y1, x2, y2)
        return np.array([x1, y1, x2, y2])

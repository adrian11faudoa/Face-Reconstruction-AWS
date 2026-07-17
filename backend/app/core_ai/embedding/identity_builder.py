"""
Face Embedding & Identity Builder
Extracts ArcFace embeddings from multiple reference images and builds a unified identity profile.
"""

import logging
from dataclasses import dataclass, field
from typing import List, Optional, Dict, Any
import numpy as np

logger = logging.getLogger(__name__)


@dataclass
class IdentityProfile:
    """Unified identity extracted from multiple reference photos."""
    embedding: np.ndarray                    # Mean ArcFace embedding (512-d)
    embedding_std: np.ndarray                # Standard deviation across references
    n_references: int = 0
    quality_score: float = 0.0              # 0-1 quality of identity extraction
    face_attributes: Dict[str, Any] = field(default_factory=dict)
    raw_embeddings: List[np.ndarray] = field(default_factory=list)

    def similarity(self, other_embedding: np.ndarray) -> float:
        """Cosine similarity between this identity and another embedding."""
        a = self.embedding / (np.linalg.norm(self.embedding) + 1e-8)
        b = other_embedding / (np.linalg.norm(other_embedding) + 1e-8)
        return float(np.dot(a, b))

    @property
    def is_valid(self) -> bool:
        return self.n_references > 0 and self.quality_score > 0.1


class IdentityBuilder:
    """
    Builds a unified identity profile from multiple reference photos.
    Uses InsightFace ArcFace embeddings.
    """

    def __init__(self, face_detector=None):
        self._detector = face_detector
        self._face_app = None
        self._initialize()

    def _initialize(self):
        """Initialize InsightFace for embedding extraction."""
        try:
            from insightface.app import FaceAnalysis
            self._face_app = FaceAnalysis(name="buffalo_l", providers=["CPUExecutionProvider"])
            self._face_app.prepare(ctx_id=-1, det_size=(640, 640))
            logger.info("IdentityBuilder initialized with InsightFace ArcFace")
        except ImportError:
            logger.warning("InsightFace not available; identity features limited")

    def extract_embedding(self, image: np.ndarray) -> Optional[np.ndarray]:
        """
        Extract ArcFace embedding from a single image.
        
        Args:
            image: BGR image numpy array
            
        Returns:
            512-dimensional normalized embedding, or None if no face found
        """
        if self._face_app is None:
            return self._fallback_embedding(image)

        import cv2
        rgb = cv2.cvtColor(image, cv2.COLOR_BGR2RGB)
        faces = self._face_app.get(rgb)

        if not faces:
            logger.warning("No face detected in reference image")
            return None

        # Take the face with highest detection score
        best = max(faces, key=lambda f: f.det_score)
        if hasattr(best, "normed_embedding"):
            return best.normed_embedding.copy()

        return None

    def _fallback_embedding(self, image: np.ndarray) -> Optional[np.ndarray]:
        """Generate a synthetic embedding using image statistics as fallback."""
        import cv2
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        # Detect face region
        cascade = cv2.CascadeClassifier(
            cv2.data.haarcascades + "haarcascade_frontalface_default.xml"
        )
        faces = cascade.detectMultiScale(gray, 1.1, 4)
        if len(faces) == 0:
            return None

        x, y, w, h = faces[0]
        face_crop = cv2.resize(gray[y:y+h, x:x+w], (64, 64)).astype(np.float32)
        # Simple DCT-based pseudo-embedding
        import cv2 as _cv2
        dct = _cv2.dct(face_crop)
        flat = dct[:16, :16].flatten()
        norm = np.linalg.norm(flat)
        return (flat / (norm + 1e-8)).astype(np.float32)

    def build_identity(self, reference_images: List[np.ndarray]) -> IdentityProfile:
        """
        Build a unified identity profile from multiple reference images.
        
        Args:
            reference_images: List of BGR images
            
        Returns:
            IdentityProfile with mean embedding and quality metrics
        """
        if not reference_images:
            raise ValueError("No reference images provided")

        embeddings = []
        attributes_list = []

        for i, img in enumerate(reference_images):
            emb = self.extract_embedding(img)
            if emb is not None:
                embeddings.append(emb)
                attrs = self._extract_attributes(img)
                if attrs:
                    attributes_list.append(attrs)
                logger.debug("Reference %d: embedding extracted (shape=%s)", i + 1, emb.shape)
            else:
                logger.warning("Reference %d: no face found, skipping", i + 1)

        if not embeddings:
            logger.error("Failed to extract any valid embeddings from references")
            # Return empty profile
            dummy = np.zeros(512, dtype=np.float32)
            return IdentityProfile(
                embedding=dummy,
                embedding_std=np.zeros(512, dtype=np.float32),
                n_references=0,
                quality_score=0.0,
            )

        emb_array = np.stack(embeddings, axis=0)

        # Compute weighted mean (weight by inter-embedding similarity)
        mean_emb = self._robust_mean(emb_array)
        std_emb = emb_array.std(axis=0)

        # Quality: average pairwise similarity
        quality = self._compute_quality(emb_array)

        # Aggregate face attributes
        merged_attrs = self._merge_attributes(attributes_list)

        profile = IdentityProfile(
            embedding=mean_emb,
            embedding_std=std_emb,
            n_references=len(embeddings),
            quality_score=quality,
            face_attributes=merged_attrs,
            raw_embeddings=embeddings,
        )

        logger.info(
            "Identity built from %d reference(s) — quality=%.3f",
            len(embeddings), quality,
        )
        return profile

    def _robust_mean(self, embeddings: np.ndarray) -> np.ndarray:
        """Compute a robust mean embedding, down-weighting outliers."""
        if len(embeddings) == 1:
            return embeddings[0].copy()

        # Compute pairwise cosine similarities to mean
        mean_emb = embeddings.mean(axis=0)
        mean_emb /= np.linalg.norm(mean_emb) + 1e-8

        weights = []
        for emb in embeddings:
            norm_emb = emb / (np.linalg.norm(emb) + 1e-8)
            sim = float(np.dot(mean_emb, norm_emb))
            weights.append(max(0.1, sim))

        weights = np.array(weights)
        weights /= weights.sum()
        weighted = (embeddings * weights[:, None]).sum(axis=0)
        weighted /= np.linalg.norm(weighted) + 1e-8
        return weighted

    def _compute_quality(self, embeddings: np.ndarray) -> float:
        """Compute mean pairwise cosine similarity as quality score."""
        if len(embeddings) == 1:
            return 1.0

        n = len(embeddings)
        sims = []
        for i in range(n):
            for j in range(i + 1, n):
                a = embeddings[i] / (np.linalg.norm(embeddings[i]) + 1e-8)
                b = embeddings[j] / (np.linalg.norm(embeddings[j]) + 1e-8)
                sims.append(float(np.dot(a, b)))

        return float(np.mean(sims)) if sims else 1.0

    def _extract_attributes(self, image: np.ndarray) -> Optional[dict]:
        """Extract face attributes from an image."""
        if self._face_app is None:
            return None

        import cv2
        rgb = cv2.cvtColor(image, cv2.COLOR_BGR2RGB)
        faces = self._face_app.get(rgb)
        if not faces:
            return None

        best = max(faces, key=lambda f: f.det_score)
        attrs = {}
        if hasattr(best, "age"):
            attrs["age"] = int(best.age)
        if hasattr(best, "gender"):
            attrs["gender"] = "male" if best.gender == 1 else "female"
        return attrs

    def _merge_attributes(self, attrs_list: List[dict]) -> dict:
        """Merge face attributes from multiple references."""
        if not attrs_list:
            return {}

        merged = {}
        ages = [a["age"] for a in attrs_list if "age" in a]
        if ages:
            merged["age"] = int(np.median(ages))

        genders = [a["gender"] for a in attrs_list if "gender" in a]
        if genders:
            from collections import Counter
            merged["gender"] = Counter(genders).most_common(1)[0][0]

        return merged

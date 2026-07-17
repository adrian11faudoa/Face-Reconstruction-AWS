"""
Core Processing Pipeline
Orchestrates detection → identity → generation → blending → restoration.
"""

import logging
from enum import Enum
from dataclasses import dataclass
from typing import List, Optional, Callable
import numpy as np

from app.core_ai.detection.face_detector import FaceDetector
from app.core_ai.detection.pose_estimator import PoseEstimator
from app.core_ai.embedding.identity_builder import IdentityBuilder
from app.core_ai.generation.face_generator import FaceGenerator, GenerationMode
from app.core_ai.generation.face_swapper import FaceSwapper
from app.core_ai.blending.blend_engine import BlendingEngine
from app.core_ai.restoration.face_restorer import FaceRestorer
from app.ai_utils.metrics import MetricsCalculator, QualityMetrics

logger = logging.getLogger(__name__)


class ProcessMode(Enum):
    FACE_SWAP = "face_swap"
    RECONSTRUCTION = "reconstruction"
    FULL_GENERATION = "full_generation"


@dataclass
class ProcessRequest:
    target_image: np.ndarray
    reference_images: List[np.ndarray]
    mode: ProcessMode
    identity_strength: float = 0.85
    realism_strength: float = 0.75
    restoration_strength: float = 0.70
    blend_strength: float = 0.80
    seed: int = -1
    num_steps: int = 30


@dataclass
class ProcessResult:
    success: bool
    result_image: Optional[np.ndarray]
    metrics: Optional[QualityMetrics]
    error: Optional[str] = None
    face_mask: Optional[np.ndarray] = None


class ProcessingPipeline:
    """
    Main processing pipeline for all three modes:
    - Face Swap: replace existing face with reference identity
    - Reconstruction: rebuild partial/damaged face
    - Full Generation: generate complete face when absent
    """

    def __init__(self, settings=None):
        self.settings = settings
        use_gpu = settings.processing.use_gpu if settings else True

        self.detector = FaceDetector(use_gpu=use_gpu)
        self.pose_estimator = PoseEstimator()
        self.identity_builder = IdentityBuilder()
        self.generator = FaceGenerator(settings=settings, use_gpu=use_gpu)
        self.swapper = FaceSwapper(use_gpu=use_gpu)
        self.blender = BlendingEngine()
        self.restorer = FaceRestorer(use_gpu=use_gpu)
        self.metrics_calc = MetricsCalculator()

        logger.info("ProcessingPipeline initialized")

    def process(
        self,
        request: ProcessRequest,
        progress_callback: Optional[Callable[[int, str], None]] = None,
    ) -> ProcessResult:
        """
        Execute the full processing pipeline.
        
        Args:
            request: ProcessRequest with all parameters
            progress_callback: Called with (percent, message) during processing
            
        Returns:
            ProcessResult with output image and metrics
        """
        def progress(pct: int, msg: str):
            logger.info("[%d%%] %s", pct, msg)
            if progress_callback:
                progress_callback(pct, msg)

        try:
            progress(5, "Validating inputs…")
            if request.target_image is None:
                return ProcessResult(success=False, result_image=None, metrics=None,
                                     error="No target image provided")
            if not request.reference_images:
                return ProcessResult(success=False, result_image=None, metrics=None,
                                     error="No reference images provided")

            # Step 1: Build identity from references
            progress(10, "Analyzing reference photos…")
            identity = self.identity_builder.build_identity(request.reference_images)
            if not identity.is_valid:
                return ProcessResult(success=False, result_image=None, metrics=None,
                                     error="Could not extract face identity from reference photos. "
                                           "Please use clearer photos with visible faces.")

            progress(25, f"Identity built from {identity.n_references} reference(s) "
                         f"(quality: {identity.quality_score:.0%})")

            # Step 2: Detect face(s) in target
            progress(30, "Analyzing target image…")
            target_faces = self.detector.detect(request.target_image)
            has_face = len(target_faces) > 0

            # Step 3: Route to appropriate mode
            if request.mode == ProcessMode.FACE_SWAP and has_face:
                result_img, face_mask = self._run_face_swap(
                    request, identity, target_faces, progress
                )
            elif request.mode == ProcessMode.RECONSTRUCTION:
                result_img, face_mask = self._run_reconstruction(
                    request, identity, target_faces, progress
                )
            else:
                # Full generation or swap with no face detected
                result_img, face_mask = self._run_full_generation(
                    request, identity, target_faces, progress
                )

            # Step 4: Face restoration
            progress(80, "Applying face restoration…")
            result_img = self.restorer.restore(
                result_img,
                face_mask=face_mask,
                strength=request.restoration_strength,
            )

            # Step 5: Quality metrics
            progress(92, "Computing quality metrics…")
            metrics = self.metrics_calc.compute(
                result_img, request.target_image, identity, face_mask
            )

            progress(100, "Done!")
            return ProcessResult(
                success=True,
                result_image=result_img,
                metrics=metrics,
                face_mask=face_mask,
            )

        except Exception as e:
            logger.exception("Pipeline error: %s", e)
            return ProcessResult(success=False, result_image=None, metrics=None, error=str(e))

    def _run_face_swap(self, request, identity, target_faces, progress):
        """Mode 1: Replace existing face."""
        progress(40, "Performing face swap…")

        # Initialize swapper
        self.swapper.initialize()

        result = self.swapper.swap(
            target_image=request.target_image,
            source_embedding=identity.embedding,
            target_face=target_faces[0] if target_faces else None,
        )

        # Create face mask for blending
        face_mask = self.blender.create_face_mask(
            request.target_image, target_faces[0], expand_ratio=1.2
        )

        progress(60, "Blending faces…")
        result = self.blender.blend(
            base_image=request.target_image,
            face_image=result,
            face_mask=face_mask,
            blend_strength=request.blend_strength,
            method="seamless",
        )

        # Color matching
        progress(70, "Matching colors and lighting…")
        result = self.blender.color_match(result, request.target_image, mask=face_mask)
        result = self.blender.match_lighting(result, request.target_image, face_mask)

        return result, face_mask

    def _run_reconstruction(self, request, identity, target_faces, progress):
        """Mode 2: Reconstruct partial/damaged face."""
        progress(38, "Analyzing face damage/occlusion…")

        # Determine face mask — cover damaged/missing areas
        if target_faces:
            face_mask = self.blender.create_face_mask(
                request.target_image, target_faces[0], expand_ratio=1.4
            )
            pose = target_faces[0].pose or (0.0, 0.0, 0.0)
        else:
            # No face at all — fall back to full generation
            logger.info("No face in target — switching to full generation mode")
            return self._run_full_generation(request, identity, target_faces, progress)

        progress(45, "Generating reconstructed regions…")
        self.generator.initialize()
        result = self.generator.generate_face(
            target_image=request.target_image,
            face_mask=face_mask,
            identity_profile=identity,
            pose=pose,
            mode=GenerationMode.RECONSTRUCTION,
            strength=request.realism_strength,
            num_steps=request.num_steps,
            seed=request.seed,
        )

        progress(65, "Blending reconstruction…")
        result = self.blender.blend(
            base_image=request.target_image,
            face_image=result,
            face_mask=face_mask,
            blend_strength=request.blend_strength,
            method="seamless",
        )
        result = self.blender.color_match(result, request.target_image, mask=face_mask)
        return result, face_mask

    def _run_full_generation(self, request, identity, target_faces, progress):
        """Mode 3: Generate complete face."""
        progress(38, "Estimating head position and orientation…")

        # Estimate head region
        head_bbox = self.detector.detect_head_region(request.target_image)
        if head_bbox is None and target_faces:
            head_bbox = target_faces[0].bbox
        elif head_bbox is None:
            # Use center of image as fallback
            h, w = request.target_image.shape[:2]
            head_bbox = np.array([w//4, h//6, 3*w//4, 3*h//4])

        # Estimate pose from context
        if target_faces and target_faces[0].pose:
            pose = target_faces[0].pose
        else:
            pose = self.pose_estimator.estimate_from_context(request.target_image)

        progress(42, f"Head pose estimated (yaw={pose[0]:.1f}°)")

        # Create generation mask over estimated face region
        h, w = request.target_image.shape[:2]
        face_mask = np.zeros((h, w), dtype=np.uint8)
        import cv2
        x1, y1, x2, y2 = head_bbox.astype(int)
        cx, cy = (x1 + x2) // 2, (y1 + y2) // 2
        rw, rh = max((x2 - x1) // 2, 1), max((y2 - y1) // 2, 1)
        cv2.ellipse(face_mask, (cx, cy), (rw, rh), 0, 0, 360, 255, -1)

        progress(50, "Generating face from identity…")
        self.generator.initialize()
        result = self.generator.generate_face(
            target_image=request.target_image,
            face_mask=face_mask,
            identity_profile=identity,
            pose=pose,
            mode=GenerationMode.FULL_GENERATION,
            strength=request.realism_strength,
            num_steps=request.num_steps,
            seed=request.seed,
        )

        progress(68, "Seamlessly blending generated face…")
        result = self.blender.blend(
            base_image=request.target_image,
            face_image=result,
            face_mask=face_mask,
            blend_strength=request.blend_strength,
            method="seamless",
        )
        result = self.blender.color_match(result, request.target_image, mask=face_mask)
        result = self.blender.match_lighting(result, request.target_image, face_mask)

        return result, face_mask

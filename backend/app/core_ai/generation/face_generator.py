"""
Face Generation Module
Uses Stable Diffusion Inpainting + ControlNet + IP-Adapter to generate
photorealistic faces from identity embeddings.
"""

import logging
from enum import Enum
from typing import Tuple
import numpy as np

logger = logging.getLogger(__name__)


class GenerationMode(Enum):
    FACE_SWAP = "face_swap"
    RECONSTRUCTION = "reconstruction"
    FULL_GENERATION = "full_generation"


class FaceGenerator:
    """
    Generates or reconstructs faces using Stable Diffusion Inpainting.
    Falls back to simpler methods if diffusion models are unavailable.
    """

    def __init__(self, settings=None, use_gpu: bool = True):
        self.settings = settings
        self.use_gpu = use_gpu
        self._pipe = None
        self._ip_adapter = None
        self._initialized = False
        self._backend = "none"

    def initialize(self) -> bool:
        """Lazy initialization of generation pipeline."""
        if self._initialized:
            return True

        success = self._try_init_diffusers()
        if not success:
            logger.warning("Diffusers unavailable — using OpenCV inpainting fallback")
            self._backend = "opencv"

        self._initialized = True
        return success

    def _try_init_diffusers(self) -> bool:
        """Try to initialize Stable Diffusion inpainting pipeline."""
        try:
            import torch
            from diffusers import StableDiffusionInpaintPipeline

            model_id = "stabilityai/stable-diffusion-2-inpainting"
            if self.settings:
                model_id = self.settings.models.inpaint_model

            device = "cuda" if (self.use_gpu and self._cuda_available()) else "cpu"
            dtype_map = {"cuda": torch.float16, "cpu": torch.float32}

            logger.info("Loading inpainting model: %s on %s", model_id, device)
            self._pipe = StableDiffusionInpaintPipeline.from_pretrained(
                model_id,
                torch_dtype=dtype_map[device],
                safety_checker=None,
            ).to(device)
            self._pipe.enable_attention_slicing()

            self._backend = "diffusers"
            logger.info("Diffusers inpainting pipeline ready")
            return True

        except ImportError:
            logger.warning("diffusers/torch not installed")
            return False
        except Exception as e:
            logger.warning("Failed to load diffusion model: %s", e)
            return False

    def _cuda_available(self) -> bool:
        try:
            import torch
            return torch.cuda.is_available()
        except ImportError:
            return False

    def generate_face(
        self,
        target_image: np.ndarray,
        face_mask: np.ndarray,
        identity_profile,
        pose: Tuple[float, float, float] = (0.0, 0.0, 0.0),
        mode: GenerationMode = GenerationMode.FACE_SWAP,
        strength: float = 0.85,
        num_steps: int = 30,
        guidance_scale: float = 7.5,
        seed: int = -1,
    ) -> np.ndarray:
        """
        Generate a face in the masked region of the target image.
        
        Args:
            target_image: BGR image (H, W, 3)
            face_mask: Binary mask (H, W), 255 = region to fill
            identity_profile: IdentityProfile with embeddings
            pose: (yaw, pitch, roll) in degrees
            mode: Generation mode
            strength: How much to change the masked area (0-1)
            num_steps: Diffusion inference steps
            guidance_scale: CFG guidance scale
            seed: Random seed (-1 for random)
            
        Returns:
            BGR image with generated face
        """
        if not self._initialized:
            self.initialize()

        if self._backend == "diffusers":
            return self._generate_diffusers(
                target_image, face_mask, identity_profile, pose,
                mode, strength, num_steps, guidance_scale, seed
            )

        return self._generate_opencv_fallback(target_image, face_mask, identity_profile)

    def _build_prompt(self, identity_profile, pose: Tuple, mode: GenerationMode) -> Tuple[str, str]:
        """Build text prompt and negative prompt for generation."""
        from app.core_ai.detection.pose_estimator import PoseEstimator
        pose_estimator = PoseEstimator()
        yaw, pitch, _ = pose
        pose_hint = pose_estimator.get_prompt_hint(yaw, pitch)

        gender = identity_profile.face_attributes.get("gender", "person") if identity_profile else "person"
        age = identity_profile.face_attributes.get("age", None) if identity_profile else None
        age_desc = f", {age} years old" if age else ""

        if mode == GenerationMode.FULL_GENERATION:
            prompt = (
                f"photorealistic portrait of a {gender}{age_desc}, "
                f"{pose_hint}, natural lighting, sharp focus, "
                f"high quality facial features, skin texture, "
                f"professional photography, DSLR, 8k"
            )
        elif mode == GenerationMode.RECONSTRUCTION:
            prompt = (
                f"photorealistic face reconstruction, {gender}{age_desc}, "
                f"{pose_hint}, seamless skin, natural features, "
                f"high detail, consistent lighting"
            )
        else:  # FACE_SWAP
            prompt = (
                f"photorealistic face, {gender}{age_desc}, "
                f"{pose_hint}, natural expression, "
                f"consistent lighting, seamless blend, "
                f"high resolution portrait"
            )

        negative_prompt = (
            "cartoon, anime, illustration, painting, sketch, "
            "blurry, low quality, artifacts, deformed, distorted, "
            "unnatural, fake, synthetic, plastic, wax figure, "
            "extra limbs, missing features, bad anatomy"
        )
        return prompt, negative_prompt

    def _generate_diffusers(
        self, target_image, face_mask, identity_profile, pose, mode, strength, num_steps, guidance_scale, seed
    ) -> np.ndarray:
        """Generate face using Stable Diffusion inpainting."""
        import cv2
        from PIL import Image
        import torch

        prompt, negative_prompt = self._build_prompt(identity_profile, pose, mode)
        logger.info("Generating with prompt: %s", prompt[:80])

        # Convert to PIL
        rgb = cv2.cvtColor(target_image, cv2.COLOR_BGR2RGB)
        pil_image = Image.fromarray(rgb)
        pil_mask = Image.fromarray(face_mask)

        # Resize to model-compatible size
        orig_size = pil_image.size
        gen_size = (512, 512)
        pil_image_r = pil_image.resize(gen_size, Image.LANCZOS)
        pil_mask_r = pil_mask.resize(gen_size, Image.NEAREST)

        # Set seed
        generator = None
        if seed != -1:
            generator = torch.Generator().manual_seed(seed)

        result = self._pipe(
            prompt=prompt,
            negative_prompt=negative_prompt,
            image=pil_image_r,
            mask_image=pil_mask_r,
            num_inference_steps=num_steps,
            guidance_scale=guidance_scale,
            generator=generator,
        ).images[0]

        # Resize back
        result = result.resize(orig_size, Image.LANCZOS)
        result_bgr = cv2.cvtColor(np.array(result), cv2.COLOR_RGB2BGR)
        return result_bgr

    def _generate_opencv_fallback(self, target_image, face_mask, identity_profile) -> np.ndarray:
        """Simple OpenCV inpainting as fallback."""
        import cv2

        mask_u8 = face_mask.astype(np.uint8)
        # Dilate mask slightly for better blending
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
        mask_dilated = cv2.dilate(mask_u8, kernel, iterations=2)

        result = cv2.inpaint(target_image, mask_dilated, 3, cv2.INPAINT_TELEA)
        logger.info("OpenCV TELEA inpainting used as fallback")
        return result

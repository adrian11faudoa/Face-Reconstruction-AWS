"""
Face Restoration Module
Uses GFPGAN and CodeFormer for artifact removal and detail enhancement.
"""

import logging
from pathlib import Path
from typing import Optional
import numpy as np

logger = logging.getLogger(__name__)

ROOT = Path(__file__).parent.parent.parent
WEIGHTS_DIR = ROOT / "models" / "weights"


class FaceRestorer:
    """
    Post-processing face restoration pipeline.
    Attempts GFPGAN first, then CodeFormer, then falls back to simple sharpening.
    """

    def __init__(self, use_gpu: bool = True, strength: float = 0.7):
        self.use_gpu = use_gpu
        self.strength = strength
        self._gfpgan = None
        self._codeformer = None
        self._backend = "none"
        self._initialized = False

    def initialize(self) -> bool:
        """Lazy init."""
        if self._initialized:
            return True
        self._initialized = True

        if self._try_init_gfpgan():
            return True
        if self._try_init_codeformer():
            return True

        logger.warning("No restoration model loaded — using OpenCV sharpening fallback")
        self._backend = "opencv"
        return False

    def _try_init_gfpgan(self) -> bool:
        try:
            from gfpgan import GFPGANer

            model_path = WEIGHTS_DIR / "GFPGANv1.4.pth"
            if not model_path.exists():
                logger.warning("GFPGANv1.4.pth not found at %s", model_path)
                return False

            device = "cuda" if self.use_gpu else "cpu"
            self._gfpgan = GFPGANer(
                model_path=str(model_path),
                upscale=2,
                arch="clean",
                channel_multiplier=2,
                bg_upsampler=None,
                device=device,
            )
            self._backend = "gfpgan"
            logger.info("GFPGAN initialized")
            return True
        except ImportError:
            logger.warning("gfpgan package not installed")
            return False
        except Exception as e:
            logger.warning("GFPGAN init failed: %s", e)
            return False

    def _try_init_codeformer(self) -> bool:
        try:
            from basicsr.archs.codeformer_arch import CodeFormer as CF
            import torch

            model_path = WEIGHTS_DIR / "codeformer.pth"
            if not model_path.exists():
                logger.warning("codeformer.pth not found at %s", model_path)
                return False

            device = torch.device("cuda" if self.use_gpu else "cpu")
            net = CF(
                dim_embd=512,
                codebook_size=1024,
                n_head=8,
                n_layers=9,
                connect_list=["32", "64", "128", "256"],
            ).to(device)

            ckpt = torch.load(str(model_path), map_location=device)
            net.load_state_dict(ckpt["params_ema"])
            net.eval()
            self._codeformer = (net, device)
            self._backend = "codeformer"
            logger.info("CodeFormer initialized")
            return True
        except ImportError:
            logger.warning("basicsr/codeformer not installed")
            return False
        except Exception as e:
            logger.warning("CodeFormer init failed: %s", e)
            return False

    def restore(
        self,
        image: np.ndarray,
        face_mask: Optional[np.ndarray] = None,
        strength: Optional[float] = None,
    ) -> np.ndarray:
        """
        Apply face restoration to the image.
        
        Args:
            image: BGR image
            face_mask: Optional mask to apply restoration only to face region
            strength: Override instance strength (0-1)
            
        Returns:
            Restored BGR image
        """
        if not self._initialized:
            self.initialize()

        s = strength if strength is not None else self.strength

        if self._backend == "gfpgan":
            return self._restore_gfpgan(image, s)
        elif self._backend == "codeformer":
            return self._restore_codeformer(image, s)
        else:
            return self._restore_opencv(image, s)

    def _restore_gfpgan(self, image: np.ndarray, strength: float) -> np.ndarray:
        """Restore using GFPGAN."""
        try:
            # Try with weight= param (gfpgan >= 1.3.4)
            try:
                _, _, restored = self._gfpgan.enhance(
                    image,
                    has_aligned=False,
                    only_center_face=False,
                    paste_back=True,
                    weight=strength,
                )
            except TypeError:
                # Older gfpgan versions don't have weight=
                _, _, restored = self._gfpgan.enhance(
                    image,
                    has_aligned=False,
                    only_center_face=False,
                    paste_back=True,
                )
            if restored is not None:
                logger.debug("GFPGAN restoration applied")
                return restored
        except Exception as e:
            logger.warning("GFPGAN restore failed: %s", e)
        return image

    def _restore_codeformer(self, image: np.ndarray, strength: float) -> np.ndarray:
        """Restore using CodeFormer."""
        try:
            import torch
            import cv2
            from torchvision.transforms.functional import normalize

            net, device = self._codeformer
            # Preprocess
            img_t = torch.from_numpy(image).permute(2, 0, 1).float() / 255.0
            img_t = img_t.unsqueeze(0).to(device)
            img_t = normalize(img_t, [0.5, 0.5, 0.5], [0.5, 0.5, 0.5])

            with torch.no_grad():
                output = net(img_t, w=strength, adain=True)[0]

            output = output.squeeze(0).permute(1, 2, 0).cpu().numpy()
            output = ((output * 0.5 + 0.5) * 255).clip(0, 255).astype(np.uint8)
            logger.debug("CodeFormer restoration applied (w=%.2f)", strength)
            return output
        except Exception as e:
            logger.warning("CodeFormer restore failed: %s", e)
        return image

    def _restore_opencv(self, image: np.ndarray, strength: float) -> np.ndarray:
        """Simple sharpening as fallback restoration."""
        import cv2

        if strength < 0.1:
            return image

        # Unsharp mask
        blurred = cv2.GaussianBlur(image, (0, 0), 3)
        sharpened = cv2.addWeighted(image, 1.0 + strength, blurred, -strength, 0)
        sharpened = np.clip(sharpened, 0, 255).astype(np.uint8)

        # Slight denoising
        if strength > 0.5:
            sharpened = cv2.fastNlMeansDenoisingColored(sharpened, None, 3, 3, 7, 21)

        logger.debug("OpenCV sharpening applied (strength=%.2f)", strength)
        return sharpened

    def upscale(self, image: np.ndarray, scale: int = 2) -> np.ndarray:
        """Upscale image using Real-ESRGAN if available, else Lanczos resize."""
        import cv2

        try:
            from realesrgan import RealESRGANer
            from basicsr.archs.rrdbnet_arch import RRDBNet
            import torch

            model_path = WEIGHTS_DIR / "RealESRGAN_x4plus.pth"
            if model_path.exists():
                device = torch.device("cuda" if self.use_gpu and self._cuda_available() else "cpu")
                model = RRDBNet(num_in_ch=3, num_out_ch=3, num_feat=64,
                                num_block=23, num_grow_ch=32, scale=4)
                upsampler = RealESRGANer(
                    scale=4,
                    model_path=str(model_path),
                    model=model,
                    tile=512,
                    tile_pad=10,
                    pre_pad=0,
                    half=device.type == "cuda",
                    device=device,
                )
                # RealESRGAN expects BGR uint8
                output, _ = upsampler.enhance(image, outscale=scale)
                logger.info("RealESRGAN upscaling applied (scale=%d)", scale)
                return output
        except ImportError:
            pass
        except Exception as e:
            logger.warning("RealESRGAN upscale failed: %s — using Lanczos", e)

        h, w = image.shape[:2]
        return cv2.resize(image, (w * scale, h * scale), interpolation=cv2.INTER_LANCZOS4)

    def _cuda_available(self) -> bool:
        try:
            import torch
            return torch.cuda.is_available()
        except ImportError:
            return False

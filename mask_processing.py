"""
Mask refinement, morphological filtering, edge smoothing, and optional MediaPipe
person segmentation.

Transforms raw HSV threshold masks into clean, feathered alpha mattes while
optionally restricting detections to the human foreground region.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Optional, Tuple

import cv2
import numpy as np

from config import CloakConfig


@dataclass
class SegmentationStatus:
    """Availability metadata for optional MediaPipe person segmentation."""

    available: bool
    active: bool
    backend: str
    message: str


class PersonSegmenter:
    """
    Optional MediaPipe Selfie Segmentation wrapper.

    If MediaPipe is not installed or unavailable in the runtime environment,
    this class safely reports unavailable=True without disrupting OpenCV mode.
    """

    def __init__(self) -> None:
        self._segmenter = None
        self._available = False
        self._backend = "none"
        self._message = "MediaPipe not installed; using pure OpenCV mode."
        self._init_mediapipe()

    def _init_mediapipe(self) -> None:
        try:
            import mediapipe as mp  # type: ignore
        except ImportError:
            return

        solutions = getattr(mp, "solutions", None)
        if solutions is not None and hasattr(solutions, "selfie_segmentation"):
            try:
                self._segmenter = solutions.selfie_segmentation.SelfieSegmentation(
                    model_selection=1
                )
                self._available = True
                self._backend = "mediapipe.solutions.selfie_segmentation"
                self._message = "MediaPipe person segmentation ready."
                return
            except Exception as exc:
                self._message = f"MediaPipe initialization failed: {exc}"
                return

        self._message = (
            "Installed MediaPipe build lacks legacy selfie_segmentation; "
            "continuing in pure OpenCV mode."
        )

    @property
    def is_available(self) -> bool:
        return self._available

    def status(self, enabled: bool) -> SegmentationStatus:
        return SegmentationStatus(
            available=self._available,
            active=self._available and enabled,
            backend=self._backend,
            message=self._message,
        )

    def segment_person(
        self,
        frame_bgr: np.ndarray,
        confidence: float = 0.5,
        dilation_px: int = 25,
    ) -> Optional[np.ndarray]:
        """
        Return a binary uint8 mask (0 or 255) covering the person + nearby cloth,
        or None if MediaPipe is unavailable.
        """
        if not self._available or self._segmenter is None:
            return None

        h, w = frame_bgr.shape[:2]
        # Downscale for fast real-time inference while keeping spatial context
        infer_w = 320
        infer_h = max(180, int(h * (infer_w / max(w, 1))))
        small_bgr = cv2.resize(frame_bgr, (infer_w, infer_h), interpolation=cv2.INTER_AREA)
        small_rgb = cv2.cvtColor(small_bgr, cv2.COLOR_BGR2RGB)

        result = self._segmenter.process(small_rgb)
        seg_mask = getattr(result, "segmentation_mask", None)
        if seg_mask is None:
            return None

        person_small = (seg_mask >= float(np.clip(confidence, 0.1, 0.95))).astype(np.uint8) * 255
        if dilation_px > 0:
            scaled_dilate = max(3, int(dilation_px * (infer_w / max(w, 1))))
            if scaled_dilate % 2 == 0:
                scaled_dilate += 1
            kernel = cv2.getStructuringElement(
                cv2.MORPH_ELLIPSE, (scaled_dilate, scaled_dilate)
            )
            person_small = cv2.dilate(person_small, kernel, iterations=1)

        return cv2.resize(person_small, (w, h), interpolation=cv2.INTER_NEAREST)

    def close(self) -> None:
        if self._segmenter is not None:
            try:
                self._segmenter.close()
            except Exception:
                pass
            self._segmenter = None


class MaskProcessor:
    """Applies morphological noise removal, optional person gating, and edge feathering."""

    def __init__(self) -> None:
        self.person_segmenter = PersonSegmenter()
        self._kernel_cache: Dict[int, np.ndarray] = {}

    def _get_kernel(self, size: int) -> np.ndarray:
        k = max(3, int(size))
        if k % 2 == 0:
            k += 1
        if k not in self._kernel_cache:
            self._kernel_cache[k] = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k))
        return self._kernel_cache[k]

    def refine_mask(
        self,
        raw_mask: np.ndarray,
        frame_bgr: np.ndarray,
        config: CloakConfig,
    ) -> Tuple[np.ndarray, np.ndarray, Optional[np.ndarray]]:
        """
        Clean raw HSV mask and produce feathered compositing alpha matte.

        Returns:
            binary_mask: uint8 (H, W) with values 0 or 255.
            alpha_mask: float32 (H, W, 1) with values in [0.0, 1.0].
            person_mask: optional uint8 (H, W) from MediaPipe if active, else None.
        """
        kernel = self._get_kernel(config.morph_kernel_size)
        mask = raw_mask

        if config.open_iterations > 0:
            mask = cv2.morphologyEx(
                mask, cv2.MORPH_OPEN, kernel, iterations=int(config.open_iterations)
            )

        if config.close_iterations > 0:
            mask = cv2.morphologyEx(
                mask, cv2.MORPH_CLOSE, kernel, iterations=int(config.close_iterations)
            )

        person_mask: Optional[np.ndarray] = None
        if config.use_person_segmentation and self.person_segmenter.is_available:
            person_mask = self.person_segmenter.segment_person(
                frame_bgr,
                confidence=config.person_confidence,
                dilation_px=config.person_mask_dilation,
            )
            if person_mask is not None:
                mask = cv2.bitwise_and(mask, person_mask)

        if config.dilate_iterations > 0:
            mask = cv2.dilate(mask, kernel, iterations=int(config.dilate_iterations))

        alpha = mask.astype(np.float32) * (1.0 / 255.0)
        blur_k = max(1, int(config.blur_intensity))
        if blur_k % 2 == 0:
            blur_k += 1

        smoothing = float(np.clip(config.edge_smoothing, 0.0, 1.0))
        if blur_k > 1 and smoothing > 0.0:
            blurred = cv2.GaussianBlur(alpha, (blur_k, blur_k), 0)
            alpha = cv2.addWeighted(alpha, 1.0 - smoothing, blurred, smoothing, 0.0)

        alpha_3d = alpha[:, :, np.newaxis]
        return mask, alpha_3d, person_mask

    def segmentation_status(self, enabled: bool) -> Dict[str, object]:
        st = self.person_segmenter.status(enabled)
        return {
            "available": st.available,
            "active": st.active,
            "backend": st.backend,
            "message": st.message,
        }

    def close(self) -> None:
        self.person_segmenter.close()

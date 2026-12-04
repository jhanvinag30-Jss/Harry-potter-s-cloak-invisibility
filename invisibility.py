"""
Invisibility Effect Engine.

Combines live webcam frames with the calibrated reference background using
the refined, edge-feathered cloak mask to replace only the detected cloak region.
"""

from __future__ import annotations

import time
from collections import deque
from dataclasses import dataclass
from typing import Deque, Dict, Optional

import cv2
import numpy as np

from background import BackgroundModel
from cloak_detection import CloakDetector
from config import CloakConfig
from mask_processing import MaskProcessor


@dataclass
class FrameResult:
    """Output bundle from a single invisibility pipeline iteration."""

    original_frame: np.ndarray
    processed_frame: np.ndarray
    binary_mask: Optional[np.ndarray]
    calibrated: bool
    effect_active: bool
    cloak_coverage_pct: float
    processing_ms: float
    processing_fps: float
    person_seg_active: bool


class InvisibilityEngine:
    """Real-time background replacement and compositing pipeline."""

    def __init__(
        self,
        detector: Optional[CloakDetector] = None,
        mask_processor: Optional[MaskProcessor] = None,
    ) -> None:
        self.detector = detector or CloakDetector()
        self.mask_processor = mask_processor or MaskProcessor()
        self._proc_times: Deque[float] = deque(maxlen=30)
        self._last_latency_ms: float = 0.0
        self._last_coverage_pct: float = 0.0

    def process_frame(
        self,
        frame_bgr: np.ndarray,
        background_model: BackgroundModel,
        config: CloakConfig,
    ) -> FrameResult:
        """
        Execute one full CV cycle: HSV segmentation -> mask refinement -> compositing.
        """
        t_start = time.perf_counter()
        bg = background_model.get_background(frame_bgr.shape[:2])

        if bg is None or not config.invisibility_enabled:
            elapsed_ms = (time.perf_counter() - t_start) * 1000.0
            self._record_timing(elapsed_ms, 0.0)
            return FrameResult(
                original_frame=frame_bgr,
                processed_frame=frame_bgr.copy(),
                binary_mask=None,
                calibrated=bg is not None,
                effect_active=False,
                cloak_coverage_pct=0.0,
                processing_ms=round(elapsed_ms, 2),
                processing_fps=self.get_fps(),
                person_seg_active=False,
            )

        raw_mask, _ = self.detector.detect_mask(frame_bgr, config)
        binary_mask, alpha_3d, person_mask = self.mask_processor.refine_mask(
            raw_mask, frame_bgr, config
        )

        # Fast vectorized linear interpolation: live + alpha * (bg - live)
        live_f = frame_bgr.astype(np.float32)
        bg_f = bg.astype(np.float32)
        composited = live_f + alpha_3d * (bg_f - live_f)
        output = np.clip(composited, 0, 255).astype(np.uint8)

        if config.show_mask_overlay:
            output = self._apply_mask_overlay(output, binary_mask)

        total_pixels = float(binary_mask.shape[0] * binary_mask.shape[1])
        cloak_pixels = float(cv2.countNonZero(binary_mask))
        coverage_pct = round((cloak_pixels / max(total_pixels, 1.0)) * 100.0, 2)

        elapsed_ms = (time.perf_counter() - t_start) * 1000.0
        self._record_timing(elapsed_ms, coverage_pct)

        return FrameResult(
            original_frame=frame_bgr,
            processed_frame=output,
            binary_mask=binary_mask,
            calibrated=True,
            effect_active=True,
            cloak_coverage_pct=coverage_pct,
            processing_ms=round(elapsed_ms, 2),
            processing_fps=self.get_fps(),
            person_seg_active=person_mask is not None,
        )

    @staticmethod
    def _apply_mask_overlay(frame_bgr: np.ndarray, binary_mask: np.ndarray) -> np.ndarray:
        """Overlay a translucent electric-violet highlight onto detected cloak regions."""
        overlay = frame_bgr.copy()
        overlay[binary_mask > 0] = (235, 95, 165)  # BGR electric violet/purple
        return cv2.addWeighted(frame_bgr, 0.65, overlay, 0.35, 0.0)

    def _record_timing(self, elapsed_ms: float, coverage_pct: float) -> None:
        self._last_latency_ms = round(elapsed_ms, 2)
        self._last_coverage_pct = coverage_pct
        self._proc_times.append(time.perf_counter())

    def get_fps(self) -> float:
        if len(self._proc_times) < 2:
            return 0.0
        elapsed = self._proc_times[-1] - self._proc_times[0]
        if elapsed <= 0:
            return 0.0
        return round((len(self._proc_times) - 1) / elapsed, 1)

    def stats(self, config: CloakConfig) -> Dict[str, object]:
        return {
            "processing_fps": self.get_fps(),
            "latency_ms": self._last_latency_ms,
            "cloak_coverage_pct": self._last_coverage_pct,
            "segmentation": self.mask_processor.segmentation_status(
                config.use_person_segmentation
            ),
        }

    def close(self) -> None:
        self.mask_processor.close()

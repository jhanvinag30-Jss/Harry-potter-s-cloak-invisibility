"""
HSV color-space conversion and cloak segmentation mask generation.

Supports dual-range red hue wrap-around as well as blue, green, and custom
user-tuned HSV thresholds with sensitivity scaling.
"""

from __future__ import annotations

from typing import Tuple

import cv2
import numpy as np

from config import CloakConfig


class CloakDetector:
    """Segments cloak pixels from live BGR frames using HSV thresholding."""

    @staticmethod
    def to_hsv(frame_bgr: np.ndarray) -> np.ndarray:
        """Convert a BGR image to OpenCV HSV color space."""
        return cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2HSV)

    @staticmethod
    def _effective_sv_bounds(config: CloakConfig) -> Tuple[int, int, int, int]:
        """
        Compute effective Saturation and Value bounds modulated by mask_sensitivity.

        At sensitivity=0.5, returns exact slider bounds. Higher sensitivity lowers
        S/V minimums to catch shadowed or slightly desaturated cloth folds; lower
        sensitivity tightens minimums to reject dull background pixels.
        """
        offset = int((0.5 - float(config.mask_sensitivity)) * 60)
        s_min = int(np.clip(config.s_min + offset, 15, 250))
        v_min = int(np.clip(config.v_min + offset, 15, 250))
        s_max = int(np.clip(config.s_max, s_min, 255))
        v_max = int(np.clip(config.v_max, v_min, 255))
        return s_min, v_min, s_max, v_max

    def detect_mask(self, frame_bgr: np.ndarray, config: CloakConfig) -> Tuple[np.ndarray, np.ndarray]:
        """
        Generate a raw binary uint8 cloak mask (0 or 255) and return (mask, hsv_frame).
        """
        hsv = self.to_hsv(frame_bgr)
        s_min, v_min, s_max, v_max = self._effective_sv_bounds(config)

        h1_min = int(np.clip(config.h_min, 0, 179))
        h1_max = int(np.clip(config.h_max, h1_min, 179))
        lower1 = np.array([h1_min, s_min, v_min], dtype=np.uint8)
        upper1 = np.array([h1_max, s_max, v_max], dtype=np.uint8)
        mask = cv2.inRange(hsv, lower1, upper1)

        if config.use_dual_range:
            h2_min = int(np.clip(config.h2_min, 0, 179))
            h2_max = int(np.clip(config.h2_max, h2_min, 179))
            lower2 = np.array([h2_min, s_min, v_min], dtype=np.uint8)
            upper2 = np.array([h2_max, s_max, v_max], dtype=np.uint8)
            mask2 = cv2.inRange(hsv, lower2, upper2)
            mask = cv2.bitwise_or(mask, mask2)

        return mask, hsv

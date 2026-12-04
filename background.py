"""
Background calibration, multi-frame median stabilization, storage, and preview.

Captures an empty reference scene before the subject enters the frame and
provides fast, thread-safe access for the real-time invisibility compositor.
"""

from __future__ import annotations

import threading
import time
from typing import Dict, List, Optional, Tuple

import cv2
import numpy as np


class BackgroundModel:
    """Manages background calibration state, stabilization buffer, and preview."""

    def __init__(self, target_frames: int = 25) -> None:
        self.target_frames = max(5, min(target_frames, 60))
        self._lock = threading.RLock()
        self._background: Optional[np.ndarray] = None
        self._buffer: List[np.ndarray] = []
        self._is_capturing: bool = False
        self._captured_at: Optional[float] = None
        self._preview_jpeg: Optional[bytes] = None

    @property
    def is_calibrated(self) -> bool:
        with self._lock:
            return self._background is not None

    @property
    def is_capturing(self) -> bool:
        with self._lock:
            return self._is_capturing

    def begin_capture(self, num_frames: Optional[int] = None) -> None:
        """Start collecting frames for a clean median-stabilized background."""
        with self._lock:
            if num_frames is not None:
                self.target_frames = max(5, min(num_frames, 60))
            self._buffer.clear()
            self._is_capturing = True

    def cancel_capture(self) -> None:
        """Abort an in-progress calibration pass without discarding prior background."""
        with self._lock:
            self._buffer.clear()
            self._is_capturing = False

    def feed_frame(self, frame: np.ndarray) -> bool:
        """
        Accumulate a live frame during calibration.

        Returns True when the target number of frames has been collected and the
        background model has been finalized.
        """
        with self._lock:
            if not self._is_capturing:
                return False

            self._buffer.append(frame.copy())
            if len(self._buffer) < self.target_frames:
                return False

            stack = np.stack(self._buffer, axis=0)
            median_bg = np.median(stack, axis=0).astype(np.uint8)
            self._set_background_locked(median_bg)
            self._buffer.clear()
            self._is_capturing = False
            return True

    def set_background(self, frame: np.ndarray) -> None:
        """Directly store a single frame as the reference background."""
        with self._lock:
            self._set_background_locked(frame.copy())
            self._buffer.clear()
            self._is_capturing = False

    def _set_background_locked(self, bg: np.ndarray) -> None:
        self._background = bg
        self._captured_at = time.time()
        ok, encoded = cv2.imencode(".jpg", bg, [int(cv2.IMWRITE_JPEG_QUALITY), 88])
        self._preview_jpeg = encoded.tobytes() if ok else None

    def get_background(self, target_shape: Optional[Tuple[int, int]] = None) -> Optional[np.ndarray]:
        """
        Return the stored background frame, resizing if target_shape (H, W) differs.
        """
        with self._lock:
            if self._background is None:
                return None
            if target_shape is not None and self._background.shape[:2] != target_shape:
                h, w = target_shape
                return cv2.resize(self._background, (w, h), interpolation=cv2.INTER_LINEAR)
            return self._background

    def get_preview_jpeg(self) -> Optional[bytes]:
        """Return JPEG-encoded bytes of the stored background for UI preview."""
        with self._lock:
            return self._preview_jpeg

    def clear(self) -> None:
        """Clear the calibrated background and reset calibration state."""
        with self._lock:
            self._background = None
            self._buffer.clear()
            self._is_capturing = False
            self._captured_at = None
            self._preview_jpeg = None

    def status(self) -> Dict[str, object]:
        """Return calibration progress and metadata for the API/UI."""
        with self._lock:
            progress = 0.0
            if self._is_capturing and self.target_frames > 0:
                progress = round(len(self._buffer) / self.target_frames, 2)
            shape = None
            if self._background is not None:
                h, w = self._background.shape[:2]
                shape = f"{w}x{h}"
            return {
                "is_calibrated": self._background is not None,
                "is_capturing": self._is_capturing,
                "capture_progress": progress,
                "frames_collected": len(self._buffer),
                "target_frames": self.target_frames,
                "captured_at": self._captured_at,
                "resolution": shape,
            }

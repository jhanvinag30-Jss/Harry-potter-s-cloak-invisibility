"""
Webcam initialization, frame acquisition, device discovery, and configuration.

Designed for low-latency real-time capture on Windows (DirectShow with automatic
fallback to default OpenCV backend) with graceful error and disconnect handling.
"""

from __future__ import annotations

import platform
import threading
import time
from collections import deque
from dataclasses import dataclass
from typing import Deque, Dict, List, Optional, Tuple

import cv2
import numpy as np


@dataclass
class CameraInfo:
    """Metadata describing a detected camera device."""

    index: int
    name: str
    resolution: str
    available: bool = True


class CameraManager:
    """Thread-safe webcam controller supporting hot reconfiguration and FPS tracking."""

    def __init__(
        self,
        camera_index: int = 0,
        width: int = 1280,
        height: int = 720,
        target_fps: int = 30,
        mirror: bool = True,
    ) -> None:
        self.camera_index = camera_index
        self.width = width
        self.height = height
        self.target_fps = target_fps
        self.mirror = mirror

        self._cap: Optional[cv2.VideoCapture] = None
        self._lock = threading.RLock()
        self._frame_times: Deque[float] = deque(maxlen=30)
        self._consecutive_failures = 0
        self._max_consecutive_failures = 15

        self.is_running: bool = False
        self.last_error: Optional[str] = None
        self.actual_width: int = width
        self.actual_height: int = height

    @staticmethod
    def _preferred_backend() -> int:
        if platform.system() == "Windows":
            return cv2.CAP_DSHOW
        return cv2.CAP_ANY

    def _open_capture(self, index: int) -> Optional[cv2.VideoCapture]:
        """Attempt to open a VideoCapture handle using preferred then fallback backend."""
        backends = [self._preferred_backend()]
        if backends[0] != cv2.CAP_ANY:
            backends.append(cv2.CAP_ANY)

        for backend in backends:
            cap = cv2.VideoCapture(index, backend)
            if cap is not None and cap.isOpened():
                cap.set(cv2.CAP_PROP_FRAME_WIDTH, self.width)
                cap.set(cv2.CAP_PROP_FRAME_HEIGHT, self.height)
                cap.set(cv2.CAP_PROP_FPS, self.target_fps)
                cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
                ret, frame = cap.read()
                if ret and frame is not None and frame.size > 0:
                    return cap
            if cap is not None:
                cap.release()
        return None

    def start(self) -> Tuple[bool, Optional[str]]:
        """Open the configured webcam and verify initial frame delivery."""
        with self._lock:
            if self.is_running and self._cap is not None and self._cap.isOpened():
                return True, None

            self.stop()
            cap = self._open_capture(self.camera_index)
            if cap is None:
                self.is_running = False
                self.last_error = (
                    f"Unable to access camera #{self.camera_index}. "
                    "Verify the device is connected, not used by another app, and camera permissions are enabled."
                )
                return False, self.last_error

            self._cap = cap
            self.actual_width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or self.width)
            self.actual_height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or self.height)
            self._consecutive_failures = 0
            self._frame_times.clear()
            self.is_running = True
            self.last_error = None
            return True, None

    def stop(self) -> None:
        """Release the active webcam resource."""
        with self._lock:
            self.is_running = False
            if self._cap is not None:
                try:
                    self._cap.release()
                except Exception:
                    pass
                self._cap = None
            self._frame_times.clear()

    def configure(
        self,
        camera_index: Optional[int] = None,
        width: Optional[int] = None,
        height: Optional[int] = None,
        target_fps: Optional[int] = None,
        mirror: Optional[bool] = None,
    ) -> Tuple[bool, Optional[str]]:
        """Update camera parameters; reopens stream only when device or resolution changes."""
        with self._lock:
            reopen_needed = False
            if camera_index is not None and camera_index != self.camera_index:
                self.camera_index = camera_index
                reopen_needed = True
            if width is not None and width != self.width:
                self.width = width
                reopen_needed = True
            if height is not None and height != self.height:
                self.height = height
                reopen_needed = True
            if target_fps is not None:
                self.target_fps = target_fps
                if self._cap is not None and self._cap.isOpened():
                    self._cap.set(cv2.CAP_PROP_FPS, target_fps)
            if mirror is not None:
                self.mirror = mirror

            if reopen_needed and self.is_running:
                self.stop()
                return self.start()
            return True, None

    def read_frame(self) -> Optional[np.ndarray]:
        """Read the latest BGR frame from the webcam; handles transient errors and disconnects."""
        with self._lock:
            if not self.is_running or self._cap is None:
                return None

            ret, frame = self._cap.read()
            if not ret or frame is None or frame.size == 0:
                self._consecutive_failures += 1
                if self._consecutive_failures >= self._max_consecutive_failures:
                    self.last_error = (
                        f"Camera #{self.camera_index} disconnected or stopped delivering frames."
                    )
                    self.stop()
                return None

            self._consecutive_failures = 0
            self.last_error = None
            if self.mirror:
                frame = cv2.flip(frame, 1)

            self.actual_height, self.actual_width = frame.shape[:2]
            self._frame_times.append(time.perf_counter())
            return frame

    def get_fps(self) -> float:
        """Compute rolling capture FPS over recent frames."""
        with self._lock:
            if len(self._frame_times) < 2:
                return 0.0
            elapsed = self._frame_times[-1] - self._frame_times[0]
            if elapsed <= 0:
                return 0.0
            return round((len(self._frame_times) - 1) / elapsed, 1)

    def discover_cameras(self, max_devices: int = 5) -> List[Dict[str, object]]:
        """
        Probe camera indices 0..max_devices-1 without interrupting an active stream.

        On Windows, probing an already-open DirectShow index fails, so the active
        camera is reported directly while inactive indices are probed safely.
        """
        devices: List[Dict[str, object]] = []
        with self._lock:
            active_idx = self.camera_index if self.is_running else None
            active_res = f"{self.actual_width}x{self.actual_height}"

        for idx in range(max_devices):
            if active_idx is not None and idx == active_idx:
                devices.append(
                    {
                        "index": idx,
                        "name": f"Camera {idx} (Active)",
                        "resolution": active_res,
                        "available": True,
                    }
                )
                continue

            cap = cv2.VideoCapture(idx, self._preferred_backend())
            if cap is not None and cap.isOpened():
                ret, frame = cap.read()
                if ret and frame is not None and frame.size > 0:
                    h, w = frame.shape[:2]
                    devices.append(
                        {
                            "index": idx,
                            "name": f"Camera {idx}",
                            "resolution": f"{w}x{h}",
                            "available": True,
                        }
                    )
                cap.release()
            elif cap is not None:
                cap.release()

        if not devices:
            devices.append(
                {
                    "index": self.camera_index,
                    "name": f"Camera {self.camera_index} (Unavailable)",
                    "resolution": f"{self.width}x{self.height}",
                    "available": False,
                }
            )
        return devices

    def status(self) -> Dict[str, object]:
        """Return camera health and stream metadata."""
        return {
            "is_running": self.is_running,
            "camera_index": self.camera_index,
            "width": self.actual_width,
            "height": self.actual_height,
            "target_fps": self.target_fps,
            "capture_fps": self.get_fps(),
            "mirror": self.mirror,
            "last_error": self.last_error,
        }

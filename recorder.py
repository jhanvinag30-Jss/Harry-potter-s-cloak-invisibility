"""
Screenshot capture and processed video recording manager.

Handles local output directory validation, lossless PNG screenshot saving,
and MP4/AVI video recording with automatic fallback codecs on Windows.
"""

from __future__ import annotations

import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import cv2
import numpy as np


class MediaRecorder:
    """Thread-safe screenshot and video recorder for processed CLOAK frames."""

    def __init__(self, output_dir: str | Path) -> None:
        self._lock = threading.RLock()
        self._output_dir = Path(output_dir).expanduser().resolve()
        self._output_dir.mkdir(parents=True, exist_ok=True)

        self._writer: Optional[cv2.VideoWriter] = None
        self._recording_path: Optional[Path] = None
        self._recording_size: Optional[Tuple[int, int]] = None
        self._recording_started_at: Optional[float] = None
        self._frames_written: int = 0
        self._last_screenshot_path: Optional[Path] = None

    @property
    def output_dir(self) -> Path:
        with self._lock:
            return self._output_dir

    @property
    def is_recording(self) -> bool:
        with self._lock:
            return self._writer is not None and self._writer.isOpened()

    def set_output_dir(self, new_dir: str | Path) -> Tuple[bool, str]:
        """Update and create the local output directory."""
        with self._lock:
            try:
                resolved = Path(new_dir).expanduser().resolve()
                resolved.mkdir(parents=True, exist_ok=True)
                # Verify directory is writable
                probe = resolved / ".cloak_write_test"
                probe.write_text("ok", encoding="utf-8")
                probe.unlink(missing_ok=True)
                self._output_dir = resolved
                return True, str(resolved)
            except Exception as exc:
                return False, f"Invalid or unwritable output directory: {exc}"

    def save_screenshot(self, frame_bgr: np.ndarray) -> Tuple[bool, Dict[str, object]]:
        """Save a processed BGR frame as a timestamped PNG screenshot."""
        with self._lock:
            self._output_dir.mkdir(parents=True, exist_ok=True)
            stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")[:-3]
            file_path = self._output_dir / f"cloak_capture_{stamp}.png"
            ok = cv2.imwrite(str(file_path), frame_bgr)
            if not ok:
                return False, {"error": f"Failed to write screenshot to {file_path}"}
            self._last_screenshot_path = file_path
            return True, {
                "filename": file_path.name,
                "path": str(file_path),
                "size_bytes": file_path.stat().st_size,
            }

    def start_recording(
        self, frame_width: int, frame_height: int, fps: int = 24
    ) -> Tuple[bool, Dict[str, object]]:
        """Initialize an MP4 (or fallback AVI) VideoWriter for processed frames."""
        with self._lock:
            if self.is_recording:
                return True, self.status()

            self._output_dir.mkdir(parents=True, exist_ok=True)
            stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            candidates = [
                (self._output_dir / f"cloak_recording_{stamp}.mp4", "mp4v"),
                (self._output_dir / f"cloak_recording_{stamp}.avi", "XVID"),
            ]

            target_fps = max(10, min(int(fps), 60))
            size = (int(frame_width), int(frame_height))

            for path, fourcc_str in candidates:
                fourcc = cv2.VideoWriter_fourcc(*fourcc_str)
                writer = cv2.VideoWriter(str(path), fourcc, float(target_fps), size)
                if writer is not None and writer.isOpened():
                    self._writer = writer
                    self._recording_path = path
                    self._recording_size = size
                    self._recording_started_at = time.time()
                    self._frames_written = 0
                    return True, {
                        "filename": path.name,
                        "path": str(path),
                        "codec": fourcc_str,
                        "fps": target_fps,
                        "resolution": f"{size[0]}x{size[1]}",
                    }
                if writer is not None:
                    writer.release()

            return False, {"error": "Unable to initialize video encoder (mp4v/XVID)."}

    def write_frame(self, frame_bgr: np.ndarray) -> None:
        """Append a processed frame if recording is currently active."""
        with self._lock:
            if not self.is_recording or self._writer is None or self._recording_size is None:
                return
            w, h = self._recording_size
            if frame_bgr.shape[1] != w or frame_bgr.shape[0] != h:
                frame_bgr = cv2.resize(frame_bgr, (w, h), interpolation=cv2.INTER_LINEAR)
            self._writer.write(frame_bgr)
            self._frames_written += 1

    def stop_recording(self) -> Dict[str, object]:
        """Finalize and flush the active recording file."""
        with self._lock:
            if self._writer is None:
                return {"was_recording": False}

            try:
                self._writer.release()
            finally:
                self._writer = None

            saved_path = self._recording_path
            duration = (
                round(time.time() - self._recording_started_at, 2)
                if self._recording_started_at
                else 0.0
            )
            frames = self._frames_written
            self._recording_path = None
            self._recording_size = None
            self._recording_started_at = None
            self._frames_written = 0

            size_bytes = saved_path.stat().st_size if saved_path and saved_path.exists() else 0
            return {
                "was_recording": True,
                "filename": saved_path.name if saved_path else None,
                "path": str(saved_path) if saved_path else None,
                "duration_sec": duration,
                "frames": frames,
                "size_bytes": size_bytes,
            }

    def list_recent_files(self, limit: int = 8) -> List[Dict[str, object]]:
        """List recent screenshots and recordings stored in output_dir."""
        with self._lock:
            if not self._output_dir.exists():
                return []
            files = [
                p
                for p in self._output_dir.iterdir()
                if p.is_file() and p.suffix.lower() in {".png", ".jpg", ".mp4", ".avi"}
            ]
            files.sort(key=lambda p: p.stat().st_mtime, reverse=True)
            result: List[Dict[str, object]] = []
            for p in files[:limit]:
                stat = p.stat()
                result.append(
                    {
                        "filename": p.name,
                        "path": str(p),
                        "kind": "video" if p.suffix.lower() in {".mp4", ".avi"} else "image",
                        "size_bytes": stat.st_size,
                        "modified_at": stat.st_mtime,
                    }
                )
            return result

    def status(self) -> Dict[str, object]:
        """Return recorder state, active output directory, and recent captures."""
        with self._lock:
            duration = 0.0
            if self.is_recording and self._recording_started_at is not None:
                duration = round(time.time() - self._recording_started_at, 1)
            return {
                "is_recording": self.is_recording,
                "recording_file": self._recording_path.name if self._recording_path else None,
                "recording_duration_sec": duration,
                "frames_written": self._frames_written,
                "output_dir": str(self._output_dir),
                "last_screenshot": (
                    str(self._last_screenshot_path) if self._last_screenshot_path else None
                ),
            }

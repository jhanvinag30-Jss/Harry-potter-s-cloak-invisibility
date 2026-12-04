"""
CLOAK – Real-Time Computer Vision Invisibility System.

Main FastAPI application integrating webcam capture, background calibration,
HSV cloak segmentation, mask refinement, real-time invisibility compositing,
screenshot/video recording, and the futuristic glassmorphic web studio.
"""

from __future__ import annotations

import asyncio
import subprocess
import sys
import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Dict, Generator, Optional

import cv2
import numpy as np
import uvicorn
from fastapi import FastAPI, HTTPException, Response
from fastapi.responses import FileResponse, HTMLResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from background import BackgroundModel
from camera import CameraManager
from cloak_detection import CloakDetector
from config import BASE_DIR, COLOR_PRESETS, RESOLUTION_PRESETS, CloakConfig
from invisibility import FrameResult, InvisibilityEngine
from mask_processing import MaskProcessor
from recorder import MediaRecorder


STATIC_DIR = BASE_DIR / "static"


class ConfigUpdateRequest(BaseModel):
    """Partial configuration update payload from the Web UI."""

    camera_index: Optional[int] = Field(default=None, ge=0, le=16)
    resolution_label: Optional[str] = None
    target_fps: Optional[int] = Field(default=None, ge=5, le=60)
    mirror_frame: Optional[bool] = None

    cloak_color: Optional[str] = None
    h_min: Optional[int] = Field(default=None, ge=0, le=179)
    h_max: Optional[int] = Field(default=None, ge=0, le=179)
    s_min: Optional[int] = Field(default=None, ge=0, le=255)
    s_max: Optional[int] = Field(default=None, ge=0, le=255)
    v_min: Optional[int] = Field(default=None, ge=0, le=255)
    v_max: Optional[int] = Field(default=None, ge=0, le=255)
    use_dual_range: Optional[bool] = None
    h2_min: Optional[int] = Field(default=None, ge=0, le=179)
    h2_max: Optional[int] = Field(default=None, ge=0, le=179)

    mask_sensitivity: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    morph_kernel_size: Optional[int] = Field(default=None, ge=3, le=15)
    open_iterations: Optional[int] = Field(default=None, ge=0, le=6)
    close_iterations: Optional[int] = Field(default=None, ge=0, le=6)
    dilate_iterations: Optional[int] = Field(default=None, ge=0, le=6)
    blur_intensity: Optional[int] = Field(default=None, ge=1, le=31)
    edge_smoothing: Optional[float] = Field(default=None, ge=0.0, le=1.0)

    use_person_segmentation: Optional[bool] = None
    person_confidence: Optional[float] = Field(default=None, ge=0.1, le=0.95)
    person_mask_dilation: Optional[int] = Field(default=None, ge=0, le=80)

    invisibility_enabled: Optional[bool] = None
    show_comparison: Optional[bool] = None
    show_mask_overlay: Optional[bool] = None
    recording_fps: Optional[int] = Field(default=None, ge=10, le=60)


class CameraStartRequest(BaseModel):
    camera_index: Optional[int] = Field(default=None, ge=0, le=16)


class OutputDirRequest(BaseModel):
    output_dir: str = Field(min_length=1)


class BackgroundCaptureRequest(BaseModel):
    num_frames: Optional[int] = Field(default=None, ge=5, le=60)


class CloakStudioController:
    """Coordinates the CV pipeline thread, camera, calibration, and recording."""

    def __init__(self) -> None:
        self.config = CloakConfig()
        self.camera = CameraManager(
            camera_index=self.config.camera_index,
            width=self.config.frame_width,
            height=self.config.frame_height,
            target_fps=self.config.target_fps,
            mirror=self.config.mirror_frame,
        )
        self.background = BackgroundModel(target_frames=self.config.calibration_frames)
        self.engine = InvisibilityEngine(
            detector=CloakDetector(),
            mask_processor=MaskProcessor(),
        )
        self.recorder = MediaRecorder(output_dir=self.config.output_dir)

        self._state_lock = threading.RLock()
        self._frame_cond = threading.Condition()
        self._stop_event = threading.Event()
        self._worker: Optional[threading.Thread] = None

        self._frame_seq: int = 0
        self._latest_original: Optional[np.ndarray] = None
        self._latest_processed: Optional[np.ndarray] = None
        self._latest_result: Optional[FrameResult] = None
        self._cached_original_jpeg: Optional[bytes] = None
        self._cached_original_seq: int = -1
        self._cached_processed_jpeg: Optional[bytes] = None
        self._cached_processed_seq: int = -1
        self._last_error: Optional[str] = None

    def start_camera(self, camera_index: Optional[int] = None) -> Dict[str, object]:
        with self._state_lock:
            if camera_index is not None and camera_index != self.config.camera_index:
                self.config.camera_index = camera_index
                self.camera.configure(camera_index=camera_index)

            ok, err = self.camera.start()
            if not ok:
                self._last_error = err
                return {"ok": False, "error": err}

            self._last_error = None
            if self._worker is None or not self._worker.is_alive():
                self._stop_event.clear()
                self._worker = threading.Thread(
                    target=self._processing_loop,
                    name="cloak-cv-worker",
                    daemon=True,
                )
                self._worker.start()

            return {"ok": True, "camera": self.camera.status()}

    def stop_camera(self) -> Dict[str, object]:
        with self._state_lock:
            if self.recorder.is_recording:
                self.recorder.stop_recording()
            self._stop_event.set()
            worker = self._worker
            self._worker = None
            self.camera.stop()

        if worker is not None and worker.is_alive():
            worker.join(timeout=1.5)

        with self._frame_cond:
            self._latest_original = None
            self._latest_processed = None
            self._latest_result = None
            self._frame_cond.notify_all()

        return {"ok": True}

    def _processing_loop(self) -> None:
        """Continuous real-time frame capture, CV processing, and recording loop."""
        while not self._stop_event.is_set() and self.camera.is_running:
            frame = self.camera.read_frame()
            if frame is None:
                if not self.camera.is_running:
                    self._last_error = self.camera.last_error
                    break
                time.sleep(0.01)
                continue

            with self._state_lock:
                cfg = self.config
                if self.background.is_capturing:
                    self.background.feed_frame(frame)
                result = self.engine.process_frame(frame, self.background, cfg)
                if self.recorder.is_recording:
                    self.recorder.write_frame(result.processed_frame)

            with self._frame_cond:
                self._frame_seq += 1
                self._latest_original = result.original_frame
                self._latest_processed = result.processed_frame
                self._latest_result = result
                self._frame_cond.notify_all()

            # Yield slightly to prevent busy spinning if camera delivers faster than target FPS
            min_interval = 1.0 / max(cfg.target_fps, 1)
            elapsed_s = result.processing_ms / 1000.0
            if elapsed_s < min_interval * 0.5:
                time.sleep(0.002)

        with self._frame_cond:
            self._frame_cond.notify_all()

    def get_jpeg_frame(self, kind: str, last_seq: int) -> tuple[int, Optional[bytes]]:
        """Wait for the next frame sequence and lazily JPEG-encode the requested feed."""
        with self._frame_cond:
            if self._frame_seq == last_seq and self.camera.is_running:
                self._frame_cond.wait(timeout=0.5)

            if not self.camera.is_running:
                return last_seq, None

            seq = self._frame_seq
            if seq == last_seq:
                return last_seq, None

            if kind == "original":
                if self._cached_original_seq == seq and self._cached_original_jpeg is not None:
                    return seq, self._cached_original_jpeg
                frame = self._latest_original
                if frame is None:
                    return seq, None
                ok, encoded = cv2.imencode(
                    ".jpg", frame, [int(cv2.IMWRITE_JPEG_QUALITY), self.config.jpeg_quality]
                )
                if not ok:
                    return seq, None
                self._cached_original_jpeg = encoded.tobytes()
                self._cached_original_seq = seq
                return seq, self._cached_original_jpeg

            if self._cached_processed_seq == seq and self._cached_processed_jpeg is not None:
                return seq, self._cached_processed_jpeg
            frame = self._latest_processed
            if frame is None:
                return seq, None
            ok, encoded = cv2.imencode(
                ".jpg", frame, [int(cv2.IMWRITE_JPEG_QUALITY), self.config.jpeg_quality]
            )
            if not ok:
                return seq, None
            self._cached_processed_jpeg = encoded.tobytes()
            self._cached_processed_seq = seq
            return seq, self._cached_processed_jpeg

    def update_config(self, patch: ConfigUpdateRequest) -> Dict[str, object]:
        with self._state_lock:
            data = patch.model_dump(exclude_none=True)

            if "cloak_color" in data:
                color = str(data.pop("cloak_color")).lower()
                if color in COLOR_PRESETS:
                    self.config.apply_color_preset(color)
                elif color == "custom":
                    self.config.cloak_color = "custom"
                else:
                    raise HTTPException(status_code=400, detail=f"Unknown cloak color: {color}")

            if "resolution_label" in data:
                res_label = str(data.pop("resolution_label"))
                if res_label not in RESOLUTION_PRESETS:
                    raise HTTPException(
                        status_code=400, detail=f"Unsupported resolution: {res_label}"
                    )
                self.config.apply_resolution(res_label)

            for key, value in data.items():
                if key == "blur_intensity":
                    value = int(value)
                    if value % 2 == 0:
                        value += 1
                elif key == "morph_kernel_size":
                    value = int(value)
                    if value % 2 == 0:
                        value += 1
                setattr(self.config, key, value)

            ok, err = self.camera.configure(
                camera_index=self.config.camera_index,
                width=self.config.frame_width,
                height=self.config.frame_height,
                target_fps=self.config.target_fps,
                mirror=self.config.mirror_frame,
            )
            if not ok:
                self._last_error = err

            return {
                "ok": ok,
                "error": err,
                "config": self.config.to_dict(),
            }

    def begin_background_capture(self, num_frames: Optional[int] = None) -> Dict[str, object]:
        if not self.camera.is_running:
            raise HTTPException(
                status_code=400,
                detail="Start the webcam before calibrating the background.",
            )
        self.background.begin_capture(num_frames or self.config.calibration_frames)
        return {"ok": True, "background": self.background.status()}

    def capture_screenshot(self) -> Dict[str, object]:
        with self._frame_cond:
            frame = (
                self._latest_processed.copy()
                if self._latest_processed is not None
                else None
            )
        if frame is None:
            raise HTTPException(
                status_code=400,
                detail="No active video frame available to capture.",
            )
        ok, info = self.recorder.save_screenshot(frame)
        if not ok:
            raise HTTPException(status_code=500, detail=str(info.get("error", "Capture failed")))
        return {"ok": True, "file": info, "recent_files": self.recorder.list_recent_files()}

    def start_recording(self) -> Dict[str, object]:
        if not self.camera.is_running:
            raise HTTPException(
                status_code=400,
                detail="Start the webcam before recording.",
            )
        with self._frame_cond:
            frame = self._latest_processed
            h, w = (
                frame.shape[:2]
                if frame is not None
                else (self.camera.actual_height, self.camera.actual_width)
            )
        ok, info = self.recorder.start_recording(w, h, fps=self.config.recording_fps)
        if not ok:
            raise HTTPException(status_code=500, detail=str(info.get("error", "Recording failed")))
        return {"ok": True, "recording": info, "recorder": self.recorder.status()}

    def stop_recording(self) -> Dict[str, object]:
        result = self.recorder.stop_recording()
        return {
            "ok": True,
            "result": result,
            "recorder": self.recorder.status(),
            "recent_files": self.recorder.list_recent_files(),
        }

    def status(self) -> Dict[str, object]:
        with self._state_lock:
            result = self._latest_result
            return {
                "camera": self.camera.status(),
                "background": self.background.status(),
                "engine": {
                    **self.engine.stats(self.config),
                    "effect_active": result.effect_active if result else False,
                    "calibrated": result.calibrated if result else self.background.is_calibrated,
                    "cloak_coverage_pct": result.cloak_coverage_pct if result else 0.0,
                    "person_seg_active": result.person_seg_active if result else False,
                },
                "recorder": self.recorder.status(),
                "recent_files": self.recorder.list_recent_files(),
                "config": self.config.to_dict(),
                "error": self._last_error or self.camera.last_error,
            }

    def shutdown(self) -> None:
        self.stop_camera()
        self.engine.close()


controller = CloakStudioController()


@asynccontextmanager
async def lifespan(_: FastAPI):
    yield
    controller.shutdown()


app = FastAPI(
    title="CLOAK – Real-Time Computer Vision Invisibility System",
    version="1.0.0",
    lifespan=lifespan,
)

if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


def _mjpeg_generator(kind: str) -> Generator[bytes, None, None]:
    last_seq = -1
    while controller.camera.is_running:
        seq, jpeg = controller.get_jpeg_frame(kind, last_seq)
        if jpeg is None:
            if not controller.camera.is_running:
                break
            continue
        last_seq = seq
        yield (
            b"--frame\r\n"
            b"Content-Type: image/jpeg\r\n"
            b"Cache-Control: no-cache\r\n\r\n" + jpeg + b"\r\n"
        )


@app.get("/", response_class=HTMLResponse)
async def index() -> HTMLResponse:
    index_path = STATIC_DIR / "index.html"
    if not index_path.exists():
        return HTMLResponse("<h1>CLOAK UI assets missing</h1>", status_code=500)
    return HTMLResponse(index_path.read_text(encoding="utf-8"))


@app.get("/api/status")
async def get_status() -> Dict[str, object]:
    return controller.status()


@app.get("/api/cameras")
async def list_cameras() -> Dict[str, object]:
    devices = await asyncio.to_thread(controller.camera.discover_cameras)
    return {"cameras": devices}


@app.post("/api/camera/start")
async def start_camera(req: Optional[CameraStartRequest] = None) -> Dict[str, object]:
    idx = req.camera_index if req else None
    result = await asyncio.to_thread(controller.start_camera, idx)
    if not result.get("ok"):
        raise HTTPException(status_code=503, detail=str(result.get("error", "Camera error")))
    return result


@app.post("/api/camera/stop")
async def stop_camera() -> Dict[str, object]:
    return await asyncio.to_thread(controller.stop_camera)


@app.post("/api/background/capture")
async def capture_background(req: Optional[BackgroundCaptureRequest] = None) -> Dict[str, object]:
    num_frames = req.num_frames if req else None
    return controller.begin_background_capture(num_frames)


@app.post("/api/background/clear")
async def clear_background() -> Dict[str, object]:
    controller.background.clear()
    return {"ok": True, "background": controller.background.status()}


@app.get("/api/background/preview")
async def preview_background() -> Response:
    jpeg = controller.background.get_preview_jpeg()
    if jpeg is None:
        raise HTTPException(status_code=404, detail="Background not calibrated yet.")
    return Response(
        content=jpeg,
        media_type="image/jpeg",
        headers={"Cache-Control": "no-store"},
    )


@app.post("/api/config")
async def update_config(patch: ConfigUpdateRequest) -> Dict[str, object]:
    return await asyncio.to_thread(controller.update_config, patch)


@app.post("/api/screenshot")
async def take_screenshot() -> Dict[str, object]:
    return controller.capture_screenshot()


@app.post("/api/recording/start")
async def start_recording() -> Dict[str, object]:
    return controller.start_recording()


@app.post("/api/recording/stop")
async def stop_recording() -> Dict[str, object]:
    return controller.stop_recording()


@app.post("/api/output-dir")
async def set_output_dir(req: OutputDirRequest) -> Dict[str, object]:
    ok, msg = controller.recorder.set_output_dir(req.output_dir)
    if not ok:
        raise HTTPException(status_code=400, detail=msg)
    controller.config.output_dir = msg
    return {
        "ok": True,
        "output_dir": msg,
        "recent_files": controller.recorder.list_recent_files(),
    }


@app.post("/api/output-dir/browse")
async def browse_output_dir() -> Dict[str, object]:
    """Open native OS folder selection dialog in a child process without blocking ASGI."""
    script = (
        "import tkinter as tk; from tkinter import filedialog; "
        "root = tk.Tk(); root.withdraw(); root.attributes('-topmost', True); "
        "path = filedialog.askdirectory(title='Select CLOAK Output Directory'); "
        "print(path or '')"
    )

    def _run_picker() -> Optional[str]:
        try:
            proc = subprocess.run(
                [sys.executable, "-c", script],
                capture_output=True,
                text=True,
                timeout=120,
            )
            chosen = proc.stdout.strip()
            return chosen or None
        except Exception:
            return None

    selected = await asyncio.to_thread(_run_picker)
    if not selected:
        return {"ok": False, "cancelled": True, "output_dir": str(controller.recorder.output_dir)}

    ok, msg = controller.recorder.set_output_dir(selected)
    if not ok:
        raise HTTPException(status_code=400, detail=msg)
    controller.config.output_dir = msg
    return {
        "ok": True,
        "cancelled": False,
        "output_dir": msg,
        "recent_files": controller.recorder.list_recent_files(),
    }


@app.get("/api/outputs/{filename}")
async def get_output_file(filename: str) -> FileResponse:
    safe_name = Path(filename).name
    target = (controller.recorder.output_dir / safe_name).resolve()
    if target.parent != controller.recorder.output_dir or not target.is_file():
        raise HTTPException(status_code=404, detail="Output file not found.")
    return FileResponse(path=str(target), filename=safe_name)


@app.get("/stream/original")
async def stream_original() -> StreamingResponse:
    if not controller.camera.is_running:
        raise HTTPException(status_code=503, detail="Camera is not running.")
    return StreamingResponse(
        _mjpeg_generator("original"),
        media_type="multipart/x-mixed-replace; boundary=frame",
    )


@app.get("/stream/processed")
async def stream_processed() -> StreamingResponse:
    if not controller.camera.is_running:
        raise HTTPException(status_code=503, detail="Camera is not running.")
    return StreamingResponse(
        _mjpeg_generator("processed"),
        media_type="multipart/x-mixed-replace; boundary=frame",
    )


def main() -> None:
    cfg = controller.config
    print(f"\n  CLOAK Studio starting at http://{cfg.host}:{cfg.port}\n")
    uvicorn.run(app, host=cfg.host, port=cfg.port, log_level="info")


if __name__ == "__main__":
    main()

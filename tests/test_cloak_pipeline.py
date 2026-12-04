"""
Automated unit and pipeline verification tests for CLOAK.

Uses synthetic BGR frames so the computer vision pipeline, background model,
HSV detector, mask refiner, invisibility compositor, and recorder can be
verified deterministically without requiring a physical webcam.
"""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np

from background import BackgroundModel
from cloak_detection import CloakDetector
from config import CloakConfig
from invisibility import InvisibilityEngine
from mask_processing import MaskProcessor
from recorder import MediaRecorder


def _make_background(h: int = 240, w: int = 320) -> np.ndarray:
    """Create a synthetic textured gray-teal background frame (no red/blue/green cloth)."""
    bg = np.zeros((h, w, 3), dtype=np.uint8)
    bg[:, :] = (90, 80, 75)  # Neutral dark slate BGR
    cv2.rectangle(bg, (20, 20), (110, 110), (120, 115, 110), -1)
    cv2.circle(bg, (240, 150), 35, (105, 100, 95), -1)
    return bg


def test_config_presets() -> None:
    cfg = CloakConfig()
    assert cfg.cloak_color == "red"
    assert cfg.use_dual_range is True

    cfg.apply_color_preset("blue")
    assert cfg.cloak_color == "blue"
    assert cfg.use_dual_range is False
    assert cfg.h_min == 95 and cfg.h_max == 130

    cfg.apply_color_preset("green")
    assert cfg.cloak_color == "green"
    assert cfg.use_dual_range is False

    cfg.apply_resolution("1080p")
    assert (cfg.frame_width, cfg.frame_height) == (1920, 1080)


def test_background_median_calibration() -> None:
    bg_model = BackgroundModel(target_frames=5)
    base = _make_background()
    bg_model.begin_capture(5)
    assert bg_model.is_capturing is True

    for i in range(5):
        noisy = base.copy()
        if i == 2:
            # Single-frame outlier impulse noise should be rejected by median
            noisy[50:60, 50:60] = (255, 255, 255)
        done = bg_model.feed_frame(noisy)
        assert done == (i == 4)

    assert bg_model.is_calibrated is True
    assert bg_model.is_capturing is False
    stored = bg_model.get_background()
    assert stored is not None
    assert np.array_equal(stored[50:60, 50:60], base[50:60, 50:60])
    assert bg_model.get_preview_jpeg() is not None


def test_red_blue_green_detection_and_noise_removal() -> None:
    detector = CloakDetector()
    processor = MaskProcessor()
    cfg = CloakConfig()
    cfg.use_person_segmentation = False

    frame = _make_background()
    # Add a solid pure-red cloak patch (BGR: 0, 0, 230)
    cv2.rectangle(frame, (120, 60), (220, 180), (0, 0, 230), -1)
    # Add isolated 1px red noise speckle that MORPH_OPEN must remove
    frame[10, 10] = (0, 0, 255)

    raw_mask, _ = detector.detect_mask(frame, cfg)
    assert raw_mask[100, 160] == 255
    assert raw_mask[10, 10] == 255

    binary_mask, alpha_3d, _ = processor.refine_mask(raw_mask, frame, cfg)
    assert binary_mask[100, 160] == 255
    assert binary_mask[10, 10] == 0
    assert alpha_3d.shape == (240, 320, 1)
    assert 0.0 <= float(alpha_3d.min()) and float(alpha_3d.max()) <= 1.0

    # Test blue preset
    cfg.apply_color_preset("blue")
    blue_frame = _make_background()
    cv2.rectangle(blue_frame, (100, 50), (200, 170), (235, 40, 10), -1)
    blue_mask, _ = detector.detect_mask(blue_frame, cfg)
    assert blue_mask[100, 150] == 255


def test_invisibility_engine_replaces_only_cloak() -> None:
    bg_model = BackgroundModel(target_frames=5)
    bg = _make_background()
    bg_model.set_background(bg)

    engine = InvisibilityEngine()
    cfg = CloakConfig()
    cfg.use_person_segmentation = False
    cfg.blur_intensity = 1
    cfg.edge_smoothing = 0.0

    # Uncalibrated check
    uncal_model = BackgroundModel()
    live = bg.copy()
    cv2.rectangle(live, (120, 60), (200, 160), (0, 0, 230), -1)  # Red cloak
    cv2.rectangle(live, (10, 180), (60, 220), (190, 170, 150), -1)  # Non-cloak subject

    res_uncal = engine.process_frame(live, uncal_model, cfg)
    assert res_uncal.calibrated is False
    assert res_uncal.effect_active is False
    assert np.array_equal(res_uncal.processed_frame, live)

    # Calibrated invisibility check
    res = engine.process_frame(live, bg_model, cfg)
    assert res.calibrated is True
    assert res.effect_active is True
    assert res.cloak_coverage_pct > 5.0

    # Inside cloak center should match background
    assert np.allclose(res.processed_frame[110, 160], bg[110, 160], atol=2)
    # Non-cloak subject region should remain live frame pixels
    assert np.allclose(res.processed_frame[200, 35], live[200, 35], atol=2)
    engine.close()


def test_recorder_screenshot_and_video(tmp_path: Path) -> None:
    recorder = MediaRecorder(tmp_path)
    frame = _make_background()

    ok, info = recorder.save_screenshot(frame)
    assert ok is True
    shot_path = Path(str(info["path"]))
    assert shot_path.exists()
    assert shot_path.suffix == ".png"

    ok_rec, _ = recorder.start_recording(frame.shape[1], frame.shape[0], fps=24)
    assert ok_rec is True
    for _ in range(6):
        recorder.write_frame(frame)
    rec_res = recorder.stop_recording()
    assert rec_res["was_recording"] is True
    assert rec_res["frames"] == 6
    assert Path(str(rec_res["path"])).exists()

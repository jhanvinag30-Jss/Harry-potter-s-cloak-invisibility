"""
Configuration defaults and runtime state models for CLOAK.

Defines HSV color presets, camera resolution profiles, mask processing
parameters, and application server settings.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Dict, List, Tuple


BASE_DIR = Path(__file__).resolve().parent
DEFAULT_OUTPUT_DIR = BASE_DIR / "outputs"


@dataclass
class HSVRange:
    """Single HSV lower/upper threshold bound in OpenCV scale (H:0-179, S:0-255, V:0-255)."""

    h_min: int
    s_min: int
    v_min: int
    h_max: int
    s_max: int
    v_max: int

    def lower(self) -> Tuple[int, int, int]:
        return (self.h_min, self.s_min, self.v_min)

    def upper(self) -> Tuple[int, int, int]:
        return (self.h_max, self.s_max, self.v_max)


@dataclass
class ColorPreset:
    """Cloak color profile supporting primary and optional secondary HSV range (for red wrap-around)."""

    name: str
    label: str
    accent_hex: str
    primary: HSVRange
    secondary: HSVRange | None = None


COLOR_PRESETS: Dict[str, ColorPreset] = {
    "red": ColorPreset(
        name="red",
        label="Crimson Red",
        accent_hex="#ef4444",
        primary=HSVRange(h_min=0, s_min=115, v_min=70, h_max=10, s_max=255, v_max=255),
        secondary=HSVRange(h_min=170, s_min=115, v_min=70, h_max=179, s_max=255, v_max=255),
    ),
    "blue": ColorPreset(
        name="blue",
        label="Astral Blue",
        accent_hex="#3b82f6",
        primary=HSVRange(h_min=95, s_min=100, v_min=60, h_max=130, s_max=255, v_max=255),
        secondary=None,
    ),
    "green": ColorPreset(
        name="green",
        label="Emerald Green",
        accent_hex="#10b981",
        primary=HSVRange(h_min=38, s_min=85, v_min=55, h_max=85, s_max=255, v_max=255),
        secondary=None,
    ),
}


RESOLUTION_PRESETS: Dict[str, Tuple[int, int]] = {
    "480p": (640, 480),
    "720p": (1280, 720),
    "1080p": (1920, 1080),
}


@dataclass
class CloakConfig:
    """Mutable runtime configuration shared across CLOAK modules."""

    # Camera settings
    camera_index: int = 0
    resolution_label: str = "720p"
    frame_width: int = 1280
    frame_height: int = 720
    target_fps: int = 30
    mirror_frame: bool = True

    # Background calibration
    calibration_frames: int = 25

    # Cloak color & HSV thresholds
    cloak_color: str = "red"
    h_min: int = 0
    h_max: int = 10
    s_min: int = 115
    s_max: int = 255
    v_min: int = 70
    v_max: int = 255
    use_dual_range: bool = True
    h2_min: int = 170
    h2_max: int = 179

    # Mask processing & refinement
    mask_sensitivity: float = 0.5  # 0.0 (strict) -> 1.0 (inclusive)
    morph_kernel_size: int = 5
    open_iterations: int = 2
    close_iterations: int = 2
    dilate_iterations: int = 2
    blur_intensity: int = 7  # Gaussian kernel size (odd >= 1)
    edge_smoothing: float = 0.65  # 0.0 (hard) -> 1.0 (soft feather)

    # Optional MediaPipe person segmentation
    use_person_segmentation: bool = False
    person_confidence: float = 0.5
    person_mask_dilation: int = 25

    # Visual & recording preferences
    invisibility_enabled: bool = True
    show_comparison: bool = True
    show_mask_overlay: bool = False
    output_dir: str = str(DEFAULT_OUTPUT_DIR)
    recording_fps: int = 24
    jpeg_quality: int = 85

    # Server settings
    host: str = "127.0.0.1"
    port: int = 8000

    def apply_color_preset(self, color_name: str) -> None:
        """Apply one of the built-in color presets to active HSV fields."""
        key = color_name.lower().strip()
        if key not in COLOR_PRESETS:
            raise ValueError(f"Unsupported cloak color preset: {color_name}")
        preset = COLOR_PRESETS[key]
        self.cloak_color = preset.name
        self.h_min = preset.primary.h_min
        self.h_max = preset.primary.h_max
        self.s_min = preset.primary.s_min
        self.s_max = preset.primary.s_max
        self.v_min = preset.primary.v_min
        self.v_max = preset.primary.v_max
        if preset.secondary is not None:
            self.use_dual_range = True
            self.h2_min = preset.secondary.h_min
            self.h2_max = preset.secondary.h_max
        else:
            self.use_dual_range = False

    def apply_resolution(self, label: str) -> None:
        """Apply a named resolution preset such as 480p, 720p, or 1080p."""
        if label not in RESOLUTION_PRESETS:
            raise ValueError(f"Unsupported resolution preset: {label}")
        width, height = RESOLUTION_PRESETS[label]
        self.resolution_label = label
        self.frame_width = width
        self.frame_height = height

    def to_dict(self) -> Dict[str, object]:
        """Serialize configuration for JSON API responses."""
        data = asdict(self)
        data["available_colors"] = [
            {"name": p.name, "label": p.label, "accent_hex": p.accent_hex}
            for p in COLOR_PRESETS.values()
        ]
        data["available_resolutions"] = list(RESOLUTION_PRESETS.keys())
        return data

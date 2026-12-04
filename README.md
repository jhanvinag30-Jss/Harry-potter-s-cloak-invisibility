# CLOAK — Real-Time Computer Vision Invisibility System

A real-time computer vision invisibility cloak studio built with **Python 3.11+**, **OpenCV**, **NumPy**, **FastAPI**, and an optional **MediaPipe** person-segmentation enhancer. Inspired by optical illusion craft, CLOAK captures your static background, segments a colored cloth in HSV color space on every live webcam frame, refines the mask with morphological operations and edge feathering, and replaces only the cloak region with the calibrated background at 20–30+ FPS.

---

## 1. Project Folder Structure

```text
cloak-invisibility/
├── app.py                  # FastAPI backend, MJPEG streaming & CV worker loop
├── config.py               # HSV presets, camera settings & runtime configuration
├── camera.py               # Webcam discovery, DirectShow acquisition & FPS tracking
├── background.py           # 25-frame median background calibration & preview
├── cloak_detection.py      # BGR -> HSV conversion & dual-range color segmentation
├── mask_processing.py      # Morphology, edge feathering & optional MediaPipe gating
├── invisibility.py         # Vectorized alpha compositing & frame metrics
├── recorder.py             # Lossless PNG screenshots & MP4/AVI video recording
├── requirements.txt        # Python dependencies
├── README.md               # Documentation & testing guide
├── static/
│   ├── index.html          # 4-page web application (Home, Live Studio, Settings, About)
│   ├── styles.css          # Dark midnight-blue glassmorphism UI & responsive layout
│   └── app.js              # Particle canvas, stream management & live API controls
├── tests/
│   └── test_cloak_pipeline.py  # Synthetic CV pipeline unit & integration tests
└── outputs/                # Created automatically for saved screenshots & recordings
```

---

## 2. Installation Instructions (Windows)

### Prerequisites
- **Python 3.11 or higher** (from [python.org](https://www.python.org/downloads/) — check *"Add python.exe to PATH"* during installation)
- A working **built-in or USB webcam**
- A solid-colored cloth (**Crimson Red** recommended by default; **Astral Blue** and **Emerald Green** also supported)

### Setup Steps

Open **PowerShell** inside the project directory:

```powershell
cd C:\Users\Jhanv\.gemini\antigravity\scratch\cloak-invisibility

# 1. Create a virtual environment
python -m venv .venv

# 2. Activate the virtual environment
.\.venv\Scripts\Activate.ps1

# 3. Upgrade pip and install dependencies
python -m pip install --upgrade pip
pip install -r requirements.txt
```

> **Optional MediaPipe Person Segmentation:**  
> To enable human-foreground gating (reduces accidental replacement of similarly colored background objects), install MediaPipe in your Python 3.11/3.12 virtual environment:
> ```powershell
> pip install mediapipe>=0.10.14
> ```
> If MediaPipe is not installed, CLOAK runs cleanly in pure OpenCV mode without errors.

---

## 3. Execution Commands

Start the CLOAK studio server:

```powershell
python app.py
```

Or launch via Uvicorn directly:

```powershell
uvicorn app:app --host 127.0.0.1 --port 8000
```

Then open your browser to:

```text
http://127.0.0.1:8000
```

Run the automated synthetic computer vision test suite:

```powershell
pytest -v
```

---

## 4. Module Breakdown

| Module | Responsibility |
| --- | --- |
| [`config.py`](config.py) | Stores `CloakConfig`, OpenCV HSV threshold presets (`red`, `blue`, `green`), and resolution profiles (`480p`, `720p`, `1080p`). |
| [`camera.py`](camera.py) | Manages `CameraManager` using Windows DirectShow (`cv2.CAP_DSHOW`) with fallback backend, multi-camera discovery without interrupting an active stream, resolution switching, horizontal mirroring, disconnect recovery, and rolling capture FPS. |
| [`background.py`](background.py) | Implements `BackgroundModel`, collecting 25 frames and computing a per-pixel median (`np.median`) to eliminate camera sensor noise, plus JPEG preview encoding and resolution-safe retrieval. |
| [`cloak_detection.py`](cloak_detection.py) | Implements `CloakDetector` to convert BGR frames to OpenCV HSV (`H: 0–179, S: 0–255, V: 0–255`), compute dual-range hue wrap-around masks for red (`0–10` & `170–179`), and apply `mask_sensitivity` tuning. |
| [`mask_processing.py`](mask_processing.py) | Implements `MaskProcessor` (elliptical `MORPH_OPEN` noise removal, `MORPH_CLOSE` pinhole filling, `dilate`, Gaussian alpha feathering) and optional `PersonSegmenter` via MediaPipe Selfie Segmentation. |
| [`invisibility.py`](invisibility.py) | Implements `InvisibilityEngine`, performing fast vectorized linear blending (`live + alpha * (bg - live)`), optional violet mask debug overlay, coverage percentage calculation, and processing latency/FPS telemetry. |
| [`recorder.py`](recorder.py) | Implements `MediaRecorder` for timestamped PNG screenshots, MP4 (`mp4v`) / AVI (`XVID`) video recording, writable directory validation, and recent file listing. |
| [`app.py`](app.py) | FastAPI server hosting the 4-page web UI, MJPEG `/stream/original` and `/stream/processed` endpoints, REST control endpoints, Windows native folder picker integration, and the background CV processing thread. |

---

## 5. Computer Vision Algorithm Explanation

1. **Median Background Calibration**  
   Before entering the frame, 25 consecutive webcam frames are stacked and reduced via pixel-wise median:
   $$B(x, y) = \operatorname{median}_{t=1..25} F_t(x, y)$$
   Unlike a single snapshot, median calibration suppresses transient sensor noise and brief flicker.

2. **BGR to HSV Color Space Conversion**  
   RGB values mix color and illumination intensity across all three channels, making shadows hard to threshold. Converting to **HSV** separates chromaticity (**Hue**) from color purity (**Saturation**) and brightness (**Value**).

3. **Dual-Range Red Hue Wrap-Around**  
   In OpenCV, Hue wraps around at `180` (`0` and `179` are both red). Crimson red spans both ends of the wheel, so CLOAK evaluates:
   $$M_{\text{raw}} = \text{inRange}(H, [0, 10]) \;\cup\; \text{inRange}(H, [170, 179])$$
   For Blue (`95–130`) and Green (`38–85`), a single contiguous range is used.

4. **Morphological Filtering & Edge Feathering**  
   - **Opening (`MORPH_OPEN`)**: Erodes then dilates to remove isolated single-pixel speckles.  
   - **Closing (`MORPH_CLOSE`)**: Dilates then erodes to fill tiny holes inside cloth folds.  
   - **Optional MediaPipe Gating**: Intersects the color mask with a dilated human-foreground mask so distant red/blue/green room objects are ignored.  
   - **Gaussian Alpha Feathering**: Blurs the normalized mask $\alpha \in [0, 1]$ so edges blend smoothly into the scene.

5. **Targeted Background Replacement**  
   Every pixel is composited with vectorized floating-point interpolation:
   $$O(x, y) = F(x, y) + \alpha(x, y)\,\bigl(B(x, y) - F(x, y)\bigr)$$
   Where $\alpha = 1$, the background completely replaces the cloak; where $\alpha = 0$, the live camera feed remains untouched.

---

## 6. System Architecture Diagram

```mermaid
flowchart LR
    CAM["camera.py<br/>Webcam & Device Discovery"] -->|Live BGR Frame| BG["background.py<br/>25-Frame Median Calibration"]
    CAM -->|Live BGR Frame| DET["cloak_detection.py<br/>BGR to HSV & Dual-Range Mask"]
    DET -->|Raw Binary Mask| MASK["mask_processing.py<br/>Morphology, Feathering & MediaPipe"]
    BG -->|Reference Background| COMP["invisibility.py<br/>Linear Alpha Compositor"]
    MASK -->|Feathered Alpha Matte| COMP
    COMP -->|Processed Frame| REC["recorder.py<br/>PNG Screenshots & MP4 Video"]
    COMP -->|MJPEG Streams & Telemetry| APP["app.py<br/>FastAPI Backend + Web Studio UI"]
    CFG["config.py<br/>Presets & Runtime State"] -.-> CAM
    CFG -.-> DET
    CFG -.-> MASK
    CFG -.-> COMP
```

---

## 7. Testing Procedure & Observed Limitations

### Recommended Manual Test Matrix
1. **Lighting Variations**: Test in bright daylight, warm indoor tungsten light, and dim ambient light; adjust `S Min`, `V Min`, and `Mask Sensitivity` in **Settings**.
2. **Cloak Colors**: Verify **Red** (default), **Blue**, and **Green** cloths plus **Custom** HSV sliders with **Mask Debug Overlay** enabled.
3. **Background Colors**: Test against neutral walls and rooms containing objects similar in color to the cloak; toggle **MediaPipe Person Gating** to compare background object rejection.
4. **Resolutions**: Switch between `480p`, `720p`, and `1080p` in **Settings** and verify FPS telemetry and background recalibration.
5. **Subject Motion & Partial Occlusion**: Wave the cloak rapidly, hold it partially folded, and step in/out of frame.
6. **Background Movement**: Move a chair after calibration to confirm why recalibration is needed when the static scene changes.

### Documented Limitations
- **Static Camera Requirement**: If the laptop or webcam moves after calibration, the stored background misaligns until recalibrated.
- **Auto-Exposure & White-Balance Drift**: Aggressive webcam auto-exposure can brighten or darken the room when a large bright cloth enters the frame, creating subtle brightness seams.
- **Color Collision Without MediaPipe**: Objects in the background sharing the exact cloak hue/saturation are replaced unless MediaPipe person gating is active.
- **Crease Shadows**: Deep folds in dark rooms drop Value (`V`) below threshold; lowering `V Min` or increasing `Mask Sensitivity` resolves most folds.

---

## 8. Future Enhancement Suggestions
- **Auto-Exposure Locking**: Expose camera manual exposure/white-balance controls via `cv2.CAP_PROP_AUTO_EXPOSURE` where supported by hardware.
- **Interactive Eyedropper Calibration**: Click directly on the live preview to sample cloth HSV statistics automatically.
- **Adaptive Background Updating**: Slowly update unoccluded background pixels to adapt to gradual daylight changes.
- **Neural Segmentation & Matting**: Integrate lightweight video matting (e.g., MODNet or SAM2) to cloak patterned fabrics regardless of solid color.

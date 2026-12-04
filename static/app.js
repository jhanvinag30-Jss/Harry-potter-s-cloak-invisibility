(() => {
  "use strict";

  const state = {
    activePage: "home",
    cameraRunning: false,
    showComparison: true,
    isRecording: false,
    lastCapturedAt: null,
    suppressSync: false,
    countdownActive: false,
    configTimers: {},
  };

  // ==================== DOM HELPERS ====================
  const $ = (id) => document.getElementById(id);
  const qsa = (sel) => Array.from(document.querySelectorAll(sel));

  function showAlert(message, kind = "error") {
    const banner = $("alert-banner");
    const msgEl = $("alert-message");
    if (!banner || !msgEl) return;
    msgEl.textContent = message;
    banner.classList.remove("hidden", "info");
    if (kind === "info") banner.classList.add("info");
  }

  function hideAlert() {
    $("alert-banner")?.classList.add("hidden");
  }

  async function api(url, method = "GET", body = null) {
    const opts = { method, headers: {} };
    if (body !== null) {
      opts.headers["Content-Type"] = "application/json";
      opts.body = JSON.stringify(body);
    }
    const res = await fetch(url, opts);
    let data = {};
    try {
      data = await res.json();
    } catch {
      data = {};
    }
    if (!res.ok) {
      const msg = data.detail || data.error || `Request failed (${res.status})`;
      throw new Error(msg);
    }
    return data;
  }

  function debouncePatch(key, payload, delayMs = 90) {
    clearTimeout(state.configTimers[key]);
    state.configTimers[key] = setTimeout(async () => {
      try {
        await api("/api/config", "POST", payload);
      } catch (err) {
        showAlert(err.message);
      }
    }, delayMs);
  }

  // ==================== NAVIGATION ====================
  function switchPage(pageName) {
    state.activePage = pageName;
    qsa(".page").forEach((el) => el.classList.remove("active"));
    $(`page-${pageName}`)?.classList.add("active");

    qsa(".nav-btn").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.page === pageName);
    });
  }

  function initNavigation() {
    qsa(".nav-btn").forEach((btn) => {
      btn.addEventListener("click", () => switchPage(btn.dataset.page));
    });

    qsa("[data-page-jump]").forEach((el) => {
      el.addEventListener("click", () => switchPage(el.dataset.pageJump));
    });

    document.querySelector(".brand")?.addEventListener("click", () => switchPage("home"));
    $("btn-start-experience")?.addEventListener("click", () => switchPage("studio"));
    $("alert-close")?.addEventListener("click", hideAlert);
  }

  // ==================== MAGICAL PARTICLES ====================
  function initParticles() {
    const canvas = $("particle-canvas");
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    let width = (canvas.width = window.innerWidth);
    let height = (canvas.height = window.innerHeight);

    const count = Math.min(55, Math.floor((width * height) / 28000));
    const motes = Array.from({ length: count }, () => ({
      x: Math.random() * width,
      y: Math.random() * height,
      vx: (Math.random() - 0.5) * 0.28,
      vy: (Math.random() - 0.5) * 0.28 - 0.06,
      r: Math.random() * 1.8 + 0.7,
      hue: Math.random() > 0.5 ? "139, 92, 246" : "56, 189, 248",
      alpha: Math.random() * 0.45 + 0.15,
    }));

    window.addEventListener("resize", () => {
      width = canvas.width = window.innerWidth;
      height = canvas.height = window.innerHeight;
    });

    function tick() {
      ctx.clearRect(0, 0, width, height);
      for (let i = 0; i < motes.length; i++) {
        const m = motes[i];
        m.x += m.vx;
        m.y += m.vy;
        if (m.x < 0) m.x = width;
        if (m.x > width) m.x = 0;
        if (m.y < 0) m.y = height;
        if (m.y > height) m.y = 0;

        ctx.beginPath();
        ctx.arc(m.x, m.y, m.r, 0, Math.PI * 2);
        ctx.fillStyle = `rgba(${m.hue}, ${m.alpha})`;
        ctx.fill();

        for (let j = i + 1; j < motes.length; j++) {
          const n = motes[j];
          const dx = m.x - n.x;
          const dy = m.y - n.y;
          const dist = Math.hypot(dx, dy);
          if (dist < 115) {
            ctx.beginPath();
            ctx.moveTo(m.x, m.y);
            ctx.lineTo(n.x, n.y);
            ctx.strokeStyle = `rgba(139, 92, 246, ${(1 - dist / 115) * 0.08})`;
            ctx.lineWidth = 0.7;
            ctx.stroke();
          }
        }
      }
      requestAnimationFrame(tick);
    }
    requestAnimationFrame(tick);
  }

  // ==================== STREAM MANAGEMENT ====================
  function syncStreams(cameraRunning, showComparison) {
    const imgOrig = $("img-original");
    const imgProc = $("img-processed");
    const phOrig = $("placeholder-original");
    const phProc = $("placeholder-processed");

    if (!cameraRunning) {
      if (imgOrig.getAttribute("src")) {
        imgOrig.removeAttribute("src");
        imgOrig.classList.add("hidden");
      }
      if (imgProc.getAttribute("src")) {
        imgProc.removeAttribute("src");
        imgProc.classList.add("hidden");
      }
      phOrig.classList.remove("hidden");
      phProc.classList.remove("hidden");
      return;
    }

    if (!imgProc.getAttribute("src")) {
      imgProc.src = `/stream/processed?t=${Date.now()}`;
      imgProc.classList.remove("hidden");
      phProc.classList.add("hidden");
    }

    if (showComparison) {
      if (!imgOrig.getAttribute("src")) {
        imgOrig.src = `/stream/original?t=${Date.now()}`;
        imgOrig.classList.remove("hidden");
        phOrig.classList.add("hidden");
      }
    } else if (imgOrig.getAttribute("src")) {
      imgOrig.removeAttribute("src");
      imgOrig.classList.add("hidden");
      phOrig.classList.remove("hidden");
    }
  }

  function applyComparisonLayout(showComparison) {
    state.showComparison = showComparison;
    const grid = $("video-grid");
    const btn = $("btn-toggle-comparison");
    if (grid) {
      grid.classList.toggle("comparison", showComparison);
      grid.classList.toggle("fullscreen-output", !showComparison);
    }
    if (btn) {
      btn.textContent = showComparison ? "Full-Screen Output" : "Show Comparison";
    }
    syncStreams(state.cameraRunning, showComparison);
  }

  // ==================== CAMERA DISCOVERY ====================
  async function refreshCameras(selectedIndex = null) {
    try {
      const data = await api("/api/cameras");
      const cameras = data.cameras || [];
      ["studio-cam-select", "set-cam-select"].forEach((selectId) => {
        const sel = $(selectId);
        if (!sel) return;
        const prev = selectedIndex !== null ? String(selectedIndex) : sel.value;
        sel.innerHTML = "";
        cameras.forEach((cam) => {
          const opt = document.createElement("option");
          opt.value = String(cam.index);
          opt.textContent = cam.available
            ? `${cam.name} (${cam.resolution})`
            : cam.name;
          sel.appendChild(opt);
        });
        if (prev && Array.from(sel.options).some((o) => o.value === prev)) {
          sel.value = prev;
        }
      });
    } catch {
      // Ignore transient scan failures
    }
  }

  // ==================== BACKGROUND CALIBRATION ====================
  async function triggerCalibration() {
    if (!state.cameraRunning) {
      showAlert("Start the camera before calibrating the background.");
      return;
    }

    const useCountdown = $("chk-countdown")?.checked;
    const overlay = $("countdown-overlay");
    const numEl = $("countdown-number");
    const capEl = $("countdown-caption");

    if (useCountdown && !state.countdownActive) {
      state.countdownActive = true;
      overlay?.classList.remove("hidden");
      capEl.textContent = "Step out of the camera frame...";
      for (let s = 3; s >= 1; s--) {
        numEl.textContent = String(s);
        await new Promise((r) => setTimeout(r, 950));
      }
      numEl.textContent = "...";
      capEl.textContent = "Capturing 25-frame median background...";
      state.countdownActive = false;
    } else {
      overlay?.classList.remove("hidden");
      numEl.textContent = "...";
      capEl.textContent = "Capturing 25-frame median background...";
    }

    try {
      await api("/api/background/capture", "POST", {});
    } catch (err) {
      overlay?.classList.add("hidden");
      showAlert(err.message);
    }
  }

  // ==================== STUDIO & SETTINGS CONTROLS ====================
  function bindControls() {
    $("btn-cam-start")?.addEventListener("click", async () => {
      hideAlert();
      try {
        const idx = Number($("studio-cam-select")?.value || 0);
        await api("/api/camera/start", "POST", { camera_index: idx });
        await pollStatus();
      } catch (err) {
        showAlert(err.message);
      }
    });

    $("btn-cam-stop")?.addEventListener("click", async () => {
      try {
        await api("/api/camera/stop", "POST");
        await pollStatus();
      } catch (err) {
        showAlert(err.message);
      }
    });

    $("btn-refresh-cams")?.addEventListener("click", () => refreshCameras());

    ["studio-cam-select", "set-cam-select"].forEach((id) => {
      $(id)?.addEventListener("change", (e) => {
        const camera_index = Number(e.target.value);
        $("studio-cam-select").value = String(camera_index);
        $("set-cam-select").value = String(camera_index);
        debouncePatch("cam", { camera_index }, 10);
      });
    });

    $("btn-cal-capture")?.addEventListener("click", triggerCalibration);
    $("btn-banner-calibrate")?.addEventListener("click", triggerCalibration);

    $("btn-cal-clear")?.addEventListener("click", async () => {
      try {
        await api("/api/background/clear", "POST");
        state.lastCapturedAt = null;
        await pollStatus();
      } catch (err) {
        showAlert(err.message);
      }
    });

    $("btn-toggle-comparison")?.addEventListener("click", async () => {
      const next = !state.showComparison;
      applyComparisonLayout(next);
      debouncePatch("comparison", { show_comparison: next }, 10);
    });

    $("btn-browser-fullscreen")?.addEventListener("click", () => {
      const grid = $("video-grid");
      if (!grid) return;
      if (!document.fullscreenElement) {
        grid.requestFullscreen?.().catch(() => {});
      } else {
        document.exitFullscreen?.().catch(() => {});
      }
    });

    // Color preset pills
    qsa(".color-pill").forEach((pill) => {
      pill.addEventListener("click", async () => {
        const color = pill.dataset.color;
        qsa(".color-pill").forEach((p) => p.classList.toggle("active", p === pill));
        try {
          const resp = await api("/api/config", "POST", { cloak_color: color });
          if (resp.config) syncConfigInputs(resp.config);
        } catch (err) {
          showAlert(err.message);
        }
      });
    });

    // Quick toggles
    $("chk-invisibility")?.addEventListener("change", (e) => {
      debouncePatch("invis", { invisibility_enabled: e.target.checked }, 10);
    });
    $("chk-mask-overlay")?.addEventListener("change", (e) => {
      debouncePatch("overlay", { show_mask_overlay: e.target.checked }, 10);
    });
    ["chk-mediapipe-studio", "chk-mediapipe-settings"].forEach((id) => {
      $(id)?.addEventListener("change", (e) => {
        const checked = e.target.checked;
        $("chk-mediapipe-studio").checked = checked;
        $("chk-mediapipe-settings").checked = checked;
        debouncePatch("mp", { use_person_segmentation: checked }, 10);
      });
    });

    // Synchronized sliders between Studio and Settings
    bindPairedSlider("rng-studio-sensitivity", "rng-set-sensitivity", "mask_sensitivity", (v) =>
      Number(v).toFixed(2),
      ["val-studio-sensitivity", "val-set-sensitivity"]
    );
    bindPairedSlider("rng-studio-smoothing", "rng-set-smoothing", "edge_smoothing", (v) =>
      Number(v).toFixed(2),
      ["val-studio-smoothing", "val-set-smoothing"]
    );
    bindPairedSlider("rng-studio-blur", "rng-set-blur", "blur_intensity", (v) => `${v} px`, [
      "val-studio-blur",
      "val-set-blur",
    ]);

    // Settings HSV sliders
    const hsvFields = [
      ["rng-h-min", "val-h-min", "h_min"],
      ["rng-h-max", "val-h-max", "h_max"],
      ["rng-s-min", "val-s-min", "s_min"],
      ["rng-s-max", "val-s-max", "s_max"],
      ["rng-v-min", "val-v-min", "v_min"],
      ["rng-v-max", "val-v-max", "v_max"],
      ["rng-h2-min", "val-h2-min", "h2_min"],
      ["rng-h2-max", "val-h2-max", "h2_max"],
    ];
    hsvFields.forEach(([inputId, labelId, key]) => {
      $(inputId)?.addEventListener("input", (e) => {
        const val = Number(e.target.value);
        $(labelId).textContent = String(val);
        $("settings-color-badge").textContent = "CUSTOM";
        qsa(".color-pill").forEach((p) =>
          p.classList.toggle("active", p.dataset.color === "custom")
        );
        debouncePatch(key, { cloak_color: "custom", [key]: val });
      });
    });

    $("chk-dual-range")?.addEventListener("change", (e) => {
      $("dual-hue-controls")?.classList.toggle("hidden", !e.target.checked);
      debouncePatch("dual", { cloak_color: "custom", use_dual_range: e.target.checked }, 10);
    });

    // Settings Morphology & MediaPipe sliders
    const procFields = [
      ["rng-kernel", "val-kernel", "morph_kernel_size", (v) => `${v} px`],
      ["rng-open", "val-open", "open_iterations", (v) => String(v)],
      ["rng-close", "val-close", "close_iterations", (v) => String(v)],
      ["rng-dilate", "val-dilate", "dilate_iterations", (v) => String(v)],
      ["rng-mp-conf", "val-mp-conf", "person_confidence", (v) => Number(v).toFixed(2)],
      ["rng-mp-dilate", "val-mp-dilate", "person_mask_dilation", (v) => `${v} px`],
      ["rng-target-fps", "val-target-fps", "target_fps", (v) => String(v)],
      ["rng-rec-fps", "val-rec-fps", "recording_fps", (v) => String(v)],
    ];
    procFields.forEach(([inputId, labelId, key, fmt]) => {
      $(inputId)?.addEventListener("input", (e) => {
        const raw = Number(e.target.value);
        $(labelId).textContent = fmt(raw);
        debouncePatch(key, { [key]: raw });
      });
    });

    $("set-resolution")?.addEventListener("change", (e) => {
      debouncePatch("res", { resolution_label: e.target.value }, 10);
    });
    $("chk-mirror")?.addEventListener("change", (e) => {
      debouncePatch("mirror", { mirror_frame: e.target.checked }, 10);
    });

    // Screenshot & Recording
    $("btn-screenshot")?.addEventListener("click", async () => {
      try {
        const res = await api("/api/screenshot", "POST");
        showAlert(`Screenshot saved: ${res.file.filename}`, "info");
        renderRecentFiles(res.recent_files || []);
      } catch (err) {
        showAlert(err.message);
      }
    });

    $("btn-record-toggle")?.addEventListener("click", async () => {
      try {
        if (!state.isRecording) {
          await api("/api/recording/start", "POST");
        } else {
          const res = await api("/api/recording/stop", "POST");
          if (res.result?.filename) {
            showAlert(`Recording saved: ${res.result.filename}`, "info");
          }
          renderRecentFiles(res.recent_files || []);
        }
        await pollStatus();
      } catch (err) {
        showAlert(err.message);
      }
    });

    // Output directory
    $("btn-apply-dir")?.addEventListener("click", async () => {
      const path = $("inp-output-dir")?.value?.trim();
      if (!path) return;
      try {
        const res = await api("/api/output-dir", "POST", { output_dir: path });
        $("inp-output-dir").value = res.output_dir;
        $("strip-output-dir").textContent = res.output_dir;
        renderRecentFiles(res.recent_files || []);
        showAlert(`Output directory updated to ${res.output_dir}`, "info");
      } catch (err) {
        showAlert(err.message);
      }
    });

    $("btn-browse-dir")?.addEventListener("click", async () => {
      try {
        const res = await api("/api/output-dir/browse", "POST");
        if (!res.cancelled && res.output_dir) {
          $("inp-output-dir").value = res.output_dir;
          $("strip-output-dir").textContent = res.output_dir;
          renderRecentFiles(res.recent_files || []);
          showAlert(`Output directory set to ${res.output_dir}`, "info");
        }
      } catch (err) {
        showAlert(err.message);
      }
    });
  }

  function bindPairedSlider(idA, idB, key, formatFn, labelIds) {
    const sync = (val) => {
      const elA = $(idA);
      const elB = $(idB);
      if (elA) elA.value = String(val);
      if (elB) elB.value = String(val);
      labelIds.forEach((lid) => {
        const lbl = $(lid);
        if (lbl) lbl.textContent = formatFn(val);
      });
    };

    [idA, idB].forEach((id) => {
      $(id)?.addEventListener("input", (e) => {
        const val = Number(e.target.value);
        sync(val);
        debouncePatch(key, { [key]: val });
      });
    });
  }

  // ==================== STATUS RENDERING ====================
  function syncConfigInputs(cfg) {
    if (!cfg || state.suppressSync) return;
    const setVal = (id, val) => {
      const el = $(id);
      if (el && document.activeElement !== el) el.value = String(val);
    };
    const setTxt = (id, txt) => {
      const el = $(id);
      if (el) el.textContent = txt;
    };
    const setChk = (id, val) => {
      const el = $(id);
      if (el) el.checked = Boolean(val);
    };

    qsa(".color-pill").forEach((p) =>
      p.classList.toggle("active", p.dataset.color === cfg.cloak_color)
    );
    setTxt("settings-color-badge", String(cfg.cloak_color || "red").toUpperCase());

    setVal("rng-h-min", cfg.h_min);
    setTxt("val-h-min", cfg.h_min);
    setVal("rng-h-max", cfg.h_max);
    setTxt("val-h-max", cfg.h_max);
    setVal("rng-s-min", cfg.s_min);
    setTxt("val-s-min", cfg.s_min);
    setVal("rng-s-max", cfg.s_max);
    setTxt("val-s-max", cfg.s_max);
    setVal("rng-v-min", cfg.v_min);
    setTxt("val-v-min", cfg.v_min);
    setVal("rng-v-max", cfg.v_max);
    setTxt("val-v-max", cfg.v_max);

    setChk("chk-dual-range", cfg.use_dual_range);
    $("dual-hue-controls")?.classList.toggle("hidden", !cfg.use_dual_range);
    setVal("rng-h2-min", cfg.h2_min);
    setTxt("val-h2-min", cfg.h2_min);
    setVal("rng-h2-max", cfg.h2_max);
    setTxt("val-h2-max", cfg.h2_max);

    setVal("rng-studio-sensitivity", cfg.mask_sensitivity);
    setVal("rng-set-sensitivity", cfg.mask_sensitivity);
    setTxt("val-studio-sensitivity", Number(cfg.mask_sensitivity).toFixed(2));
    setTxt("val-set-sensitivity", Number(cfg.mask_sensitivity).toFixed(2));

    setVal("rng-studio-smoothing", cfg.edge_smoothing);
    setVal("rng-set-smoothing", cfg.edge_smoothing);
    setTxt("val-studio-smoothing", Number(cfg.edge_smoothing).toFixed(2));
    setTxt("val-set-smoothing", Number(cfg.edge_smoothing).toFixed(2));

    setVal("rng-studio-blur", cfg.blur_intensity);
    setVal("rng-set-blur", cfg.blur_intensity);
    setTxt("val-studio-blur", `${cfg.blur_intensity} px`);
    setTxt("val-set-blur", `${cfg.blur_intensity} px`);

    setVal("rng-kernel", cfg.morph_kernel_size);
    setTxt("val-kernel", `${cfg.morph_kernel_size} px`);
    setVal("rng-open", cfg.open_iterations);
    setTxt("val-open", cfg.open_iterations);
    setVal("rng-close", cfg.close_iterations);
    setTxt("val-close", cfg.close_iterations);
    setVal("rng-dilate", cfg.dilate_iterations);
    setTxt("val-dilate", cfg.dilate_iterations);

    setChk("chk-invisibility", cfg.invisibility_enabled);
    setChk("chk-mask-overlay", cfg.show_mask_overlay);
    setChk("chk-mediapipe-studio", cfg.use_person_segmentation);
    setChk("chk-mediapipe-settings", cfg.use_person_segmentation);
    setVal("rng-mp-conf", cfg.person_confidence);
    setTxt("val-mp-conf", Number(cfg.person_confidence).toFixed(2));
    setVal("rng-mp-dilate", cfg.person_mask_dilation);
    setTxt("val-mp-dilate", `${cfg.person_mask_dilation} px`);

    setVal("set-resolution", cfg.resolution_label);
    setVal("rng-target-fps", cfg.target_fps);
    setTxt("val-target-fps", cfg.target_fps);
    setVal("rng-rec-fps", cfg.recording_fps);
    setTxt("val-rec-fps", cfg.recording_fps);
    setChk("chk-mirror", cfg.mirror_frame);
    setVal("inp-output-dir", cfg.output_dir);
    setTxt("strip-output-dir", cfg.output_dir);

    if (cfg.show_comparison !== state.showComparison) {
      applyComparisonLayout(Boolean(cfg.show_comparison));
    }
  }

  function renderRecentFiles(files) {
    const list = $("recent-files-list");
    if (!list) return;
    if (!files || files.length === 0) {
      list.innerHTML =
        '<span class="muted">No screenshots or recordings saved in this session yet.</span>';
      return;
    }
    list.innerHTML = "";
    files.forEach((f) => {
      const a = document.createElement("a");
      a.className = "file-chip";
      a.href = `/api/outputs/${encodeURIComponent(f.filename)}`;
      a.download = f.filename;
      const kb = Math.max(1, Math.round((f.size_bytes || 0) / 1024));
      a.textContent = `${f.kind === "video" ? "VID" : "IMG"}  ${f.filename} (${kb} KB)`;
      list.appendChild(a);
    });
  }

  async function pollStatus() {
    try {
      const data = await api("/api/status");
      const cam = data.camera || {};
      const bg = data.background || {};
      const eng = data.engine || {};
      const rec = data.recorder || {};

      const wasRunning = state.cameraRunning;
      state.cameraRunning = Boolean(cam.is_running);

      // Topbar pills
      const pill = $("global-cam-pill");
      const pillLbl = $("global-cam-label");
      pill.classList.remove("live", "error", "offline");
      if (state.cameraRunning) {
        pill.classList.add("live");
        pillLbl.textContent = `Camera #${cam.camera_index} Live`;
      } else if (data.error) {
        pill.classList.add("error");
        pillLbl.textContent = "Camera Error";
      } else {
        pill.classList.add("offline");
        pillLbl.textContent = "Camera Standby";
      }

      const procFps = Number(eng.processing_fps || 0).toFixed(1);
      $("global-fps-pill").textContent = `${procFps} FPS`;

      // Studio buttons & stream binding
      $("btn-cam-start").disabled = state.cameraRunning;
      $("btn-cam-stop").disabled = !state.cameraRunning;
      $("btn-screenshot").disabled = !state.cameraRunning;
      $("btn-record-toggle").disabled = !state.cameraRunning;
      $("badge-cam-idx").textContent = `CAM #${cam.camera_index ?? 0}`;

      if (wasRunning !== state.cameraRunning) {
        syncStreams(state.cameraRunning, state.showComparison);
      }

      // Telemetry
      $("stat-cap-fps").textContent = `${Number(cam.capture_fps || 0).toFixed(1)} FPS`;
      $("stat-proc-fps").textContent = `${procFps} FPS`;
      $("stat-latency").textContent = `${Number(eng.latency_ms || 0).toFixed(1)} ms`;
      $("stat-coverage").textContent = `${Number(eng.cloak_coverage_pct || 0).toFixed(1)}%`;
      $("stat-resolution").textContent = state.cameraRunning
        ? `${cam.width}x${cam.height}`
        : "--";

      // Calibration Banner & Overlay
      const calBanner = $("calibration-banner");
      calBanner?.classList.toggle("hidden", Boolean(bg.is_calibrated));

      if (!state.countdownActive) {
        const overlay = $("countdown-overlay");
        if (bg.is_capturing) {
          overlay?.classList.remove("hidden");
          $("countdown-number").textContent = `${Math.round((bg.capture_progress || 0) * 100)}%`;
          $("countdown-caption").textContent = `Calibrating background (${bg.frames_collected}/${bg.target_frames})...`;
        } else {
          overlay?.classList.add("hidden");
        }
      }

      // Background Preview
      const bgImg = $("img-bg-preview");
      const bgEmpty = $("bg-preview-empty");
      if (bg.is_calibrated) {
        if (bg.captured_at !== state.lastCapturedAt) {
          state.lastCapturedAt = bg.captured_at;
          bgImg.src = `/api/background/preview?t=${Date.now()}`;
        }
        bgImg.classList.remove("hidden");
        bgEmpty.classList.add("hidden");
      } else {
        bgImg.removeAttribute("src");
        bgImg.classList.add("hidden");
        bgEmpty.classList.remove("hidden");
      }

      // Effect badge
      const effBadge = $("badge-effect-state");
      if (eng.effect_active) {
        effBadge.textContent = "CLOAK ACTIVE";
        effBadge.classList.add("active");
      } else if (state.cameraRunning && !bg.is_calibrated) {
        effBadge.textContent = "NEEDS CALIBRATION";
        effBadge.classList.remove("active");
      } else if (state.cameraRunning) {
        effBadge.textContent = "BYPASSED";
        effBadge.classList.remove("active");
      } else {
        effBadge.textContent = "STANDBY";
        effBadge.classList.remove("active");
      }

      // MediaPipe status
      const seg = eng.segmentation || {};
      const mpStudio = $("chk-mediapipe-studio");
      const mpSettings = $("chk-mediapipe-settings");
      if (mpStudio) mpStudio.disabled = !seg.available;
      if (mpSettings) mpSettings.disabled = !seg.available;
      $("mediapipe-status-note").textContent = seg.message || "";
      $("mp-settings-hint").textContent = seg.message || "";

      // Recording state
      state.isRecording = Boolean(rec.is_recording);
      $("badge-rec").classList.toggle("hidden", !state.isRecording);
      $("rec-timer").textContent = `REC ${Number(rec.recording_duration_sec || 0).toFixed(1)}s`;
      $("btn-record-toggle").textContent = state.isRecording ? "Stop REC" : "Start REC";

      if (data.error) {
        showAlert(data.error);
      }

      syncConfigInputs(data.config);
      renderRecentFiles(data.recent_files || []);
    } catch {
      // Backend temporarily unreachable
    }
  }

  // ==================== BOOTSTRAP ====================
  document.addEventListener("DOMContentLoaded", async () => {
    initParticles();
    initNavigation();
    bindControls();
    await refreshCameras();
    await pollStatus();
    setInterval(pollStatus, 750);
  });
})();

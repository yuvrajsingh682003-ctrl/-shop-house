// static/js/qr_scanner.js
const TARGET_FORMATS = [
  "qr_code",
  "ean_13",
  "ean_8",
  "upc_a",
  "upc_e",
  "code_128",
  "code_39",
  "itf",
];

// ---- 1. Safe Config & CSRF Bootstrapping ----
function readConfig() {
  const el = document.getElementById("kapda-scanner-config");
  if (!el) throw new Error("Missing #kapda-scanner-config JSON block.");
  return JSON.parse(el.textContent);
}

function getCsrfToken() {
  return document.querySelector('meta[name="csrf-token"]')?.getAttribute("content") || "";
}

// ---- 2. Web Audio POS Beep (No external audio files) ----
class FeedbackEngine {
  constructor() {
    this.audioCtx = null;
  }

  unlock() {
    const AudioCtx = window.AudioContext || window.webkitAudioContext;
    if (!AudioCtx) return;
    if (!this.audioCtx) this.audioCtx = new AudioCtx();
    if (this.audioCtx.state === "suspended") {
      this.audioCtx.resume().catch(() => {});
    }
  }

  beep(success = true) {
    try {
      this.unlock();
      if (!this.audioCtx) return;
      const osc = this.audioCtx.createOscillator();
      const gain = this.audioCtx.createGain();
      osc.type = success ? "sine" : "sawtooth";
      osc.frequency.setValueAtTime(success ? 1850 : 320, this.audioCtx.currentTime);
      gain.gain.setValueAtTime(0.18, this.audioCtx.currentTime);
      gain.gain.exponentialRampToValueAtTime(0.001, this.audioCtx.currentTime + (success ? 0.11 : 0.22));
      osc.connect(gain);
      gain.connect(this.audioCtx.destination);
      osc.start();
      osc.stop(this.audioCtx.currentTime + (success ? 0.12 : 0.23));
    } catch {
      // Ignore audio restrictions if device is muted
    }
    if (navigator.vibrate) {
      navigator.vibrate(success ? 60 : [80, 40, 80]);
    }
  }
}

// ---- 3. Load Detector (ZXing-WASM Ponyfill -> Native fallback) ----
let detectorPromise = null;
async function getDetector() {
  if (detectorPromise) return detectorPromise;

  detectorPromise = (async () => {
    try {
      // Uses zxing-cpp WebAssembly: consistent 1D + 2D detection on iOS, Android & Desktop
      const { BarcodeDetector } = await import(
        "https://cdn.jsdelivr.net/npm/barcode-detector@3/ponyfill/+esm"
      );
      return new BarcodeDetector({ formats: TARGET_FORMATS });
    } catch (cdnErr) {
      if ("BarcodeDetector" in window) {
        return new window.BarcodeDetector({ formats: TARGET_FORMATS });
      }
      throw new Error(`Barcode engine failed to load (${cdnErr.message}). Use USB/manual entry.`);
    }
  })();

  return detectorPromise;
}

// ---- 4. Singleton Camera & Scan Controller ----
class KapdaScanner {
  constructor(config) {
    this.config = config;
    this.feedback = new FeedbackEngine();

    this.stageEl = document.getElementById("scanner-stage");
    this.videoEl = document.getElementById("scanner-video");
    this.statusEl = document.getElementById("scan-status");
    this.startBtn = document.getElementById("btn-start");
    this.stopBtn = document.getElementById("btn-stop");
    this.torchBtn = document.getElementById("btn-torch");
    this.cameraSelect = document.getElementById("camera-select");
    this.modeSelect = document.getElementById("scan-mode");
    this.cartBadge = document.getElementById("cart-badge");
    this.manualForm = document.getElementById("manual-scan-form");
    this.manualInput = document.getElementById("manual-code-input");
    this.fileInput = document.getElementById("file-scan-input");

    if (this.config.mode && this.modeSelect.querySelector(`option[value="${this.config.mode}"]`)) {
      this.modeSelect.value = this.config.mode;
    }

    this.state = "IDLE"; // IDLE | STARTING | SCANNING | PROCESSING
    this.activeStream = null;
    this.scanTimer = null;
    this.torchOn = false;
    this.sessionToken = 0; // Prevents stale async starts from hijacking the video element

    this.bindEvents();
  }

  setStatus(message, variant = "secondary") {
    this.statusEl.className = `alert alert-${variant} text-center`;
    this.statusEl.textContent = message;
  }

  flashStage(type) {
    const cls = type === "success" ? "scan-success" : "scan-error";
    this.stageEl.classList.remove("scan-success", "scan-error");
    void this.stageEl.offsetWidth; // trigger reflow
    this.stageEl.classList.add(cls);
    setTimeout(() => this.stageEl.classList.remove(cls), 700);
  }

  bindEvents() {
    this.startBtn.addEventListener("click", () => {
      this.feedback.unlock();
      this.startCamera(this.cameraSelect.value || null);
    });

    this.stopBtn.addEventListener("click", () => this.stopCamera("Camera stopped."));

    this.cameraSelect.addEventListener("change", () => {
      if (this.state === "SCANNING" || this.state === "STARTING") {
        this.startCamera(this.cameraSelect.value);
      }
    });

    this.torchBtn.addEventListener("click", () => this.toggleTorch());

    this.manualForm.addEventListener("submit", (e) => {
      e.preventDefault();
      this.feedback.unlock();
      const code = this.manualInput.value.trim();
      if (!code) return;
      this.manualInput.value = "";
      this.handleDetectedCode(code);
    });

    this.fileInput.addEventListener("change", async (e) => {
      const file = e.target.files?.[0];
      if (!file) return;
      this.feedback.unlock();
      await this.scanImageFile(file);
      this.fileInput.value = "";
    });

    // Release camera cleanly when backgrounding tab or navigating away
    document.addEventListener("visibilitychange", () => {
      if (document.hidden && this.state === "SCANNING") {
        this.stopCamera("Camera paused (tab hidden).");
      }
    });
    window.addEventListener("pagehide", () => this.stopCamera());
  }

  async startCamera(deviceId = null) {
    if (this.state === "PROCESSING") return;

    // Secure Context check before calling getUserMedia
    if (!window.isSecureContext || !navigator.mediaDevices?.getUserMedia) {
      this.setStatus(
        "Live camera requires HTTPS (or localhost). Serve over HTTPS or use Photo Upload / USB entry.",
        "danger"
      );
      return;
    }

    // Always tear down any existing stream first (prevents competing instances)
    await this.stopCamera();

    const mySession = ++this.sessionToken;
    this.state = "STARTING";
    this.startBtn.disabled = true;
    this.setStatus("Starting camera & loading barcode engine...", "info");

    try {
      const [detector, stream] = await Promise.all([
        getDetector(),
        navigator.mediaDevices.getUserMedia({
          audio: false,
          video: deviceId
            ? { deviceId: { exact: deviceId }, width: { ideal: 1280 }, height: { ideal: 720 } }
            : { facingMode: { ideal: "environment" }, width: { ideal: 1280 }, height: { ideal: 720 } },
        }),
      ]);

      // Abort if user clicked Stop or navigated while permissions prompt was open
      if (mySession !== this.sessionToken) {
        stream.getTracks().forEach((t) => t.stop());
        return;
      }

      this.detector = detector;
      this.activeStream = stream;
      this.videoEl.srcObject = stream;
      await this.videoEl.play();

      const track = stream.getVideoTracks()[0];
      await this.configureTrackCapabilities(track);
      await this.populateCameraList(track.getSettings().deviceId);

      this.state = "SCANNING";
      this.stopBtn.disabled = false;
      this.setStatus("Point camera at QR code or barcode...", "primary");
      this.scheduleNextFrame(mySession);
    } catch (err) {
      await this.stopCamera();
      const friendly =
        err.name === "NotAllowedError"
          ? "Camera permission denied. Allow camera access in browser site settings."
          : err.name === "NotReadableError"
          ? "Camera is busy in another app or tab. Close other camera apps and retry."
          : err.message || "Unable to access camera.";
      this.setStatus(friendly, "danger");
    }
  }

  async configureTrackCapabilities(track) {
    if (!track?.getCapabilities) return;
    const caps = track.getCapabilities();

    // Hint continuous autofocus on mobile cameras for sharp hangtag barcodes
    if (Array.isArray(caps.focusMode) && caps.focusMode.includes("continuous")) {
      try {
        await track.applyConstraints({ advanced: [{ focusMode: "continuous" }] });
      } catch {
        // Not all drivers accept focusMode constraints
      }
    }

    this.torchOn = false;
    this.torchBtn.hidden = !caps.torch;
  }

  async populateCameraList(activeDeviceId) {
    if (!navigator.mediaDevices?.enumerateDevices) return;
    const devices = await navigator.mediaDevices.enumerateDevices();
    const cams = devices.filter((d) => d.kind === "videoinput");
    if (cams.length <= 1) {
      this.cameraSelect.hidden = true;
      return;
    }
    this.cameraSelect.innerHTML = "";
    cams.forEach((cam, idx) => {
      const opt = document.createElement("option");
      opt.value = cam.deviceId;
      opt.textContent = cam.label || `Camera ${idx + 1}`;
      opt.selected = cam.deviceId === activeDeviceId;
      this.cameraSelect.appendChild(opt);
    });
    this.cameraSelect.hidden = false;
  }

  async toggleTorch() {
    const track = this.activeStream?.getVideoTracks()?.[0];
    if (!track) return;
    try {
      this.torchOn = !this.torchOn;
      await track.applyConstraints({ advanced: [{ torch: this.torchOn }] });
      this.torchBtn.classList.toggle("btn-warning", this.torchOn);
      this.torchBtn.classList.toggle("btn-outline-warning", !this.torchOn);
    } catch {
      this.torchOn = false;
    }
  }

  scheduleNextFrame(mySession) {
    if (this.state !== "SCANNING" || mySession !== this.sessionToken) return;

    this.scanTimer = window.setTimeout(async () => {
      if (this.state !== "SCANNING" || mySession !== this.sessionToken) return;

      if (this.videoEl.readyState >= HTMLMediaElement.HAVE_CURRENT_DATA) {
        try {
          const results = await this.detector.detect(this.videoEl);
          if (results && results.length > 0 && results[0].rawValue) {
            await this.handleDetectedCode(results[0].rawValue);
            return; // Stop loop immediately once code is captured
          }
        } catch (err) {
          console.warn("Frame detection warning:", err);
        }
      }
      this.scheduleNextFrame(mySession);
    }, 110); // ~9 FPS throttles CPU/battery while remaining instant
  }

  async stopCamera(statusText = null) {
    this.sessionToken++; // Invalidate any pending async start/frame timers
    if (this.scanTimer) {
      clearTimeout(this.scanTimer);
      this.scanTimer = null;
    }
    if (this.activeStream) {
      this.activeStream.getTracks().forEach((track) => track.stop());
      this.activeStream = null;
    }
    this.videoEl.pause();
    this.videoEl.srcObject = null;
    this.torchBtn.hidden = true;
    this.startBtn.disabled = false;
    this.stopBtn.disabled = true;

    if (this.state !== "PROCESSING") {
      this.state = "IDLE";
    }
    if (statusText) this.setStatus(statusText, "secondary");
  }

  async scanImageFile(file) {
    try {
      const detector = await getDetector();
      const bitmap = await createImageBitmap(file);
      const results = await detector.detect(bitmap);
      bitmap.close?.();

      if (!results?.length || !results[0].rawValue) {
        this.feedback.beep(false);
        this.flashStage("error");
        this.setStatus("No barcode or QR code detected in that photo.", "warning");
        return;
      }
      await this.handleDetectedCode(results[0].rawValue);
    } catch (err) {
      this.setStatus(`Photo scan error: ${err.message}`, "danger");
    }
  }

  async postJson(url, payload) {
    const headers = { "Content-Type": "application/json", Accept: "application/json" };
    const csrf = getCsrfToken();
    if (csrf) headers["X-CSRFToken"] = csrf;

    const res = await fetch(url, {
      method: "POST",
      headers,
      credentials: "same-origin",
      body: JSON.stringify(payload),
    });

    const contentType = res.headers.get("content-type") || "";
    if (!contentType.includes("application/json")) {
      throw new Error(`Unexpected server response (${res.status}). Session may have expired.`);
    }

    const body = await res.json();
    if (!res.ok || !body.ok) {
      throw new Error(body.error || `Request failed (${res.status})`);
    }
    return body;
  }

  async handleDetectedCode(rawCode) {
    if (this.state === "PROCESSING") return;
    this.state = "PROCESSING";

    // 1. Visual + Audio feedback and immediate stream release
    this.feedback.beep(true);
    this.flashStage("success");
    await this.stopCamera();

    this.setStatus(`Detected "${rawCode}" — looking up inventory...`, "info");

    try {
      const mode = this.modeSelect.value;
      const data = await this.postJson(this.config.resolveUrl, { code: rawCode, mode });

      if (data.action === "add_to_cart") {
        await this.executeAddToCart(data.variant.id);
      } else if (data.action === "quick_sale") {
        await this.executeQuickSale(data.variant.id);
      } else if (data.action === "pick_size") {
        this.openSizePicker(data);
      } else {
        throw new Error(`Unsupported workflow action: ${data.action}`);
      }
    } catch (err) {
      this.feedback.beep(false);
      this.flashStage("error");
      this.setStatus(err.message, "danger");
    } finally {
      this.state = "IDLE";
    }
  }

  async executeAddToCart(variantId) {
    const res = await this.postJson(this.config.addCartUrl, { variant_id: variantId, qty: 1 });
    this.cartBadge.textContent = `Cart: ${res.cart_count}`;
    this.setStatus(res.message, "success");
  }

  async executeQuickSale(variantId) {
    const res = await this.postJson(this.config.quickSaleUrl, { variant_id: variantId, qty: 1 });
    this.setStatus(`${res.message} (Stock left: ${res.remaining_stock})`, "success");
  }

  openSizePicker(data) {
    document.getElementById("sp-product-name").textContent = data.product.name;
    document.getElementById("sp-product-img").src = data.product.image_url;
    document.getElementById("sp-product-code").textContent = `Code: ${data.code}`;

    const container = document.getElementById("sp-size-buttons");
    container.innerHTML = "";

    const modalEl = document.getElementById("size-picker-modal");
    const bsModal = window.bootstrap ? window.bootstrap.Modal.getOrCreateInstance(modalEl) : null;

    data.variants.forEach((v) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "btn btn-outline-dark d-flex justify-content-between align-items-center";
      btn.disabled = v.stock_qty <= 0;
      btn.innerHTML = `
        <span><strong>${v.size}</strong> ${v.color ? `(${v.color})` : ""} — ₹${v.price.toFixed(2)}</span>
        <span class="badge ${v.stock_qty > 0 ? "bg-success" : "bg-secondary"}">
          ${v.stock_qty > 0 ? `${v.stock_qty} in stock` : "Sold out"}
        </span>
      `;
      btn.addEventListener("click", async () => {
        bsModal?.hide();
        try {
          if (this.modeSelect.value === "quick_sale") {
            await this.executeQuickSale(v.id);
          } else {
            await this.executeAddToCart(v.id);
          }
        } catch (err) {
          this.feedback.beep(false);
          this.setStatus(err.message, "danger");
        }
      });
      container.appendChild(btn);
    });

    if (bsModal) {
      bsModal.show();
    } else {
      // Fallback if Bootstrap JS isn't loaded
      modalEl.style.display = "block";
      modalEl.classList.add("show");
    }
    this.setStatus(`Select size for ${data.product.name}.`, "info");
  }
}

document.addEventListener("DOMContentLoaded", () => {
  try {
    const config = readConfig();
    new KapdaScanner(config);
  } catch (err) {
    console.error(err);
    const status = document.getElementById("scan-status");
    if (status) {
      status.className = "alert alert-danger";
      status.textContent = `Scanner initialization failed: ${err.message}`;
    }
  }
});
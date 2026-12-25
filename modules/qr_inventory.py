import hashlib
import io
import uuid
from datetime import datetime

import qrcode
import barcode
from barcode.writer import ImageWriter
from flask import (
    Blueprint, Response, flash, jsonify, redirect,
    render_template_string, request, session, url_for,
)

from core.db import get_db

bp = Blueprint("qr_inventory", __name__, url_prefix="/qr")


def make_sku_key(shop_id: int, name: str, size: str, color: str) -> str:
    clean = lambda s: (s or "").strip().lower()
    return f"{shop_id}|{clean(name)}|{clean(size)}|{clean(color)}"


def generate_unique_qr_token(shop_id: int, sku_key: str) -> str:
    """हर शॉप और हर वेरिएंट के लिए टोटली यूनिक QR टोकन बनाता है।"""
    raw = f"{sku_key}|{uuid.uuid4().hex[:8]}".encode("utf-8")
    digest = hashlib.sha256(raw).hexdigest()[:10].upper()
    return f"SH-{shop_id}-{digest}"


def ensure_item_qr_token(db, item_row):
    """अगर आइटम में qr_token नहीं है तो ऑटो-जनरेट करके डेटाबेस में सेव करता है।"""
    token = None
    try:
        token = item_row["qr_token"]
    except Exception:
        token = None

    if token:
        return token

    sku_key = make_sku_key(
        item_row["shop_id"],
        item_row["name"],
        item_row["size"],
        item_row["color"],
    )
    new_token = generate_unique_qr_token(item_row["shop_id"], sku_key)
    db.execute(
        "UPDATE items SET qr_token = ?, sku_key = ? WHERE id = ?",
        (new_token, sku_key, item_row["id"]),
    )
    db.commit()
    return new_token


@bp.route("/item/<int:item_id>.png")
def item_qr_png(item_id):
    """किसी भी प्रोडक्ट का PNG QR कोड जनरेट करके भेजता है।"""
    db = get_db()
    item = db.execute(
        "SELECT id, shop_id, name, size, color, qr_token FROM items WHERE id = ?",
        (item_id,),
    ).fetchone()
    if not item:
        return "Item not found", 404

    token = ensure_item_qr_token(db, item)
    resp = Response(_sv_render_code128_png(str(token)), mimetype="image/png")
    resp.headers["Cache-Control"] = "no-store"
    return resp


@bp.route("/print-labels")
def print_labels():
    return _sv_render_print_labels()


@bp.route("/scan")
def scan_page():
    """मोबाइल कैमरा से QR स्कैन करने या फ़ोटो खींचकर अपलोड करके सेल/डिडक्ट करने का पेज।"""
    if not session.get("shop_id"):
        flash("Please login as shop owner to scan inventory.", "warning")
        return redirect(url_for("owner.login"))

    html = """
    <!DOCTYPE html>
    <html lang="en">
    <head>
      <meta charset="utf-8">
      <meta name="viewport" content="width=device-width, initial-scale=1">
      <title>Scan &amp; Sell - Shop House</title>
      <script src="https://unpkg.com/html5-qrcode@2.3.8/html5-qrcode.min.js"></script>
      <style>
        body { font-family: system-ui, -apple-system, sans-serif; background: #f0f9ff; margin: 0; padding: 14px; color: #0f172a; }
        .wrap { max-width: 440px; margin: 0 auto; }
        .card { background: #fff; border-radius: 14px; padding: 16px; box-shadow: 0 4px 14px rgba(2,132,199,0.1); border: 1px solid #bae6fd; margin-bottom: 12px; text-align: center; }
        h2 { margin: 0 0 6px; color: #0369a1; font-size: 1.25rem; }
        p.sub { margin: 0 0 12px; font-size: 0.85rem; color: #475569; }
        #reader { width: 100%; border-radius: 10px; overflow: hidden; margin-bottom: 10px; }
        .upload-box { border: 2px dashed #0284c7; background: #f0f9ff; border-radius: 10px; padding: 14px; margin: 10px 0; }
        .upload-btn { display: inline-block; background: #0284c7; color: #fff; padding: 10px 16px; border-radius: 8px; font-weight: 700; cursor: pointer; font-size: 0.92rem; }
        #qrFileInput { display: none; }
        #result { margin-top: 12px; padding: 12px; border-radius: 8px; font-weight: 700; font-size: 0.9rem; display: none; }
        .ok { background: #dcfce7; color: #166534; border: 1px solid #86efac; }
        .sold { background: #fef3c7; color: #92400e; border: 1px solid #fcd34d; }
        .err { background: #fee2e2; color: #991b1b; border: 1px solid #fca5a5; }
        .nav-row { display: flex; gap: 8px; justify-content: center; flex-wrap: wrap; margin-top: 10px; }
        .link-btn { text-decoration: none; color: #0369a1; font-weight: 700; font-size: 0.85rem; background: #e0f2fe; padding: 7px 12px; border-radius: 8px; }
      </style>
    </head>
    <body>
      <div class="wrap">
        <div class="card">
          <h2>📷 Sell by Barcode Scan or Photo</h2>
          <p class="sub">प्रोडक्ट के QR की <b>फ़ोटो खींचकर अपलोड करें</b> या लाइव कैमरा से स्कैन करें—स्टॉक से 1 पीस अपने आप घट जाएगा।</p>

          <!-- Option 1: Take Photo / Upload Barcode Image -->
          <div class="upload-box">
            <label for="qrFileInput" class="upload-btn">📸 Take Photo / Upload Barcode</label>
            <input type="file" id="qrFileInput" accept="image/*">
            <div style="font-size:0.75rem;color:#64748b;margin-top:6px;">Phone camera opens directly or pick from gallery</div>
          </div>

          <div style="font-size:0.8rem;color:#64748b;margin:8px 0;font-weight:700;">— OR LIVE SCANNER —</div>

          <!-- Option 2: Live Camera Scanner -->
          <div id="reader"></div>

          <div id="result"></div>

          <div class="nav-row">
            <a href="/qr/print-labels" class="link-btn">🖨️ Print Barcode Labels</a>
            <a href="/dashboard" class="link-btn">← Dashboard</a>
          </div>
        </div>
      </div>

      <!-- SH_BARCODE_BOOST_START -->
<style>
  .sh-pos-root { margin: 12px 0; font-family: system-ui, -apple-system, Segoe UI, Roboto, sans-serif; color: #0f172a; text-align: left; }
  .sh-mode-bar { display: flex; gap: 8px; flex-wrap: wrap; justify-content: center; margin: 10px 0; }
  .sh-mode-btn { padding: 9px 15px; border-radius: 999px; border: 1.5px solid #93c5fd; background: #fff; color: #1e3a8a; font-weight: 800; font-size: .88rem; cursor: pointer; }
  .sh-mode-btn.active { background: #1e3a8a; color: #fff; border-color: #1e3a8a; }
  .sh-mode-btn.quick.active { background: #15803d; color: #fff; border-color: #15803d; }
  .sh-pos-card { background: #fff; border: 1.5px solid #bae6fd; border-radius: 12px; padding: 12px; margin-top: 12px; }
  .sh-pos-hdr { display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 8px; margin-bottom: 8px; }
  .sh-pos-title { font-size: 1rem; font-weight: 800; color: #1e3a8a; margin: 0; }
  .sh-row { display: flex; gap: 8px; flex-wrap: wrap; align-items: center; }
  .sh-inp { flex: 1; min-width: 150px; padding: 8px 10px; border: 1px solid #94a3b8; border-radius: 7px; font-size: .9rem; box-sizing: border-box; }
  .sh-btn { padding: 8px 12px; border: none; border-radius: 7px; font-weight: 700; font-size: .84rem; cursor: pointer; text-decoration: none; display: inline-flex; align-items: center; justify-content: center; }
  .sh-b { background: #1e3a8a; color: #fff; }
  .sh-s { background: #0284c7; color: #fff; }
  .sh-g { background: #15803d; color: #fff; }
  .sh-r { background: #dc2626; color: #fff; }
  .sh-l { background: #e2e8f0; color: #0f172a; }
  .sh-sm { padding: 5px 9px; font-size: .78rem; }
  .sh-cart-line { border: 1px solid #cbd5e1; border-radius: 9px; padding: 8px 10px; margin-bottom: 7px; background: #f8fafc; }
  .sh-pill { display: inline-block; padding: 2px 7px; border-radius: 999px; font-size: .72rem; font-weight: 800; background: #e0f2fe; color: #0369a1; margin-right: 4px; }
  .sh-low { background: #fef3c7; color: #92400e; }
  .sh-ok { background: #dcfce7; color: #166534; }
  .sh-pay-btn { padding: 6px 12px; border-radius: 7px; border: 1.5px solid #cbd5e1; background: #fff; font-size: .82rem; font-weight: 800; cursor: pointer; }
  .sh-pay-btn.active { background: #0284c7; color: #fff; border-color: #0284c7; }
  .sh-tot { background: #f0f9ff; border: 1px solid #bae6fd; border-radius: 9px; padding: 9px 11px; margin: 8px 0; }
  .sh-tr { display: flex; justify-content: space-between; align-items: center; font-size: .88rem; margin: 3px 0; }
  .sh-kpi-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(120px, 1fr)); gap: 8px; margin-bottom: 10px; }
  .sh-kpi { background: #f0f9ff; border: 1px solid #bae6fd; border-radius: 9px; padding: 8px 10px; }
  .sh-tbl-wrap { width: 100%; overflow-x: auto; border: 1px solid #e2e8f0; border-radius: 8px; }
  .sh-tbl { width: 100%; min-width: 540px; border-collapse: collapse; font-size: .84rem; }
  .sh-tbl th, .sh-tbl td { padding: 8px; border-bottom: 1px solid #e2e8f0; text-align: left; vertical-align: middle; }
  .sh-tbl th { background: #f0f9ff; color: #1e3a8a; font-size: .74rem; text-transform: uppercase; }
  .sh-mbg { display: none; position: fixed; inset: 0; background: rgba(15, 23, 42, .55); z-index: 9998; align-items: center; justify-content: center; padding: 14px; }
  .sh-mod { background: #fff; border-radius: 12px; max-width: 440px; width: 100%; max-height: 90vh; overflow-y: auto; padding: 16px; border: 2px solid #bae6fd; }
</style>
<script>
(function () {
  var RS = String.fromCharCode(8377);
  var NL = String.fromCharCode(10);
  var KEY = "sh_pos_cart_v1";
  window.__shCamLocked = false;
  window.__shSellBusy = false;
  window.__shPosMode = "pos";
  window.__shPayMode = "Cash";
  window.__shHistFilter = "today";
  window.__shCart = [];

  try {
    var sv = JSON.parse(localStorage.getItem(KEY) || "[]");
    if (Array.isArray(sv)) {
      window.__shCart = sv;
    }
  } catch (e) {
  }

  function save() {
    try {
      localStorage.setItem(KEY, JSON.stringify(window.__shCart));
    } catch (e) {
    }
  }

  function base() {
    var p = window.location.pathname || "/qr/scan";
    if (p.length > 1 && p.slice(-1) === "/") {
      p = p.slice(0, -1);
    }
    return p.slice(-5) === "/scan" ? p.slice(0, -5) : "/qr";
  }

  function rs(v) {
    var n = Number(v || 0);
    if (!isFinite(n)) {
      n = 0;
    }
    return RS + (Math.abs(n - Math.round(n)) < 0.005 ? String(Math.round(n)) : n.toFixed(2));
  }

  function el(t, cs, tx) {
    var e = document.createElement(t);
    if (cs) {
      e.className = cs;
    }
    if (tx !== undefined) {
      e.textContent = tx;
    }
    return e;
  }

  function beep(ok) {
    try {
      var AC = window.AudioContext || window.webkitAudioContext;
      if (!AC) {
        return;
      }
      var c = new AC();
      var o = c.createOscillator();
      var g = c.createGain();
      o.frequency.value = ok ? 880 : 260;
      g.gain.value = 0.07;
      o.connect(g);
      g.connect(c.destination);
      o.start();
      setTimeout(function () {
        o.stop();
        if (c.close) {
          c.close();
        }
      }, ok ? 110 : 210);
    } catch (e) {
    }
  }

  function setSt(m, k) {
    var b = document.getElementById("shScanStatusBar");
    if (!b) {
      return;
    }
    b.textContent = m;
    var styles = {
      ok: ["#dcfce7", "#166534", "#86efac"],
      err: ["#fee2e2", "#991b1b", "#fca5a5"],
      warn: ["#fef3c7", "#92400e", "#fcd34d"],
      busy: ["#dbeafe", "#1e3a8a", "#93c5fd"]
    };
    var mp = styles[k] || ["#f8fafc", "#334155", "#cbd5e1"];
    b.style.background = mp[0];
    b.style.color = mp[1];
    b.style.borderColor = mp[2];
  }

  function clrPick() {
    var w = document.getElementById("shSizePicker");
    if (!w) {
      return;
    }
    w.style.display = "none";
    while (w.firstChild) {
      w.removeChild(w.firstChild);
    }
  }

  function showPick(data, mode) {
    var w = document.getElementById("shSizePicker");
    if (!w || !data.variants) {
      return;
    }
    clrPick();
    w.style.display = "block";
    var hd = el("div", "", "Select exact size for " + (data.item_name || data.name || "product") + ":");
    hd.style.cssText = "font-weight:800;color:#92400e;margin-bottom:8px;";
    w.appendChild(hd);
    var row = el("div", "");
    row.style.cssText = "display:flex;gap:8px;flex-wrap:wrap;justify-content:center;";
    data.variants.forEach(function (v) {
      var q = Number(v.quantity || 0);
      var b = el("button", "", v.size_label + " (Qty: " + q + ")");
      b.type = "button";
      if (q > 0) {
        b.style.cssText = "padding:8px 13px;border:1.5px solid #15803d;border-radius:8px;background:#f0fdf4;color:#166534;font-weight:800;cursor:pointer;";
        b.addEventListener("click", function () {
          clrPick();
          if (mode === "pos") {
            addCart({
              item_id: Number(data.item_id),
              variant_id: Number(v.id),
              name: data.item_name || data.name,
              size_label: v.size_label,
              barcode_code: v.barcode_token,
              unit_price: Number(v.price !== undefined ? v.price : (data.price || 0)),
              stock_qty: q
            });
          } else {
            quickSell(v.barcode_token || "", "btn", v.id);
          }
        });
      } else {
        b.disabled = true;
        b.style.cssText = "padding:8px 13px;border:1px solid #cbd5e1;border-radius:8px;background:#f1f5f9;color:#94a3b8;font-weight:700;";
      }
      row.appendChild(b);
    });
    w.appendChild(row);
  }

  function addCart(o) {
    var st = Math.max(0, Number(o.stock_qty || 0));
    if (st <= 0) {
      setSt(o.name + " is Out of Stock (Qty: 0).", "err");
      beep(false);
      return;
    }
    var vid = (o.variant_id === null || o.variant_id === undefined) ? null : Number(o.variant_id);
    var ix = -1;
    for (var i = 0; i < window.__shCart.length; i++) {
      var c = window.__shCart[i];
      var cv = (c.variant_id === null || c.variant_id === undefined) ? null : Number(c.variant_id);
      if (Number(c.item_id) === Number(o.item_id) && cv === vid) {
        ix = i;
        break;
      }
    }
    if (ix >= 0) {
      window.__shCart[ix].stock_qty = st;
      if (window.__shCart[ix].qty + 1 > st) {
        setSt("Max stock (" + st + ") already in bill.", "warn");
        beep(false);
        return;
      }
      window.__shCart[ix].qty += 1;
    } else {
      window.__shCart.push({
        item_id: Number(o.item_id),
        variant_id: vid,
        name: String(o.name || "Product"),
        size_label: String(o.size_label || ""),
        barcode_code: String(o.barcode_code || ""),
        unit_price: Math.max(0, Number(o.unit_price || 0)),
        stock_qty: st,
        qty: 1
      });
    }
    save();
    renderCart();
    setSt("Added: " + o.name + (o.size_label ? " [" + o.size_label + "]" : "") + " (" + rs(o.unit_price) + ")" + (st <= 3 ? " - LOW STOCK: " + st : ""), st <= 3 ? "warn" : "ok");
    beep(true);
  }

  async function posLookup(raw, src) {
    var code = String(raw || "").trim();
    if (!code) {
      return;
    }
    if (src === "camera") {
      if (window.__shCamLocked) {
        return;
      }
      window.__shCamLocked = true;
      setTimeout(function () {
        window.__shCamLocked = false;
      }, 2200);
    }
    clrPick();
    setSt("Looking up '" + code + "'...", "busy");
    try {
      var r = await fetch(base() + "/api/pos/lookup?code=" + encodeURIComponent(code), { credentials: "same-origin" });
      var d = {};
      try {
        d = await r.json();
      } catch (je) {
        d = {};
      }
      if (d.needs_size) {
        setSt(d.message, "warn");
        showPick(d, "pos");
        beep(false);
        return;
      }
      if (r.ok && d.ok) {
        addCart({
          item_id: d.item_id,
          variant_id: d.variant_id,
          name: d.name,
          size_label: d.size_label,
          barcode_code: d.barcode_code,
          unit_price: d.price,
          stock_qty: d.stock_qty
        });
      } else {
        setSt(d.message || "Product not found.", "err");
        beep(false);
      }
    } catch (e) {
      setSt("Network error.", "err");
    }
  }

  async function quickSell(raw, src, vid) {
    var code = String(raw || "").trim();
    if (!vid && !code) {
      return;
    }
    if (src === "camera") {
      if (window.__shCamLocked) {
        return;
      }
      window.__shCamLocked = true;
      setTimeout(function () {
        window.__shCamLocked = false;
      }, 2500);
    }
    if (window.__shSellBusy) {
      return;
    }
    window.__shSellBusy = true;
    clrPick();
    setSt("Updating stock...", "busy");
    var body = vid
      ? { variant_id: vid, code: code, payment_mode: window.__shPayMode }
      : { token: code, code: code, barcode: code, serial: code, payment_mode: window.__shPayMode };
    try {
      var r = await fetch(base() + "/api/sell", {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body)
      });
      var d = {};
      try {
        d = await r.json();
      } catch (je) {
        d = {};
      }
      if (r.ok && d.ok) {
        setSt(d.message + (d.new_qty > 0 && d.new_qty <= 3 ? " | LOW STOCK" : ""), d.new_qty <= 3 ? "warn" : "ok");
        beep(true);
        loadHist(false);
      } else if (d.needs_size) {
        setSt(d.message, "warn");
        showPick(d, "quick");
        beep(false);
      } else {
        setSt(d.message || "Error updating stock.", "err");
        beep(false);
      }
    } catch (e) {
      setSt("Network error.", "err");
    } finally {
      window.__shSellBusy = false;
    }
  }

  function routeCode(raw, src) {
    if (window.__shPosMode === "pos") {
      posLookup(raw, src);
    } else {
      quickSell(raw, src, null);
    }
  }

  window.__shWrapScan = function () {
    return function (t) {
      routeCode(t, "camera");
    };
  };

  window.__shGetFormats = function () {
    if (typeof Html5QrcodeSupportedFormats === "undefined") {
      return [];
    }
    var F = Html5QrcodeSupportedFormats;
    return [F.CODE_128, F.CODE_39, F.CODE_93, F.EAN_13, F.EAN_8, F.UPC_A, F.QR_CODE].filter(function (x) { return x !== undefined; });
  };

  window.__shMakeScanner = function (id) {
    var cfg = {
      fps: 15,
      qrbox: { width: 290, height: 130 },
      aspectRatio: 1.777778,
      disableFlip: false,
      rememberLastUsedCamera: true,
      videoConstraints: { facingMode: "environment", width: { ideal: 1280 }, height: { ideal: 720 } },
      experimentalFeatures: { useBarCodeDetectorIfSupported: true }
    };
    var fm = window.__shGetFormats();
    if (fm.length) {
      cfg.formatsToSupport = fm;
    }
    return new Html5QrcodeScanner(id, cfg, false);
  };

  async function fbDecode(file) {
    if (typeof window.BarcodeDetector !== "undefined") {
      try {
        var bm = await window.createImageBitmap(file);
        var w = ["code_128", "code_39", "code_93", "ean_13", "ean_8", "upc_a", "qr_code"];
        var av = window.BarcodeDetector.getSupportedFormats
          ? await window.BarcodeDetector.getSupportedFormats()
          : w;
        var fm = w.filter(function (x) {
          return av.indexOf(x) >= 0;
        });
        if (fm.length) {
          var fd = await new window.BarcodeDetector({ formats: fm }).detect(bm);
          if (bm.close) {
            bm.close();
          }
          if (fd.length && fd[0].rawValue) {
            return String(fd[0].rawValue).trim();
          }
        } else if (bm.close) {
          bm.close();
        }
      } catch (e) {
      }
    }
    if (typeof Html5Qrcode !== "undefined") {
      var tid = "shFbT";
      if (!document.getElementById(tid)) {
        var d = el("div", "");
        d.id = tid;
        d.style.display = "none";
        document.body.appendChild(d);
      }
      var sc = null;
      try {
        sc = new Html5Qrcode(tid, { formatsToSupport: window.__shGetFormats() });
        var t = await sc.scanFile(file, false);
        if (t) {
          return String(t).trim();
        }
      } catch (e) {
      } finally {
        if (sc) {
          try {
            await sc.clear();
          } catch (ce) {
          }
        }
      }
    }
    return null;
  }

  async function onFile(file) {
    clrPick();
    setSt("Reading barcode from photo...", "busy");
    var quick = await fbDecode(file);
    if (quick) { routeCode(quick, "upload"); return; }
    try {
      var fd = new FormData();
      fd.append("image", file, file.name || "bc.png");
      var r = await fetch(base() + "/api/decode-barcode", {
        method: "POST",
        credentials: "same-origin",
        body: fd
      });
      var d = {};
      try {
        d = await r.json();
      } catch (je) {
        d = {};
      }
      if (d.crop_preview) {
        var cw = document.getElementById("shCropWrap");
        var ci = document.getElementById("shCropPreview");
        if (cw && ci) {
          ci.src = d.crop_preview;
          cw.style.display = "block";
        }
      }
      if (r.ok && d.ok && d.code) {
        routeCode(d.code, "upload");
        return;
      }
    } catch (e) {
    }
    var fb = await fbDecode(file);
    if (fb) {
      routeCode(fb, "upload");
      return;
    }
    setSt("Could not read barcode clearly. Crop closer or enter/search code below.", "err");
    beep(false);
  }

  document.addEventListener("change", function (ev) {
    var t = ev.target;
    if (!t || t.tagName !== "INPUT" || t.type !== "file" || !t.files || !t.files.length) {
      return;
    }
    var f = t.files[0];
    if (f.type && f.type.indexOf("image/") !== 0) {
      return;
    }
    ev.preventDefault();
    ev.stopImmediatePropagation();
    t.value = "";
    onFile(f);
  }, true);

  function tots() {
    var sub = 0;
    var qty = 0;
    window.__shCart.forEach(function (c) {
      sub += Number(c.qty || 0) * Number(c.unit_price || 0);
      qty += Number(c.qty || 0);
    });
    var di = document.getElementById("shDiscInp");
    var d = Math.max(0, Number((di ? di.value : 0) || 0));
    if (!isFinite(d)) {
      d = 0;
    }
    return {
      sub: sub,
      disc: d,
      grand: Math.max(0, sub - d),
      qty: qty,
      over: d > sub
    };
  }

  function updTot() {
    var t = tots();
    var s = document.getElementById("shSubVal");
    var g = document.getElementById("shGrandVal");
    var c = document.getElementById("shCartCount");
    if (s) {
      s.textContent = rs(t.sub);
    }
    if (g) {
      g.textContent = rs(t.grand);
    }
    if (c) {
      c.textContent = String(t.qty);
    }
  }

  function renderCart() {
    var lst = document.getElementById("shCartList");
    var emp = document.getElementById("shCartEmpty");
    var cb = document.getElementById("shChkBtn");
    if (!lst) {
      return;
    }
    while (lst.firstChild) {
      lst.removeChild(lst.firstChild);
    }
    if (!window.__shCart.length) {
      if (emp) {
        emp.style.display = "block";
      }
      if (cb) {
        cb.disabled = true;
      }
      updTot();
      return;
    }
    if (emp) {
      emp.style.display = "none";
    }
    if (cb) {
      cb.disabled = false;
    }
    window.__shCart.forEach(function (c, i) {
      var box = el("div", "sh-cart-line");
      var top = el("div", "sh-row");
      top.style.justifyContent = "space-between";
      var lf = el("div", "");
      var nm = el("div", "", c.name);
      nm.style.fontWeight = "800";
      lf.appendChild(nm);
      var bd = el("div", "");
      if (c.size_label) {
        bd.appendChild(el("span", "sh-pill", "Size: " + c.size_label));
      }
      bd.appendChild(el("span", "sh-pill " + (c.stock_qty <= 3 ? "sh-low" : "sh-ok"), "Stock: " + c.stock_qty));
      lf.appendChild(bd);
      var rm = el("button", "sh-btn sh-r sh-sm", "Remove");
      rm.type = "button";
      rm.addEventListener("click", function () {
        window.__shCart.splice(i, 1);
        save();
        renderCart();
      });
      top.appendChild(lf);
      top.appendChild(rm);

      var bot = el("div", "sh-row");
      bot.style.cssText = "justify-content:space-between;margin-top:6px;";
      var qc = el("div", "sh-row");
      var m = el("button", "sh-btn sh-l sh-sm", "-");
      var pl = el("button", "sh-btn sh-s sh-sm", "+");
      m.type = "button";
      pl.type = "button";
      m.addEventListener("click", function () {
        if (c.qty > 1) {
          c.qty -= 1;
        } else {
          window.__shCart.splice(i, 1);
        }
        save();
        renderCart();
      });
      pl.addEventListener("click", function () {
        if (c.qty + 1 > c.stock_qty) {
          setSt("Only " + c.stock_qty + " in stock.", "warn");
          return;
        }
        c.qty += 1;
        save();
        renderCart();
      });
      qc.appendChild(m);
      qc.appendChild(el("strong", "", String(c.qty)));
      qc.appendChild(pl);

      var pw = el("div", "sh-row");
      var pi = el("input", "");
      pi.type = "number";
      pi.min = "0";
      pi.value = String(c.unit_price);
      pi.style.cssText = "width:72px;padding:4px 6px;border:1px solid #94a3b8;border-radius:6px;font-weight:700;";
      var lt = el("strong", "", rs(c.qty * c.unit_price));
      lt.style.color = "#15803d";
      pi.addEventListener("input", function () {
        c.unit_price = Math.max(0, Number(pi.value || 0));
        lt.textContent = rs(c.qty * c.unit_price);
        save();
        updTot();
      });
      pw.appendChild(el("span", "", RS));
      pw.appendChild(pi);
      pw.appendChild(lt);

      bot.appendChild(qc);
      bot.appendChild(pw);
      box.appendChild(top);
      box.appendChild(bot);
      lst.appendChild(box);
    });
    updTot();
  }

  function showRcpt(bill, lines, alerts) {
    var bg = document.getElementById("shRcptBg");
    var b = document.getElementById("shRcptBody");
    if (!bg || !b) {
      return;
    }
    while (b.firstChild) {
      b.removeChild(b.firstChild);
    }
    var hd = el("div", "");
    hd.style.cssText = "text-align:center;border-bottom:1.5px dashed #94a3b8;padding-bottom:8px;margin-bottom:8px;";
    var sn = el("div", "", bill.shop_name || "Shop House");
    sn.style.cssText = "font-size:1.1rem;font-weight:800;color:#1e3a8a;";
    hd.appendChild(sn);
    var bm = el("div", "", "Bill: " + bill.bill_no + " | " + (bill.created_display || bill.created_at));
    bm.style.fontSize = ".8rem";
    hd.appendChild(bm);
    var cm = el("div", "", (bill.customer_name || "Walk-in") + " | " + bill.payment_mode);
    cm.style.fontSize = ".8rem";
    hd.appendChild(cm);
    b.appendChild(hd);

    (lines || []).forEach(function (ln) {
      var r = el("div", "sh-tr");
      r.appendChild(el("span", "", ln.item_name + (ln.size_label ? " (" + ln.size_label + ")" : "") + " x" + ln.qty));
      r.appendChild(el("strong", "", rs(ln.line_total)));
      b.appendChild(r);
    });

    var gt = el("div", "sh-tr");
    gt.style.cssText = "border-top:1.5px dashed #94a3b8;margin-top:8px;padding-top:8px;font-size:1.1rem;font-weight:800;color:#15803d;";
    gt.appendChild(el("span", "", "Grand Total"));
    gt.appendChild(el("span", "", rs(bill.grand_total)));
    b.appendChild(gt);

    if (alerts && alerts.length) {
      var al = el("div", "", "Low Stock: " + alerts.join(" | "));
      al.style.cssText = "margin-top:8px;padding:7px;border-radius:7px;background:#fef3c7;color:#92400e;font-size:.8rem;font-weight:700;";
      b.appendChild(al);
    }

    document.getElementById("shRcptPr").href = base() + "/pos/receipt/" + encodeURIComponent(bill.bill_no);
    var msg = (bill.shop_name || "Shop House") + " Bill: " + bill.bill_no + NL + "Total (" + bill.payment_mode + "): " + rs(bill.grand_total);
    var ph = String(bill.customer_phone || "").split("").filter(function (c) {
      return c >= "0" && c <= "9";
    }).join("");
    if (ph.length === 10) {
      ph = "91" + ph;
    }
    document.getElementById("shRcptWa").href = ph
      ? "https://wa.me/" + ph + "?text=" + encodeURIComponent(msg)
      : "https://wa.me/?text=" + encodeURIComponent(msg);
    bg.style.display = "flex";
  }

  async function checkout() {
    var t = tots();
    if (!window.__shCart.length || t.over) {
      setSt(t.over ? "Discount exceeds subtotal." : "Cart is empty.", "err");
      return;
    }
    if (window.__shSellBusy) {
      return;
    }
    window.__shSellBusy = true;
    var cb = document.getElementById("shChkBtn");
    if (cb) {
      cb.disabled = true;
      cb.textContent = "Saving Bill...";
    }
    var cnEl = document.getElementById("shCustName");
    var cpEl = document.getElementById("shCustPhone");
    var diEl = document.getElementById("shDiscInp");
    try {
      var res = await fetch(base() + "/api/pos/checkout", {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          items: window.__shCart.map(function (c) {
            return {
              item_id: c.item_id,
              variant_id: c.variant_id,
              qty: c.qty,
              unit_price: c.unit_price
            };
          }),
          customer_name: cnEl ? cnEl.value : "",
          customer_phone: cpEl ? cpEl.value : "",
          payment_mode: window.__shPayMode,
          discount: t.disc
        })
      });
      var d = {};
      try {
        d = await res.json();
      } catch (je) {
        d = {};
      }
      if (res.ok && d.ok) {
        window.__shCart = [];
        save();
        if (diEl) {
          diEl.value = "0";
        }
        if (cnEl) {
          cnEl.value = "";
        }
        if (cpEl) {
          cpEl.value = "";
        }
        renderCart();
        setSt("Bill " + d.bill.bill_no + " saved! Total: " + rs(d.bill.grand_total), "ok");
        beep(true);
        showRcpt(d.bill, d.lines, d.low_stock_alerts);
        loadHist(false);
      } else {
        setSt(d.message || "Could not complete bill.", "err");
        beep(false);
      }
    } catch (e) {
      setSt("Network error completing bill.", "err");
    } finally {
      window.__shSellBusy = false;
      if (cb) {
        cb.disabled = !window.__shCart.length;
        cb.textContent = "Complete Bill & Deduct Stock";
      }
    }
  }

  async function loadHist(busy) {
    var tb = document.getElementById("shHistBody");
    if (!tb) {
      return;
    }
    var hu = document.getElementById("shHistUpd");
    if (busy && hu) {
      hu.textContent = "Refreshing...";
    }
    try {
      var r = await fetch(base() + "/api/sales/history?date=" + encodeURIComponent(window.__shHistFilter) + "&limit=60", { credentials: "same-origin" });
      var d = await r.json();
      if (!r.ok || !d.ok) {
        return;
      }
      var sm = d.summary || {};
      document.getElementById("shKpiRev").textContent = rs(sm.today_revenue || 0);
      document.getElementById("shKpiQty").textContent = String(sm.today_units || 0);
      document.getElementById("shKpiBills").textContent = String(sm.today_bills || 0);
      document.getElementById("shKpiPay").textContent = rs(sm.cash_total || 0) + " / " + rs(sm.upi_total || 0);
      document.getElementById("shCsvBtn").href = base() + "/api/sales/export.csv?date=" + encodeURIComponent(window.__shHistFilter);
      while (tb.firstChild) {
        tb.removeChild(tb.firstChild);
      }
      var rows = d.sales || [];
      document.getElementById("shHistEmp").style.display = rows.length ? "none" : "block";
      rows.forEach(function (x) {
        var tr = el("tr", "");
        var td0 = el("td", "");
        var tEl = el("div", "", x.time_display);
        tEl.style.fontWeight = "800";
        td0.appendChild(tEl);
        var dEl = el("div", "", x.date_display);
        dEl.style.fontSize = ".72rem";
        td0.appendChild(dEl);

        var td1 = el("td", "");
        var pEl = el("div", "", x.item_name);
        pEl.style.fontWeight = "700";
        td1.appendChild(pEl);
        if (x.size_label) {
          td1.appendChild(el("span", "sh-pill", x.size_label));
        }

        var td2 = el("td", "", String(x.qty));
        td2.style.fontWeight = "800";
        var td3 = el("td", "", rs(x.unit_price));
        var td4 = el("td", "", rs(x.line_total));
        td4.style.cssText = "font-weight:800;color:#15803d;";

        var td5 = el("td", "");
        var mEl = el("div", "", (x.sale_type === "POS" ? "POS" : "Quick") + " - " + x.payment_mode);
        mEl.style.fontSize = ".76rem";
        td5.appendChild(mEl);
        if (x.bill_no) {
          var rb = el("button", "sh-btn sh-l sh-sm", x.bill_no);
          rb.type = "button";
          rb.addEventListener("click", function () {
            fetch(base() + "/api/pos/bill/" + encodeURIComponent(x.bill_no), { credentials: "same-origin" })
              .then(function (q) {
                return q.json();
              })
              .then(function (j) {
                if (j.ok) {
                  showRcpt(j.bill, j.lines, []);
                }
              });
          });
          td5.appendChild(rb);
        }

        tr.appendChild(td0);
        tr.appendChild(td1);
        tr.appendChild(td2);
        tr.appendChild(td3);
        tr.appendChild(td4);
        tr.appendChild(td5);
        tb.appendChild(tr);
      });
      var n = new Date();
      if (hu) {
        hu.textContent = "Live - " + String(n.getHours()).padStart(2, "0") + ":" + String(n.getMinutes()).padStart(2, "0") + ":" + String(n.getSeconds()).padStart(2, "0");
      }
    } catch (e) {
    }
  }

  async function runSearch() {
    var qi = document.getElementById("shPosQ");
    var q = qi ? qi.value : "";
    var bx = document.getElementById("shPosQRes");
    if (!bx) {
      return;
    }
    while (bx.firstChild) {
      bx.removeChild(bx.firstChild);
    }
    if (!q.trim()) {
      return;
    }
    var r = await fetch(base() + "/api/pos/items?q=" + encodeURIComponent(q.trim()), { credentials: "same-origin" });
    var d = await r.json();
    (d.items || []).forEach(function (it) {
      var rw = el("div", "sh-row");
      rw.style.cssText = "justify-content:space-between;padding:6px 9px;border:1px solid #e2e8f0;border-radius:7px;background:#f8fafc;margin-top:4px;";
      var inf = el("div", "");
      inf.appendChild(el("strong", "", it.name + (it.size_label ? " [" + it.size_label + "]" : "")));
      var sub = el("div", "", rs(it.price) + " | Qty: " + it.stock_qty);
      sub.style.fontSize = ".76rem";
      inf.appendChild(sub);
      var ab = el("button", "sh-btn sh-sm " + (it.stock_qty > 0 ? "sh-g" : "sh-l"), it.stock_qty > 0 ? (window.__shPosMode === "pos" ? "+ Bill" : "-1 Sell") : "Out");
      ab.type = "button";
      ab.disabled = it.stock_qty <= 0;
      ab.addEventListener("click", function () {
        if (window.__shPosMode === "pos") {
          addCart({
            item_id: it.item_id,
            variant_id: it.variant_id,
            name: it.name,
            size_label: it.size_label,
            barcode_code: it.barcode_code,
            unit_price: it.price,
            stock_qty: it.stock_qty
          });
        } else {
          quickSell(it.barcode_code || String(it.item_id), "srch", it.variant_id);
        }
      });
      rw.appendChild(inf);
      rw.appendChild(ab);
      bx.appendChild(rw);
    });
  }

  function setMode(m) {
    window.__shPosMode = m;
    document.getElementById("shMPos").classList.toggle("active", m === "pos");
    document.getElementById("shMQ").classList.toggle("active", m === "quick");
    document.getElementById("shManBtn").textContent = m === "pos" ? "+ Add to Bill" : "Sell 1 Item";
    setSt(m === "pos" ? "POS Bill Mode - Scan barcode, upload photo, or search to add items." : "Quick Sell Mode - Each scan deducts 1 stock and logs immediately.", "idle");
  }

  function mount() {
    var r = document.getElementById("reader");
    if (!r || document.getElementById("shPosRoot")) {
      return;
    }

    var nav = el("div", "sh-row");
    nav.style.cssText = "justify-content:center;margin:8px 0;";
    [["/sizes", "Manage Sizes", "#1e3a8a"], ["/print-labels", "Print Barcodes", "#0284c7"], ["/dashboard", "Dashboard", "#475569"]].forEach(function (x) {
      var a = el("a", "sh-btn", x[1]);
      a.href = (x[0] === "/dashboard" ? "" : base()) + x[0];
      a.style.cssText = "background:" + x[2] + ";color:#fff;";
      nav.appendChild(a);
    });
    r.parentNode.insertBefore(nav, r);

    var mb = el("div", "sh-mode-bar");
    var bp = el("button", "sh-mode-btn active", "POS Bill Mode (Cart)");
    var bq = el("button", "sh-mode-btn quick", "Quick Sell (-1 Instant)");
    bp.id = "shMPos";
    bq.id = "shMQ";
    bp.type = "button";
    bq.type = "button";
    bp.addEventListener("click", function () {
      setMode("pos");
    });
    bq.addEventListener("click", function () {
      setMode("quick");
    });
    mb.appendChild(bp);
    mb.appendChild(bq);
    r.parentNode.insertBefore(mb, r);

    var sb = el("div", "");
    sb.id = "shScanStatusBar";
    sb.style.cssText = "margin:8px 0;padding:10px;border:1px solid #cbd5e1;border-radius:8px;background:#f8fafc;font-weight:700;text-align:center;";
    r.parentNode.insertBefore(sb, r);

    var sp = el("div", "");
    sp.id = "shSizePicker";
    sp.style.cssText = "display:none;margin:8px 0;padding:10px;border:1.5px solid #f59e0b;border-radius:10px;background:#fffbeb;text-align:center;";
    r.parentNode.insertBefore(sp, r);

    var cw = el("div", "");
    cw.id = "shCropWrap";
    cw.style.cssText = "display:none;margin:8px 0;padding:8px;border:1px dashed #94a3b8;border-radius:8px;text-align:center;";
    var ci = el("img", "");
    ci.id = "shCropPreview";
    ci.style.cssText = "max-width:100%;max-height:100px;";
    cw.appendChild(ci);
    r.parentNode.insertBefore(cw, r);

    var root = el("div", "sh-pos-root");
    root.id = "shPosRoot";

    var mc = el("div", "sh-pos-card");
    var mr = el("div", "sh-row");
    var mi = el("input", "sh-inp");
    mi.placeholder = "Barcode (KK1-5-M), shorthand (5-M), or ID (5)";
    var mbt = el("button", "sh-btn sh-s", "+ Add to Bill");
    mbt.id = "shManBtn";
    mbt.type = "button";
    mbt.addEventListener("click", function () {
      var v = mi.value.trim();
      if (v) {
        mi.value = "";
        routeCode(v, "manual");
      }
    });
    mi.addEventListener("keydown", function (e) {
      if (e.key === "Enter") {
        e.preventDefault();
        mbt.click();
      }
    });
    mr.appendChild(mi);
    mr.appendChild(mbt);
    mc.appendChild(mr);

    var sq = el("input", "sh-inp");
    sq.id = "shPosQ";
    sq.type = "search";
    sq.placeholder = "Search product name or size...";
    sq.style.cssText = "width:100%;margin-top:8px;";
    var tm = null;
    sq.addEventListener("input", function () {
      clearTimeout(tm);
      tm = setTimeout(runSearch, 250);
    });
    mc.appendChild(sq);
    var sqr = el("div", "");
    sqr.id = "shPosQRes";
    mc.appendChild(sqr);
    root.appendChild(mc);

    var cc = el("div", "sh-pos-card");
    var ch = el("div", "sh-pos-hdr");
    var ct = el("h3", "sh-pos-title", "POS Bill (");
    var cnt = el("span", "", "0");
    cnt.id = "shCartCount";
    ct.appendChild(cnt);
    ct.appendChild(document.createTextNode(" pcs)"));
    var clb = el("button", "sh-btn sh-l sh-sm", "Clear");
    clb.type = "button";
    clb.addEventListener("click", function () {
      window.__shCart = [];
      save();
      renderCart();
    });
    ch.appendChild(ct);
    ch.appendChild(clb);
    cc.appendChild(ch);

    var ce = el("div", "", "Bill is empty. Scan a barcode or search above.");
    ce.id = "shCartEmpty";
    ce.style.cssText = "padding:12px;text-align:center;color:#64748b;background:#f8fafc;border:1px dashed #cbd5e1;border-radius:8px;";
    cc.appendChild(ce);
    var cl = el("div", "");
    cl.id = "shCartList";
    cc.appendChild(cl);

    var cu = el("div", "sh-row");
    cu.style.marginTop = "8px";
    var cn = el("input", "sh-inp");
    cn.id = "shCustName";
    cn.placeholder = "Customer Name (optional)";
    var cp = el("input", "sh-inp");
    cp.id = "shCustPhone";
    cp.placeholder = "Mobile (for WhatsApp)";
    cu.appendChild(cn);
    cu.appendChild(cp);
    cc.appendChild(cu);

    var pr = el("div", "sh-row");
    pr.style.margin = "8px 0";
    ["Cash", "UPI", "Card"].forEach(function (pm) {
      var b = el("button", "sh-pay-btn" + (pm === "Cash" ? " active" : ""), pm);
      b.type = "button";
      b.addEventListener("click", function () {
        window.__shPayMode = pm;
        pr.querySelectorAll("button").forEach(function (x) {
          x.classList.remove("active");
        });
        b.classList.add("active");
      });
      pr.appendChild(b);
    });
    cc.appendChild(pr);

    var tb = el("div", "sh-tot");
    var r1 = el("div", "sh-tr");
    var sv = el("strong", "", rs(0));
    sv.id = "shSubVal";
    r1.appendChild(el("span", "", "Subtotal"));
    r1.appendChild(sv);

    var r2 = el("div", "sh-tr");
    var di = el("input", "");
    di.id = "shDiscInp";
    di.type = "number";
    di.min = "0";
    di.value = "0";
    di.style.cssText = "width:90px;padding:4px;border:1px solid #94a3b8;border-radius:6px;text-align:right;font-weight:700;";
    di.addEventListener("input", updTot);
    r2.appendChild(el("span", "", "Discount (" + RS + ")"));
    r2.appendChild(di);

    var r3 = el("div", "sh-tr");
    var gv = el("span", "", rs(0));
    gv.id = "shGrandVal";
    r3.style.cssText = "font-size:1.12rem;font-weight:800;color:#15803d;border-top:1px solid #bae6fd;padding-top:6px;";
    r3.appendChild(el("span", "", "Grand Total"));
    r3.appendChild(gv);

    tb.appendChild(r1);
    tb.appendChild(r2);
    tb.appendChild(r3);
    cc.appendChild(tb);

    var chkb = el("button", "sh-btn sh-g", "Complete Bill & Deduct Stock");
    chkb.id = "shChkBtn";
    chkb.type = "button";
    chkb.style.cssText = "width:100%;padding:12px;font-size:1rem;font-weight:800;";
    chkb.addEventListener("click", checkout);
    cc.appendChild(chkb);
    root.appendChild(cc);

    var hc = el("div", "sh-pos-card");
    var hh = el("div", "sh-pos-hdr");
    var hl = el("div", "");
    hl.appendChild(el("h3", "sh-pos-title", "Live Transaction History"));
    var hu = el("div", "", "Loading...");
    hu.id = "shHistUpd";
    hu.style.cssText = "font-size:.76rem;color:#475569;";
    hl.appendChild(hu);

    var hb = el("div", "sh-row");
    function mkF(m, l) {
      var b = el("button", "sh-btn sh-sm " + (m === "today" ? "sh-b" : "sh-l"), l);
      b.type = "button";
      b.dataset.hf = m;
      b.addEventListener("click", function () {
        window.__shHistFilter = m;
        hb.querySelectorAll("[data-hf]").forEach(function (x) {
          x.className = "sh-btn sh-sm " + (x.dataset.hf === m ? "sh-b" : "sh-l");
        });
        loadHist(true);
      });
      return b;
    }
    hb.appendChild(mkF("today", "Today"));
    hb.appendChild(mkF("all", "All"));
    var rf = el("button", "sh-btn sh-s sh-sm", "Refresh");
    rf.type = "button";
    rf.addEventListener("click", function () {
      loadHist(true);
    });
    hb.appendChild(rf);
    var ex = el("a", "sh-btn sh-l sh-sm", "Export CSV");
    ex.id = "shCsvBtn";
    ex.href = base() + "/api/sales/export.csv?date=today";
    hb.appendChild(ex);
    hh.appendChild(hl);
    hh.appendChild(hb);
    hc.appendChild(hh);

    var kg = el("div", "sh-kpi-grid");
    [["shKpiRev", "Today Sales"], ["shKpiQty", "Qty Sold"], ["shKpiBills", "Bills / Sales"], ["shKpiPay", "Cash / UPI"]].forEach(function (k) {
      var bx = el("div", "sh-kpi");
      var kl = el("div", "", k[1]);
      kl.style.cssText = "font-size:.72rem;font-weight:700;color:#475569;text-transform:uppercase;";
      bx.appendChild(kl);
      var v = el("div", "", "-");
      v.id = k[0];
      v.style.cssText = "font-size:1.05rem;font-weight:800;color:#1e3a8a;";
      bx.appendChild(v);
      kg.appendChild(bx);
    });
    hc.appendChild(kg);

    var tw = el("div", "sh-tbl-wrap");
    var tbl = el("table", "sh-tbl");
    var th = el("thead", "");
    var htr = el("tr", "");
    ["Time", "Product Name", "Qty", "Price", "Total", "Bill / Mode"].forEach(function (x) {
      htr.appendChild(el("th", "", x));
    });
    th.appendChild(htr);
    var tbd = el("tbody", "");
    tbd.id = "shHistBody";
    tbl.appendChild(th);
    tbl.appendChild(tbd);
    tw.appendChild(tbl);
    hc.appendChild(tw);

    var he = el("div", "", "No sales recorded yet.");
    he.id = "shHistEmp";
    he.style.cssText = "display:none;padding:12px;text-align:center;color:#64748b;";
    hc.appendChild(he);
    root.appendChild(hc);

    var mbg = el("div", "sh-mbg");
    mbg.id = "shRcptBg";
    mbg.addEventListener("click", function (e) {
      if (e.target === mbg) {
        mbg.style.display = "none";
      }
    });
    var md = el("div", "sh-mod");
    var mbd = el("div", "");
    mbd.id = "shRcptBody";
    var ma = el("div", "sh-row");
    ma.style.cssText = "justify-content:center;margin-top:12px;";
    var pa = el("a", "sh-btn sh-b", "Print Receipt");
    pa.id = "shRcptPr";
    pa.target = "_blank";
    var wa = el("a", "sh-btn sh-g", "WhatsApp Bill");
    wa.id = "shRcptWa";
    wa.target = "_blank";
    var cls = el("button", "sh-btn sh-l", "Close");
    cls.type = "button";
    cls.addEventListener("click", function () {
      mbg.style.display = "none";
    });
    ma.appendChild(pa);
    ma.appendChild(wa);
    ma.appendChild(cls);
    md.appendChild(mbd);
    md.appendChild(ma);
    mbg.appendChild(md);
    document.body.appendChild(mbg);

    if (r.nextSibling) {
      r.parentNode.insertBefore(root, r.nextSibling);
    } else {
      r.parentNode.appendChild(root);
    }

    setMode("pos");
    renderCart();
    loadHist(false);
    setInterval(function () {
      if (document.visibilityState === "visible") {
        loadHist(false);
      }
    }, 15000);
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", mount);
  } else {
    mount();
  }
})();
</script>
<!-- SH_BARCODE_BOOST_END -->
<script>
(function () {
  var handle = window.__shWrapScan(), last = "", seen = 0;
  var cam = new Html5Qrcode("reader", { formatsToSupport: window.__shGetFormats(),
    experimentalFeatures: { useBarCodeDetectorIfSupported: true }, verbose: false });
  cam.start({ facingMode: "environment" },
    { fps: 15, qrbox: function (w, h) { var x = Math.floor(Math.min(w, h) * 0.8); return { width: x, height: x }; } },
    function (code) {
      var now = Date.now(), same = code === last && now - seen < 2000;
      last = code; seen = now;
      if (same) return;
      if (navigator.vibrate) navigator.vibrate(80);
      handle(code);
    }
  ).catch(function () {
    document.getElementById("reader").textContent = "Camera not opened. Allow camera permission (needs https or localhost).";
  });
})();
</script>
    </body>
    </html>
    """
    return render_template_string(html)


@bp.route("/api/sell", methods=["POST"])
def api_sell():
    return _pos_execute_sell_with_log()

# SH_SIZE_VARIANTS_START
import io as _sv_io
import re as _sv_re
from datetime import datetime as _sv_dt

import barcode as _sv_barcode
from barcode.writer import ImageWriter as _sv_ImageWriter
from flask import (
    Response as _sv_Response,
    flash as _sv_flash,
    get_flashed_messages as _sv_get_flashed,
    jsonify as _sv_jsonify,
    redirect as _sv_redirect,
    render_template_string as _sv_rts,
    request as _sv_req,
    session as _sv_session,
)
from PIL import Image as _sv_Image, ImageDraw as _sv_ImageDraw, ImageFont as _sv_ImageFont

_SV_SCHEMA_READY = False
_SV_ORDER = {
    "XXS": 1, "XS": 2, "S": 3, "M": 4, "L": 5, "XL": 6,
    "XXL": 7, "2XL": 7, "3XL": 8, "XXXL": 8, "4XL": 9, "5XL": 10,
    "FREE": 90, "FREE SIZE": 90,
}
_SV_PRESET_GROUPS = [
    ("Tops / Shirts / Kurtis", ["XS", "S", "M", "L", "XL", "XXL"]),
    ("Jeans / Trousers (Waist)", ["28", "30", "32", "34", "36", "38"]),
    ("Footwear", ["6", "7", "8", "9", "10"]),
]

def _sv_col_names(db, table_name):
    cols = set()
    for r in db.execute(f"PRAGMA table_info({table_name})").fetchall():
        try:
            cols.add(str(r[1]).lower())
        except Exception:
            try:
                cols.add(str(r["name"]).lower())
            except Exception:
                pass
    return cols

def _sv_init_schema(db):
    db.execute(
        """
        CREATE TABLE IF NOT EXISTS item_variants (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            item_id INTEGER NOT NULL,
            shop_id INTEGER NOT NULL,
            size_label TEXT NOT NULL,
            quantity INTEGER NOT NULL DEFAULT 0,
            barcode_token TEXT UNIQUE,
            updated_at TEXT,
            created_at TEXT,
            UNIQUE(item_id, size_label),
            FOREIGN KEY (item_id) REFERENCES items(id) ON DELETE CASCADE,
            FOREIGN KEY (shop_id) REFERENCES shops(id) ON DELETE CASCADE
        )
        """
    )
    db.execute("CREATE INDEX IF NOT EXISTS idx_item_variants_item ON item_variants(item_id)")
    db.execute("CREATE INDEX IF NOT EXISTS idx_item_variants_shop ON item_variants(shop_id)")
    db.execute("CREATE INDEX IF NOT EXISTS idx_item_variants_token ON item_variants(barcode_token)")
    db.commit()

try:
    from core.db import register_schema_init as _sv_reg_schema
    _sv_reg_schema(_sv_init_schema)
except Exception:
    pass

def _sv_ensure_schema(db, force=False):
    global _SV_SCHEMA_READY
    if _SV_SCHEMA_READY and not force:
        return
    try:
        _sv_init_schema(db)
        _SV_SCHEMA_READY = True
    except Exception:
        try:
            db.rollback()
        except Exception:
            pass
        raise

def _sv_fmt_price(val):
    try:
        num = float(val or 0)
    except (TypeError, ValueError):
        return "0"
    return str(int(num)) if num.is_integer() else f"{num:.2f}"

def _sv_clean_size_label(raw):
    lbl = _sv_re.sub(r"\s+", " ", str(raw or "").strip())[:24]
    if not lbl:
        return ""
    low = lbl.lower()
    if low in ("xxs", "xs", "s", "m", "l", "xl", "xxl", "2xl", "3xl", "xxxl", "4xl", "5xl"):
        return lbl.upper()
    if low in ("free", "free size", "freesize"):
        return "Free Size"
    return lbl.upper() if len(lbl) <= 4 else lbl

def _sv_size_slug(label):
    return _sv_re.sub(r"[^A-Za-z0-9]+", "", str(label or "").upper())[:10] or "SZ"

def _sv_sort_key(row):
    lbl = str(row.get("size_label") or "").strip().upper()
    if lbl in _SV_ORDER:
        return (0, _SV_ORDER[lbl], lbl)
    if lbl.isdigit():
        return (1, int(lbl), lbl)
    m = _sv_re.match(r"^(\d+)", lbl)
    return (2, int(m.group(1)), lbl) if m else (3, 0, lbl)

def _sv_unique_token(db, shop_id, item_id, label, custom_code=""):
    clean_custom = _sv_re.sub(r"[^A-Za-z0-9._-]", "", str(custom_code or "").strip().upper())[:20]
    if clean_custom:
        row = db.execute("SELECT id FROM item_variants WHERE UPPER(barcode_token) = ? LIMIT 1", (clean_custom,)).fetchone()
        if not row:
            return clean_custom
    base = f"KK{int(shop_id)}-{int(item_id)}-{_sv_size_slug(label)}"
    for n in range(1, 50):
        cand = base if n == 1 else f"{base}V{n}"
        row = db.execute("SELECT id FROM item_variants WHERE UPPER(barcode_token) = ? LIMIT 1", (cand.upper(),)).fetchone()
        if not row:
            return cand
    return f"KK{int(shop_id)}-{int(item_id)}-{int(_sv_dt.now().timestamp())}"

def _sv_get_item_variants(db, shop_id, item_id):
    _sv_ensure_schema(db)
    rows = db.execute("SELECT * FROM item_variants WHERE shop_id = ? AND item_id = ?", (int(shop_id), int(item_id))).fetchall()
    out = [dict(r) for r in rows]
    out.sort(key=_sv_sort_key)
    return out

def _sv_find_item_variants_map(db, shop_id):
    _sv_ensure_schema(db)
    vmap = {}
    for r in db.execute("SELECT * FROM item_variants WHERE shop_id = ?", (int(shop_id),)).fetchall():
        d = dict(r)
        vmap.setdefault(int(d["item_id"]), []).append(d)
    for iid in vmap:
        vmap[iid].sort(key=_sv_sort_key)
    return vmap

def _sv_sync_parent_item(db, shop_id, item_id):
    variants = _sv_get_item_variants(db, shop_id, item_id)
    total_qty = sum(max(0, int(float(v.get("quantity") or 0))) for v in variants)
    cols = _sv_col_names(db, "items")
    qcol = "quantity" if "quantity" in cols else ("qty" if "qty" in cols else None)
    sets, vals = [], []
    if qcol:
        sets.append(f"{qcol} = ?"); vals.append(total_qty)
    if "in_stock" in cols:
        sets.append("in_stock = ?"); vals.append(1 if total_qty > 0 else 0)
    if "size" in cols:
        sets.append("size = ?"); vals.append(", ".join(str(v["size_label"]) for v in variants))
    if "updated_at" in cols:
        sets.append("updated_at = ?"); vals.append(_sv_dt.now().strftime("%Y-%m-%d %H:%M"))
    if sets:
        vals.extend([int(item_id), int(shop_id)])
        db.execute(f"UPDATE items SET {', '.join(sets)} WHERE id = ? AND shop_id = ?", tuple(vals))
    return total_qty

def _sv_json(payload, code=200):
    resp = _sv_jsonify(payload)
    resp.status_code = code
    resp.headers["Cache-Control"] = "no-store"
    return resp

def _sv_find_variant_and_item(db, shop_id, raw_code, item_cols):
    _sv_ensure_schema(db)
    code = _sv_re.sub(r"^#+", "", str(raw_code or "").strip().strip('"').strip("'").replace("*", "")).strip()
    if not code:
        return None, None, ""
    m_vurl = _sv_re.search(r"/qr/variant(?:-label)?/(\d+)", code, flags=_sv_re.I)
    if m_vurl:
        vr = db.execute("SELECT * FROM item_variants WHERE id = ? AND shop_id = ?", (int(m_vurl.group(1)), shop_id)).fetchone()
        if vr:
            vd = dict(vr)
            ir = db.execute("SELECT * FROM items WHERE id = ? AND shop_id = ?", (int(vd["item_id"]), shop_id)).fetchone()
            if ir: return vd, dict(ir), code
    vr = db.execute("SELECT * FROM item_variants WHERE shop_id = ? AND UPPER(barcode_token) = ? LIMIT 1", (shop_id, code.upper())).fetchone()
    if vr:
        vd = dict(vr)
        ir = db.execute("SELECT * FROM items WHERE id = ? AND shop_id = ?", (int(vd["item_id"]), shop_id)).fetchone()
        if ir: return vd, dict(ir), code
    norm = _sv_re.sub(r"[^A-Za-z0-9]", "", code).upper()
    if norm:
        for r in db.execute("SELECT * FROM item_variants WHERE shop_id = ?", (shop_id,)).fetchall():
            rd = dict(r)
            if _sv_re.sub(r"[^A-Za-z0-9]", "", str(rd.get("barcode_token") or "")).upper() == norm:
                ir = db.execute("SELECT * FROM items WHERE id = ? AND shop_id = ?", (int(rd["item_id"]), shop_id)).fetchone()
                if ir: return rd, dict(ir), code
    m_vid = _sv_re.match(r"^V(\d+)$", code, flags=_sv_re.I)
    if m_vid:
        vr = db.execute("SELECT * FROM item_variants WHERE id = ? AND shop_id = ?", (int(m_vid.group(1)), shop_id)).fetchone()
        if vr:
            vd = dict(vr)
            ir = db.execute("SELECT * FROM items WHERE id = ? AND shop_id = ?", (int(vd["item_id"]), shop_id)).fetchone()
            if ir: return vd, dict(ir), code
    m_kks = _sv_re.match(r"^(?:KK|SH)\d+-(\d+)-([A-Za-z0-9]+)$", code, flags=_sv_re.I)
    m_sh = _sv_re.match(r"^(\d+)\s*[-:/ ]\s*([A-Za-z0-9]+)$", code) if not m_kks else None
    if m_kks or m_sh:
        iid = int((m_kks or m_sh).group(1))
        sz_in = (m_kks or m_sh).group(2).upper()
        sz_slug = _sv_size_slug(sz_in)
        ir = db.execute("SELECT * FROM items WHERE id = ? AND shop_id = ?", (iid, shop_id)).fetchone()
        if ir:
            for v in _sv_get_item_variants(db, shop_id, iid):
                if str(v["size_label"]).upper() == sz_in or _sv_size_slug(v["size_label"]) == sz_slug:
                    return v, dict(ir), code
    parent = None
    m_url = _sv_re.search(r"/qr/item/(\d+)(?:\.png)?", code, flags=_sv_re.I)
    if m_url:
        r = db.execute("SELECT * FROM items WHERE id = ? AND shop_id = ?", (int(m_url.group(1)), shop_id)).fetchone()
        if r: parent = dict(r)
    if parent is None:
        for col in ("qr_token", "barcode_code", "barcode", "sku", "serial_no", "serial_number"):
            if col in item_cols:
                r = db.execute(f"SELECT * FROM items WHERE shop_id = ? AND UPPER({col}) = ? LIMIT 1", (shop_id, code.upper())).fetchone()
                if r: parent = dict(r); break
    if parent is None and norm and "qr_token" in item_cols:
        for r in db.execute("SELECT * FROM items WHERE shop_id = ?", (shop_id,)).fetchall():
            rd = dict(r)
            if _sv_re.sub(r"[^A-Za-z0-9]", "", str(rd.get("qr_token") or "")).upper() == norm:
                parent = rd; break
    if parent is None:
        m_kk = _sv_re.match(r"^(?:KK|SH)\d+-(\d+)$", code, flags=_sv_re.I)
        if m_kk:
            r = db.execute("SELECT * FROM items WHERE id = ? AND shop_id = ?", (int(m_kk.group(1)), shop_id)).fetchone()
            if r: parent = dict(r)
    if parent is None and code.isdigit():
        r = db.execute("SELECT * FROM items WHERE id = ? AND shop_id = ?", (int(code), shop_id)).fetchone()
        if r: parent = dict(r)
    if parent is None:
        m_d = _sv_re.match(r"^[A-Za-z]{1,4}-?(\d+)$", code)
        if m_d:
            r = db.execute("SELECT * FROM items WHERE id = ? AND shop_id = ?", (int(m_d.group(1)), shop_id)).fetchone()
            if r: parent = dict(r)
    return None, parent, code

def _sv_sell_variant_row(db, shop_id, variant, item):
    vid, item_id = int(variant["id"]), int(item["id"])
    size_lbl = str(variant.get("size_label") or "")
    name = str(item.get("name") or item.get("title") or f"Item #{item_id}")
    old_total = sum(max(0, int(float(v.get("quantity") or 0))) for v in _sv_get_item_variants(db, shop_id, item_id))
    old_vqty = max(0, int(float(variant.get("quantity") or 0)))
    if old_vqty <= 0:
        return _sv_json({"ok": False, "status": "error", "mode": "variant", "variant_id": vid, "size_label": size_lbl, "item_id": item_id, "item_name": name, "old_qty": 0, "new_qty": 0, "sold_out": True, "message": f"'{name}' [Size: {size_lbl}] is already Out of Stock (Qty: 0)."}, 400)
    cur = db.execute(
        "UPDATE item_variants SET quantity = quantity - 1, updated_at = ? WHERE id = ? AND shop_id = ? AND COALESCE(quantity, 0) > 0",
        (_sv_dt.now().strftime("%Y-%m-%d %H:%M"), vid, int(shop_id)),
    )
    db.commit()
    if getattr(cur, "rowcount", None) == 0:
        return _sv_json({"ok": False, "status": "error", "message": f"'{name}' [Size: {size_lbl}] is already Out of Stock (Qty: 0)."}, 400)
    chk = db.execute("SELECT quantity FROM item_variants WHERE id = ? AND shop_id = ?", (vid, int(shop_id))).fetchone()
    new_vqty = (old_vqty - 1) if not chk else int(float(chk[0] or 0))
    if new_vqty != old_vqty - 1:
        return _sv_json({"ok": False, "status": "error", "message": f"Stock verification failed for '{name}' [Size: {size_lbl}] (DB shows {new_vqty})."}, 500)
    new_total = _sv_sync_parent_item(db, shop_id, item_id)
    db.commit()
    size_out, all_out = (new_vqty == 0), (new_total == 0)
    suffix = " (ALL SIZES SOLD OUT)" if all_out else (" (SIZE OUT OF STOCK)" if size_out else "")
    msg = f"Sold 1x '{name}' [Size: {size_lbl}] | Size {size_lbl}: {old_vqty} -> {new_vqty} | Total: {old_total} -> {new_total}{suffix}"
    return _sv_json({"ok": True, "status": "ok", "mode": "variant", "variant_id": vid, "size_label": size_lbl, "item_id": item_id, "item_name": name, "name": name, "barcode_token": str(variant.get("barcode_token") or ""), "old_qty": old_vqty, "new_qty": new_vqty, "quantity": new_vqty, "total_old_qty": old_total, "total_new_qty": new_total, "in_stock": 0 if all_out else 1, "sold_out": size_out, "item_sold_out": all_out, "message": msg}, 200)

def _sv_execute_sell():
    shop_id = _sv_session.get("shop_id")
    if not shop_id:
        return _sv_json({"ok": False, "status": "error", "message": "Session expired. Please login as shop owner first."}, 401)
    shop_id = int(shop_id)
    pay = _sv_req.get_json(silent=True) or {}
    req_vid = pay.get("variant_id") or _sv_req.form.get("variant_id")
    raw_code = str(
        pay.get("token") or pay.get("qr_token") or pay.get("code") or pay.get("barcode") or pay.get("serial") or pay.get("item_id")
        or _sv_req.form.get("token") or _sv_req.form.get("code") or _sv_req.form.get("barcode") or _sv_req.form.get("serial")
        or _sv_req.args.get("token") or _sv_req.args.get("code") or ""
    ).strip()
    db = None
    try:
        db = get_db()
        _sv_ensure_schema(db)
        cols = _sv_col_names(db, "items")
        if req_vid is not None and str(req_vid).strip().isdigit():
            vr = db.execute("SELECT * FROM item_variants WHERE id = ? AND shop_id = ?", (int(req_vid), shop_id)).fetchone()
            if not vr:
                return _sv_json({"ok": False, "status": "error", "message": "Selected size variant not found in your shop."}, 404)
            vd = dict(vr)
            ir = db.execute("SELECT * FROM items WHERE id = ? AND shop_id = ?", (int(vd["item_id"]), shop_id)).fetchone()
            if not ir:
                return _sv_json({"ok": False, "status": "error", "message": "Parent product not found."}, 404)
            return _sv_sell_variant_row(db, shop_id, vd, dict(ir))
        if not raw_code:
            return _sv_json({"ok": False, "status": "error", "message": "Please enter or scan a size barcode / code."}, 400)
        variant, item, cleaned = _sv_find_variant_and_item(db, shop_id, raw_code, cols)
        if variant is not None and item is not None:
            return _sv_sell_variant_row(db, shop_id, variant, item)
        if item is None:
            return _sv_json({"ok": False, "status": "error", "message": f"Code '{cleaned}' does not match any product or size in your shop."}, 404)
        item_id = int(item["id"])
        name = str(item.get("name") or item.get("title") or f"Item #{item_id}")
        existing_variants = _sv_get_item_variants(db, shop_id, item_id)
        if existing_variants:
            return _sv_json({
                "ok": False, "status": "needs_size", "needs_size": True, "item_id": item_id, "item_name": name,
                "variants": [{"id": int(v["id"]), "size_label": str(v["size_label"]), "quantity": max(0, int(float(v.get("quantity") or 0))), "barcode_token": str(v.get("barcode_token") or "")} for v in existing_variants],
                "message": f"'{name}' tracks separate sizes. Scan a size barcode or tap the exact size below:",
            }, 409)
        qcol = "quantity" if "quantity" in cols else ("qty" if "qty" in cols else None)
        if not qcol:
            return _sv_json({"ok": False, "status": "error", "message": "No quantity column found in items table."}, 500)
        old_qty = max(0, int(float(item.get(qcol) or 0)))
        if old_qty <= 0:
            return _sv_json({"ok": False, "status": "error", "message": f"'{name}' is already Out of Stock (Qty: 0).", "old_qty": 0, "new_qty": 0, "sold_out": True}, 400)
        new_qty = old_qty - 1
        new_stock = 1 if new_qty > 0 else 0
        sets, vals = [f"{qcol} = ?"], [new_qty]
        if "in_stock" in cols: sets.append("in_stock = ?"); vals.append(new_stock)
        if "updated_at" in cols: sets.append("updated_at = ?"); vals.append(_sv_dt.now().strftime("%Y-%m-%d %H:%M"))
        vals.extend([item_id, shop_id])
        cur = db.execute(f"UPDATE items SET {', '.join(sets)} WHERE id = ? AND shop_id = ? AND COALESCE({qcol}, 0) > 0", tuple(vals))
        db.commit()
        if getattr(cur, "rowcount", None) == 0:
            return _sv_json({"ok": False, "status": "error", "message": f"'{name}' is already Out of Stock (Qty: 0)."}, 400)
        chk = db.execute(f"SELECT {qcol} FROM items WHERE id = ? AND shop_id = ?", (item_id, shop_id)).fetchone()
        verified_qty = new_qty if not chk else int(float(chk[0] or 0))
        if verified_qty != new_qty:
            return _sv_json({"ok": False, "status": "error", "message": f"Stock update verification failed for '{name}' (DB shows {verified_qty})."}, 500)
        sold_out = (verified_qty == 0)
        return _sv_json({"ok": True, "status": "ok", "mode": "item", "item_id": item_id, "item_name": name, "old_qty": old_qty, "new_qty": verified_qty, "quantity": verified_qty, "in_stock": new_stock, "sold_out": sold_out, "message": f"Sold 1x '{name}' | Stock: {old_qty} -> {verified_qty}" + (" (SOLD OUT)" if sold_out else "")}, 200)
    except Exception as exc:
        if db is not None:
            try: db.rollback()
            except Exception: pass
        return _sv_json({"ok": False, "status": "error", "message": f"Server error while updating stock: {exc}"}, 500)

def _sv_load_font(size, bold=False):
    paths = (["DejaVuSans-Bold.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "C:/Windows/Fonts/arialbd.ttf"] if bold else ["DejaVuSans.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "C:/Windows/Fonts/arial.ttf"])
    for fp in paths:
        try: return _sv_ImageFont.truetype(fp, size=size)
        except OSError: continue
    return _sv_ImageFont.load_default()

def _sv_tw(d, t, f):
    b = d.textbbox((0, 0), t, font=f)
    return b[2] - b[0]

def _sv_th(d, t, f):
    b = d.textbbox((0, 0), t, font=f)
    return b[3] - b[1]

def _sv_fit(d, t, f, mw):
    s = (t or "").strip()
    if _sv_tw(d, s, f) <= mw: return s
    while len(s) > 1 and _sv_tw(d, s + "...", f) > mw: s = s[:-1].rstrip()
    return (s + "...") if s else ""

def _sv_render_code128_png(token_text):
    buf = _sv_io.BytesIO()
    qr = qrcode.QRCode(box_size=10, border=4)
    qr.add_data(str(token_text))
    qr.make(fit=True)
    qr.make_image(fill_color="black", back_color="white").save(buf, format="PNG")
    return buf.getvalue()

def _sv_render_variant_label_png(shop_name, item_name, size_label, price_val, token_text):
    bar_img = _sv_Image.open(_sv_io.BytesIO(_sv_render_code128_png(token_text))).convert("RGB")
    cw = max(500, bar_img.width + 48)
    iw = cw - 40
    fs, fc, fn, fz, fp = _sv_load_font(20, True), _sv_load_font(17), _sv_load_font(22, True), _sv_load_font(22, True), _sv_load_font(26, True)
    pd = _sv_ImageDraw.Draw(_sv_Image.new("RGB", (cw, 50), (255, 255, 255)))
    sl = _sv_fit(pd, (shop_name or "Shop House").upper(), fs, iw)
    nl = _sv_fit(pd, item_name or "Product", fn, iw)
    zt, pl, cl = f"SIZE: {size_label}", f"Price: Rs. {_sv_fmt_price(price_val)}", str(token_text)
    hs, hc, hn, hz, hp = _sv_th(pd, sl or "A", fs), _sv_th(pd, cl or "A", fc), _sv_th(pd, nl or "A", fn), _sv_th(pd, zt, fz), _sv_th(pd, pl, fp)
    ch = 18 + hs + 10 + 2 + 12 + bar_img.height + 8 + hc + 10 + hn + 12 + (hz + 14) + 10 + hp + 22
    im = _sv_Image.new("RGB", (cw, ch), (255, 255, 255))
    d = _sv_ImageDraw.Draw(im)
    d.rectangle([1, 1, cw - 2, ch - 2], outline=(203, 213, 225), width=2)
    y = 18
    d.text(((cw - _sv_tw(d, sl, fs)) // 2, y), sl, fill=(30, 58, 138), font=fs); y += hs + 10
    d.line([(20, y), (cw - 20, y)], fill=(226, 232, 240), width=2); y += 12
    im.paste(bar_img, ((cw - bar_img.width) // 2, y)); y += bar_img.height + 8
    d.text(((cw - _sv_tw(d, cl, fc)) // 2, y), cl, fill=(71, 85, 105), font=fc); y += hc + 10
    d.text(((cw - _sv_tw(d, nl, fn)) // 2, y), nl, fill=(15, 23, 42), font=fn); y += hn + 12
    zw = _sv_tw(d, zt, fz); bx0 = (cw - (zw + 44)) // 2; bh = hz + 14
    d.rounded_rectangle([bx0, y, bx0 + zw + 44, y + bh], radius=10, fill=(224, 242, 254), outline=(2, 132, 199), width=2)
    d.text(((cw - zw) // 2, y + 6), zt, fill=(3, 105, 161), font=fz); y += bh + 10
    d.text(((cw - _sv_tw(d, pl, fp)) // 2, y), pl, fill=(21, 128, 61), font=fp)
    out = _sv_io.BytesIO(); im.save(out, format="PNG")
    return out.getvalue()

_SV_SIZES_INDEX_HTML = """<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Manage Sizes - {{ shop_name }}</title>
<style>body{margin:0;font-family:system-ui,sans-serif;background:#f0f9ff;color:#0f172a}.wrap{max-width:980px;margin:0 auto;padding:14px}.top{background:#fff;border:1px solid #bae6fd;border-radius:12px;padding:14px;display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:10px}.top h1{margin:0;font-size:1.2rem;color:#1e3a8a}.btns{display:flex;gap:8px;flex-wrap:wrap}.btn{display:inline-block;padding:8px 13px;border-radius:8px;text-decoration:none;font-size:.86rem;font-weight:700;border:none;cursor:pointer}.b1{background:#1e3a8a;color:#fff}.b2{background:#0284c7;color:#fff}.b3{background:#15803d;color:#fff}.b4{background:#e2e8f0;color:#0f172a}.search{width:100%;box-sizing:border-box;margin:12px 0;padding:10px 12px;border:1px solid #94a3b8;border-radius:8px;font-size:.95rem}.flash{padding:10px;border-radius:8px;margin:10px 0;font-weight:600;background:#dcfce7;color:#166534}.card{background:#fff;border:1px solid #cbd5e1;border-radius:10px;padding:12px 14px;margin-bottom:10px;display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:10px}.chip{display:inline-block;padding:3px 9px;border-radius:999px;font-size:.78rem;font-weight:700;background:#e0f2fe;color:#0369a1;margin:4px 4px 0 0}.out{background:#fee2e2;color:#991b1b}</style></head>
<body><div class="wrap"><div class="top"><div><h1>Size Variants - {{ shop_name }}</h1><div style="font-size:.86rem;color:#475569">Manage S, M, L, XL stock & barcodes per product.</div></div>
<div class="btns"><a class="btn b2" href="/qr/print-labels">Print Labels</a><a class="btn b3" href="/qr/scan">Scan & POS</a><a class="btn b4" href="/dashboard">Dashboard</a></div></div>
{% for cat,msg in messages %}<div class="flash">{{ msg }}</div>{% endfor %}
<input id="svQ" class="search" placeholder="Search product name or size...">
{% for it in items %}<div class="card" data-q="{{ it.name }} {{ it.size_text }}"><div><strong>{{ it.name }}</strong><div style="font-size:.84rem;color:#475569">ID #{{ it.id }} | &#8377;{{ it.price_fmt }} | Total Qty: <strong>{{ it.total_qty }}</strong></div><div>{% if it.variants %}{% for v in it.variants %}<span class="chip {{ 'out' if v.quantity<=0 else '' }}">{{ v.size_label }}: {{ v.quantity }}</span>{% endfor %}{% else %}<span class="chip">Single stock: {{ it.total_qty }}</span>{% endif %}</div></div>
<a class="btn b1" href="/qr/sizes/{{ it.id }}">{{ 'Edit Sizes' if it.variants else 'Add Sizes' }}</a></div>{% endfor %}
</div><script>document.getElementById("svQ").addEventListener("input",function(){var q=this.value.trim().toLowerCase();document.querySelectorAll(".card[data-q]").forEach(function(e){e.style.display=(!q||e.dataset.q.toLowerCase().indexOf(q)>=0)?"":"none";});});</script></body></html>"""

_SV_MANAGE_ITEM_HTML = """<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Sizes - {{ item_name }}</title>
<style>body{margin:0;font-family:system-ui,sans-serif;background:#f0f9ff;color:#0f172a}.wrap{max-width:960px;margin:0 auto;padding:14px}.card{background:#fff;border:1px solid #cbd5e1;border-radius:12px;padding:14px;margin-bottom:12px}.top{display:flex;justify-content:space-between;flex-wrap:wrap;gap:10px}h1{margin:0;font-size:1.2rem;color:#1e3a8a}h2{margin:0 0 8px;font-size:1rem;color:#1e3a8a}.btns{display:flex;gap:6px;flex-wrap:wrap}.btn{display:inline-block;padding:7px 12px;border-radius:8px;text-decoration:none;font-size:.84rem;font-weight:700;border:none;cursor:pointer}.b1{background:#1e3a8a;color:#fff}.b2{background:#0284c7;color:#fff}.b3{background:#15803d;color:#fff}.br{background:#dc2626;color:#fff}.b4{background:#e2e8f0;color:#0f172a}.sm{padding:5px 9px;font-size:.79rem}.flash{padding:9px 12px;border-radius:8px;margin-bottom:10px;font-weight:600;background:#dcfce7;color:#166534}.err{background:#fee2e2;color:#991b1b}.pg{display:grid;grid-template-columns:repeat(auto-fill,minmax(120px,1fr));gap:8px;margin:8px 0 12px}.pb{border:1px solid #cbd5e1;border-radius:8px;padding:8px;background:#f8fafc}.inp{padding:6px 8px;border:1px solid #94a3b8;border-radius:6px;width:100%;box-sizing:border-box}table{width:100%;border-collapse:collapse;font-size:.88rem}th,td{padding:8px;border-bottom:1px solid #e2e8f0;text-align:left}.pill{padding:4px 10px;border-radius:999px;font-weight:800;background:#e0f2fe;color:#0369a1}.bar{height:96px;max-width:96px;background:#fff;border:1px solid #e2e8f0;padding:2px}</style></head>
<body><div class="wrap"><div class="card top"><div><h1>{{ item_name }}</h1><div style="font-size:.86rem;color:#475569">Item #{{ item_id }} | &#8377;{{ price_fmt }} | Total Stock: <strong>{{ total_qty }}</strong></div></div>
<div class="btns"><a class="btn b4" href="/qr/sizes">All Products</a><a class="btn b2" href="/qr/print-labels">Print Labels</a><a class="btn b3" href="/qr/scan">Scan & POS</a></div></div>
{% for cat,msg in messages %}<div class="flash {{ 'err' if cat=='danger' else '' }}">{{ msg }}</div>{% endfor %}
<div class="card"><h2>Current Sizes & Barcodes ({{ variants|length }})</h2>{% if variants %}<table><thead><tr><th>Size</th><th>Barcode</th><th>Qty</th><th>Actions</th></tr></thead><tbody>
{% for v in variants %}<tr><td><span class="pill">{{ v.size_label }}</span></td><td><img class="bar" src="/qr/variant/{{ v.id }}.png"><div style="font-size:.77rem;font-weight:700;color:#475569">{{ v.barcode_token }}</div></td>
<td><form method="post" action="/qr/sizes/variant/{{ v.id }}/update" style="display:flex;gap:4px;align-items:center"><input type="hidden" name="action" value="set"><input class="inp" style="width:68px" type="number" name="quantity" min="0" value="{{ v.quantity }}"><button class="btn b1 sm" type="submit">Save</button></form>
<div style="margin-top:4px"><form method="post" action="/qr/sizes/variant/{{ v.id }}/update" style="display:inline"><input type="hidden" name="action" value="inc"><button class="btn b3 sm" type="submit">+1</button></form> <form method="post" action="/qr/sizes/variant/{{ v.id }}/update" style="display:inline"><input type="hidden" name="action" value="dec"><button class="btn b4 sm" type="submit">-1</button></form></div></td>
<td><div class="btns"><a class="btn b2 sm" href="/qr/variant-label/{{ v.id }}.png?download=1">Sticker PNG</a><form method="post" action="/qr/sizes/variant/{{ v.id }}/delete" onsubmit="return confirm('Delete size {{ v.size_label }}?');"><button class="btn br sm" type="submit">Delete</button></form></div></td></tr>{% endfor %}
</tbody></table>{% else %}<div style="font-size:.86rem;color:#475569">No sizes added yet. Select preset sizes below.</div>{% endif %}</div>
<div class="card"><h2>Quick Add / Update Sizes</h2><form method="post" action="/qr/sizes/{{ item_id }}/bulk">
{% for gname,szl in preset_groups %}<div style="font-size:.8rem;font-weight:800;color:#475569;margin-top:8px">{{ gname }}</div><div class="pg">{% for sz in szl %}<div class="pb"><label style="font-weight:800"><input type="checkbox" name="preset_size" value="{{ sz }}" {% if sz in existing_map %}checked{% endif %}> {{ sz }}</label><input class="inp" style="margin-top:4px" type="number" name="preset_qty_{{ sz }}" min="0" value="{{ existing_map.get(sz, 0) }}"></div>{% endfor %}</div>{% endfor %}
<button class="btn b3" type="submit">Save Selected Sizes</button></form></div>
<div class="card"><h2>Add Custom Size</h2><form method="post" action="/qr/sizes/{{ item_id }}/add" style="display:flex;gap:8px;flex-wrap:wrap;align-items:flex-end">
<div style="flex:1;min-width:130px"><label style="font-size:.8rem;font-weight:700">Size Name</label><input class="inp" name="size_label" required placeholder="e.g. Free Size"></div>
<div style="flex:1;min-width:100px"><label style="font-size:.8rem;font-weight:700">Qty</label><input class="inp" type="number" name="quantity" min="0" value="5" required></div>
<div style="flex:1;min-width:130px"><label style="font-size:.8rem;font-weight:700">Custom Code (Opt)</label><input class="inp" name="custom_code" placeholder="Auto if blank"></div>
<button class="btn b1" type="submit">Add Size</button></form></div></div></body></html>"""

_SV_PRINT_LABELS_HTML = """<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Barcode Labels - {{ shop_name }}</title>
<style>body{margin:0;font-family:system-ui,sans-serif;background:#f0f9ff;color:#0f172a}.wrap{max-width:1100px;margin:0 auto;padding:12px}.top{background:#fff;border:1px solid #bae6fd;border-radius:12px;padding:12px;display:flex;justify-content:space-between;flex-wrap:wrap;gap:10px;align-items:center}.btns{display:flex;gap:7px;flex-wrap:wrap}.btn{display:inline-block;padding:7px 11px;border-radius:8px;text-decoration:none;font-size:.84rem;font-weight:700;border:none;cursor:pointer}.b1{background:#1e3a8a;color:#fff}.b2{background:#0284c7;color:#fff}.b3{background:#15803d;color:#fff}.b4{background:#e2e8f0;color:#0f172a}.sm{padding:5px 8px;font-size:.77rem}.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(225px,1fr));gap:12px;margin-top:10px}.card{background:#fff;border:1.5px solid #cbd5e1;border-radius:10px;padding:9px 8px;text-align:center;break-inside:avoid}.shop{font-size:.76rem;font-weight:800;color:#1e3a8a;text-transform:uppercase;border-bottom:1px solid #e2e8f0;padding-bottom:3px;margin-bottom:4px}img.bar{width:100%;height:160px;object-fit:contain;image-rendering:crisp-edges}.tok{font-size:.74rem;color:#475569;font-weight:700;letter-spacing:.05em}.name{font-size:.88rem;font-weight:700}.sz{display:inline-block;padding:2px 10px;border-radius:999px;font-size:.8rem;font-weight:800;background:#e0f2fe;color:#0369a1;margin-top:3px}.price{font-size:1rem;font-weight:800;color:#15803d;margin-top:2px}@media print{body{background:#fff}.no-print{display:none!important}.grid{grid-template-columns:repeat(3,1fr);gap:8px}.card{border:1px dashed #64748b}}</style></head>
<body><div class="wrap"><div class="top no-print"><div><strong style="font-size:1.1rem;color:#1e3a8a">Barcode Labels - {{ shop_name }}</strong><div style="font-size:.82rem;color:#475569">Per-size barcodes deduct only that size.</div></div>
<div class="btns"><button class="btn b1" onclick="window.print()">Print All</button><a class="btn b2" href="/qr/sizes">Manage Sizes</a><a class="btn b3" href="/qr/scan">Scan & POS</a><a class="btn b4" href="/dashboard">Dashboard</a></div></div>
<input id="lq" class="no-print" placeholder="Search product, size, or code..." style="width:100%;box-sizing:border-box;margin:10px 0;padding:9px;border:1px solid #94a3b8;border-radius:8px">
<div id="lt" class="no-print" style="display:none;padding:9px;border-radius:8px;margin-bottom:8px;font-weight:700"></div>
<div class="grid">{% for c in cards %}<div class="card" data-s="{{ c.name }} {{ c.size_label }} {{ c.token }}"><div class="shop">{{ shop_name }}</div>{% if c.image %}<img src="/uploads/{{ c.image }}" style="width:100%;height:110px;object-fit:contain">{% endif %}<img class="bar" src="{{ c.img_src }}"><div class="tok">{{ c.token }}</div><div class="name">{{ c.name }}</div>{% if c.size_label %}<div class="sz">SIZE: {{ c.size_label }}</div>{% endif %}<div class="price">&#8377;{{ c.price_fmt }}</div>
<div class="no-print" style="font-size:.78rem;color:#475569;margin-top:3px">Qty: <strong class="qv">{{ c.qty }}</strong></div>
<div class="btns no-print" style="justify-content:center;margin-top:5px">{% if c.is_variant %}<a class="btn b4 sm" href="{{ c.download_url }}">PNG</a>{% endif %}<button class="btn b3 sm js-s" data-vid="{{ c.variant_id or '' }}" data-code="{{ c.token }}">-1 Sell</button><a class="btn b2 sm" href="/qr/sizes/{{ c.item_id }}">Sizes</a></div></div>{% endfor %}</div></div>
<script>document.getElementById("lq").addEventListener("input",function(){var q=this.value.trim().toLowerCase();document.querySelectorAll(".card[data-s]").forEach(function(e){e.style.display=(!q||e.dataset.s.toLowerCase().indexOf(q)>=0)?"":"none";});});
document.querySelectorAll(".js-s").forEach(function(b){b.addEventListener("click",function(){var body=b.dataset.vid?{variant_id:Number(b.dataset.vid),code:b.dataset.code}:{code:b.dataset.code};fetch("/qr/api/sell",{method:"POST",credentials:"same-origin",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)}).then(function(r){return r.json().then(function(d){return{ok:r.ok,d:d};});}).then(function(x){var t=document.getElementById("lt");t.style.display="block";t.textContent=(x.d&&x.d.message)||"Done";t.style.background=x.ok&&x.d.ok?"#dcfce7":"#fee2e2";t.style.color=x.ok&&x.d.ok?"#166534":"#991b1b";if(x.ok&&x.d.ok&&x.d.new_qty!==undefined){var q=b.closest(".card").querySelector(".qv");if(q)q.textContent=String(x.d.new_qty);}});});});</script></body></html>"""

def _sv_render_print_labels():
    shop_id = _sv_session.get("shop_id")
    if not shop_id: return _sv_redirect("/login")
    shop_id = int(shop_id)
    db = get_db(); _sv_ensure_schema(db)
    sr = db.execute("SELECT shop_name FROM shops WHERE id = ?", (shop_id,)).fetchone()
    shop_name = str(sr[0]) if sr else str(_sv_session.get("shop_name") or "Shop House")
    vmap = _sv_find_item_variants_map(db, shop_id)
    cards = []
    for r in db.execute("SELECT * FROM items WHERE shop_id = ? ORDER BY id DESC", (shop_id,)).fetchall():
        it = dict(r); iid = int(it["id"])
        name = str(it.get("name") or it.get("title") or f"Item #{iid}")
        pf = _sv_fmt_price(it.get("price", 0))
        vs = vmap.get(iid) or []
        if vs:
            for v in vs:
                cards.append({"is_variant": True, "variant_id": int(v["id"]), "item_id": iid, "name": name, "size_label": str(v["size_label"]), "price_fmt": pf, "token": str(v.get("barcode_token") or ""), "qty": max(0, int(float(v.get("quantity") or 0))), "image": str(it.get("image_filename") or ""), "img_src": f"/qr/variant/{int(v['id'])}.png", "download_url": f"/qr/variant-label/{int(v['id'])}.png?download=1"})
        else:
            tok = str(it.get("qr_token") or "")
            if not tok and "ensure_item_qr_token" in globals():
                try: tok = str(ensure_item_qr_token(db, r))
                except Exception: tok = ""
            cards.append({"is_variant": False, "variant_id": None, "item_id": iid, "name": name, "size_label": str(it.get("size") or ""), "price_fmt": pf, "token": tok or f"KK{shop_id}-{iid}", "qty": max(0, int(float(it.get("quantity") or 0))), "image": str(it.get("image_filename") or ""), "img_src": f"/qr/item/{iid}.png", "download_url": f"/qr/item/{iid}.png"})
    return _sv_rts(_SV_PRINT_LABELS_HTML, shop_name=shop_name, cards=cards)

@bp.route("/sizes")
def _sv_sizes_index():
    shop_id = _sv_session.get("shop_id")
    if not shop_id: return _sv_redirect("/login")
    shop_id = int(shop_id); db = get_db(); _sv_ensure_schema(db)
    sr = db.execute("SELECT shop_name FROM shops WHERE id = ?", (shop_id,)).fetchone()
    vmap = _sv_find_item_variants_map(db, shop_id)
    items = []
    for r in db.execute("SELECT * FROM items WHERE shop_id = ? ORDER BY id DESC", (shop_id,)).fetchall():
        it = dict(r); iid = int(it["id"]); vs = vmap.get(iid) or []
        tq = sum(max(0, int(float(v.get("quantity") or 0))) for v in vs) if vs else max(0, int(float(it.get("quantity") or 0)))
        items.append({"id": iid, "name": str(it.get("name") or it.get("title") or f"Item #{iid}"), "price_fmt": _sv_fmt_price(it.get("price", 0)), "total_qty": tq, "variants": vs, "size_text": " ".join(str(v["size_label"]) for v in vs)})
    return _sv_rts(_SV_SIZES_INDEX_HTML, shop_name=(str(sr[0]) if sr else "Shop House"), items=items, messages=_sv_get_flashed(with_categories=True))

@bp.route("/sizes/<int:item_id>")
def _sv_manage_item_sizes(item_id):
    shop_id = _sv_session.get("shop_id")
    if not shop_id: return _sv_redirect("/login")
    shop_id = int(shop_id); db = get_db(); _sv_ensure_schema(db)
    ir = db.execute("SELECT * FROM items WHERE id = ? AND shop_id = ?", (int(item_id), shop_id)).fetchone()
    if not ir: _sv_flash("Product not found.", "danger"); return _sv_redirect("/qr/sizes")
    it = dict(ir); vs = _sv_get_item_variants(db, shop_id, item_id)
    emap = {str(v["size_label"]).upper(): max(0, int(float(v.get("quantity") or 0))) for v in vs}
    tq = sum(emap.values()) if vs else max(0, int(float(it.get("quantity") or 0)))
    return _sv_rts(_SV_MANAGE_ITEM_HTML, item_id=int(item_id), item_name=str(it.get("name") or it.get("title") or f"Item #{item_id}"), price_fmt=_sv_fmt_price(it.get("price", 0)), variants=vs, existing_map=emap, preset_groups=_SV_PRESET_GROUPS, total_qty=tq, messages=_sv_get_flashed(with_categories=True))

@bp.route("/sizes/<int:item_id>/bulk", methods=["POST"])
def _sv_bulk_save_sizes(item_id):
    shop_id = _sv_session.get("shop_id")
    if not shop_id: return _sv_redirect("/login")
    shop_id = int(shop_id); db = get_db(); _sv_ensure_schema(db)
    sel = _sv_req.form.getlist("preset_size")
    if not sel: _sv_flash("Tick at least one size.", "danger"); return _sv_redirect(f"/qr/sizes/{int(item_id)}")
    now = _sv_dt.now().strftime("%Y-%m-%d %H:%M")
    for raw_sz in sel:
        lbl = _sv_clean_size_label(raw_sz)
        if not lbl: continue
        try: qty = max(0, int(float(_sv_req.form.get(f"preset_qty_{raw_sz}", "0") or 0)))
        except (TypeError, ValueError): qty = 0
        ex = db.execute("SELECT id FROM item_variants WHERE item_id = ? AND shop_id = ? AND UPPER(size_label) = ?", (int(item_id), shop_id, lbl.upper())).fetchone()
        if ex: db.execute("UPDATE item_variants SET quantity = ?, updated_at = ? WHERE id = ? AND shop_id = ?", (qty, now, int(ex[0]), shop_id))
        else: db.execute("INSERT INTO item_variants (item_id, shop_id, size_label, quantity, barcode_token, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?)", (int(item_id), shop_id, lbl, qty, _sv_unique_token(db, shop_id, item_id, lbl), now, now))
    tot = _sv_sync_parent_item(db, shop_id, item_id); db.commit()
    _sv_flash(f"Saved {len(sel)} size(s). Total stock: {tot}.", "success")
    return _sv_redirect(f"/qr/sizes/{int(item_id)}")

@bp.route("/sizes/<int:item_id>/add", methods=["POST"])
def _sv_add_single_size(item_id):
    shop_id = _sv_session.get("shop_id")
    if not shop_id: return _sv_redirect("/login")
    shop_id = int(shop_id); db = get_db(); _sv_ensure_schema(db)
    lbl = _sv_clean_size_label(_sv_req.form.get("size_label", ""))
    if not lbl: _sv_flash("Enter a valid size name.", "danger"); return _sv_redirect(f"/qr/sizes/{int(item_id)}")
    try: qty = max(0, int(float(_sv_req.form.get("quantity", "0") or 0)))
    except (TypeError, ValueError): qty = 0
    now = _sv_dt.now().strftime("%Y-%m-%d %H:%M")
    ex = db.execute("SELECT id FROM item_variants WHERE item_id = ? AND shop_id = ? AND UPPER(size_label) = ?", (int(item_id), shop_id, lbl.upper())).fetchone()
    if ex: db.execute("UPDATE item_variants SET quantity = ?, updated_at = ? WHERE id = ? AND shop_id = ?", (qty, now, int(ex[0]), shop_id))
    else: db.execute("INSERT INTO item_variants (item_id, shop_id, size_label, quantity, barcode_token, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?)", (int(item_id), shop_id, lbl, qty, _sv_unique_token(db, shop_id, item_id, lbl, _sv_req.form.get("custom_code", "")), now, now))
    tot = _sv_sync_parent_item(db, shop_id, item_id); db.commit()
    _sv_flash(f"Saved size '{lbl}' (Qty: {qty}). Total stock: {tot}.", "success")
    return _sv_redirect(f"/qr/sizes/{int(item_id)}")

@bp.route("/sizes/variant/<int:variant_id>/update", methods=["POST"])
def _sv_update_variant_qty(variant_id):
    shop_id = _sv_session.get("shop_id")
    if not shop_id: return _sv_redirect("/login")
    shop_id = int(shop_id); db = get_db(); _sv_ensure_schema(db)
    vr = db.execute("SELECT * FROM item_variants WHERE id = ? AND shop_id = ?", (int(variant_id), shop_id)).fetchone()
    if not vr: _sv_flash("Variant not found.", "danger"); return _sv_redirect("/qr/sizes")
    v = dict(vr); item_id = int(v["item_id"]); old_q = max(0, int(float(v.get("quantity") or 0)))
    act = (_sv_req.form.get("action") or "set").strip().lower()
    if act == "inc": nq = old_q + 1
    elif act == "dec": nq = max(0, old_q - 1)
    else:
        try: nq = max(0, int(float(_sv_req.form.get("quantity", old_q))))
        except (TypeError, ValueError): nq = old_q
    db.execute("UPDATE item_variants SET quantity = ?, updated_at = ? WHERE id = ? AND shop_id = ?", (nq, _sv_dt.now().strftime("%Y-%m-%d %H:%M"), int(variant_id), shop_id))
    tot = _sv_sync_parent_item(db, shop_id, item_id); db.commit()
    _sv_flash(f"Size '{v['size_label']}': {old_q} -> {nq} (Total: {tot}).", "success")
    return _sv_redirect(f"/qr/sizes/{item_id}")

@bp.route("/sizes/variant/<int:variant_id>/delete", methods=["POST"])
def _sv_delete_variant(variant_id):
    shop_id = _sv_session.get("shop_id")
    if not shop_id: return _sv_redirect("/login")
    shop_id = int(shop_id); db = get_db(); _sv_ensure_schema(db)
    vr = db.execute("SELECT item_id, size_label FROM item_variants WHERE id = ? AND shop_id = ?", (int(variant_id), shop_id)).fetchone()
    if not vr: return _sv_redirect("/qr/sizes")
    item_id, lbl = int(vr[0]), str(vr[1])
    db.execute("DELETE FROM item_variants WHERE id = ? AND shop_id = ?", (int(variant_id), shop_id))
    tot = _sv_sync_parent_item(db, shop_id, item_id); db.commit()
    _sv_flash(f"Deleted size '{lbl}'. Total: {tot}.", "success")
    return _sv_redirect(f"/qr/sizes/{item_id}")

@bp.route("/variant/<int:variant_id>.png")
def _sv_variant_png(variant_id):
    db = get_db(); _sv_ensure_schema(db)
    vr = db.execute("SELECT barcode_token FROM item_variants WHERE id = ?", (int(variant_id),)).fetchone()
    if not vr or not vr[0]: return _sv_Response("Not found", status=404)
    resp = _sv_Response(_sv_render_code128_png(str(vr[0])), mimetype="image/png")
    resp.headers["Cache-Control"] = "no-store"
    return resp

@bp.route("/variant-label/<int:variant_id>.png")
def _sv_variant_label_png(variant_id):
    db = get_db(); _sv_ensure_schema(db)
    vr = db.execute("SELECT * FROM item_variants WHERE id = ?", (int(variant_id),)).fetchone()
    if not vr: return _sv_Response("Not found", status=404)
    v = dict(vr)
    ir = db.execute("SELECT * FROM items WHERE id = ?", (int(v["item_id"]),)).fetchone()
    it = dict(ir) if ir else {"name": "Product", "price": 0}
    sr = db.execute("SELECT shop_name FROM shops WHERE id = ?", (int(v["shop_id"]),)).fetchone()
    png = _sv_render_variant_label_png(str(sr[0]) if sr else "Shop House", str(it.get("name") or it.get("title") or "Product"), str(v["size_label"]), it.get("price", 0), str(v["barcode_token"]))
    resp = _sv_Response(png, mimetype="image/png"); resp.headers["Cache-Control"] = "no-store"
    if _sv_req.args.get("download") == "1":
        safe = _sv_re.sub(r"[^A-Za-z0-9_-]", "_", str(v["barcode_token"]))
        resp.headers["Content-Disposition"] = f'attachment; filename="barcode_{safe}.png"'
    return resp

@bp.route("/api/variants/<int:item_id>")
def _sv_api_item_variants(item_id):
    shop_id = _sv_session.get("shop_id")
    if not shop_id: return _sv_json({"ok": False, "message": "Login required."}, 401)
    db = get_db(); _sv_ensure_schema(db)
    return _sv_json({"ok": True, "item_id": int(item_id), "variants": _sv_get_item_variants(db, int(shop_id), int(item_id))})
# SH_SIZE_VARIANTS_END


# SH_ADD_FORM_VARIANTS_START
import json as _af_json
import re as _af_re
from datetime import datetime as _af_dt
from flask import flash as _af_flash, g as _af_g, request as _af_req, session as _af_session

_AF_WIDGET_HTML = """<!-- SH_FORM_SIZE_VARIANTS_START -->
<script>
(function(){
  var PRESETS=["XS","S","M","L","XL","XXL","28","30","32","34","36","38","Free Size"];
  var UPS=["XXS","XS","S","M","L","XL","XXL","2XL","3XL","XXXL","4XL","5XL"];
  function cln(r){var s=String(r||"").trim();while(s.indexOf("  ")>=0)s=s.replace("  "," ");if(!s)return"";s=s.slice(0,24);var l=s.toLowerCase();if(UPS.indexOf(s.toUpperCase())>=0)return s.toUpperCase();if(l==="free"||l==="free size"||l==="freesize")return"Free Size";return s.length<=4?s.toUpperCase():s;}
  function findForm(){var fs=document.querySelectorAll("form");for(var i=0;i<fs.length;i++){var f=fs[i],ac=(f.getAttribute("action")||"").toLowerCase(),tx=(f.textContent||"").toLowerCase();if(tx.indexOf("add single article")>=0||ac.indexOf("add_item")>=0||(f.querySelector('input[type="file"]')&&tx.indexOf("add article")>=0))return f;}return null;}
  function byLbl(f,kws){var ls=f.querySelectorAll("label");for(var i=0;i<ls.length;i++){var t=(ls[i].textContent||"").toLowerCase();for(var k=0;k<kws.length;k++){if(t.indexOf(kws[k])>=0){var fid=ls[i].getAttribute("for");if(fid){var el=f.querySelector('[id="'+fid+'"]');if(el&&el.tagName==="INPUT"&&el.type!=="checkbox"&&el.type!=="file"&&el.type!=="hidden")return el;}var n=ls[i].nextElementSibling;if(n&&n.tagName==="INPUT"&&n.type!=="checkbox"&&n.type!=="file"&&n.type!=="hidden")return n;}}}return null;}
  function mount(){
    if(document.getElementById("shSizeVarBox"))return;
    var f=findForm();if(!f)return;
    var sz=f.querySelector('input[name="size"],input[name="sizes"],input[name="item_size"]')||byLbl(f,["size"]);
    var qt=f.querySelector('input[name="quantity"],input[name="qty"],input[name="stock_qty"],input[name="stock"]')||byLbl(f,["stock qty","quantity","stock"]);
    var rows=[],auto=false,oRO=qt?qt.readOnly:false,oBg=qt?qt.style.background:"";
    var hid=document.createElement("input");hid.type="hidden";hid.name="sh_size_variants_json";f.appendChild(hid);
    var box=document.createElement("div");box.id="shSizeVarBox";
    box.style.cssText="grid-column:1/-1;width:100%;box-sizing:border-box;margin:10px 0;padding:12px;background:#f0f9ff;border:1.5px solid #7dd3fc;border-radius:10px;font-family:system-ui,sans-serif;color:#0f172a;";
    var hd=document.createElement("div");hd.style.cssText="font-weight:800;font-size:.92rem;color:#1e3a8a;margin-bottom:6px;";hd.textContent="Sizes & Per-Size Stock (Auto Barcode per Size)";box.appendChild(hd);
    var sb=document.createElement("div");sb.style.cssText="display:none;gap:8px;align-items:center;justify-content:space-between;flex-wrap:wrap;background:#fff;border:1px dashed #0284c7;border-radius:7px;padding:6px 9px;margin-bottom:7px;font-size:.8rem;color:#0369a1;font-weight:700;";
    var st=document.createElement("span"),sbtn=document.createElement("button");sbtn.type="button";sbtn.textContent="Split into separate sizes";sbtn.style.cssText="padding:4px 9px;border:none;border-radius:6px;background:#0284c7;color:#fff;font-weight:700;cursor:pointer;";sb.appendChild(st);sb.appendChild(sbtn);box.appendChild(sb);
    var qr=document.createElement("div");qr.style.cssText="display:flex;gap:6px;flex-wrap:wrap;margin-bottom:7px;";
    function qB(l,bg,fn){var b=document.createElement("button");b.type="button";b.textContent=l;b.style.cssText="padding:4px 9px;border:none;border-radius:6px;background:"+bg+";color:#fff;font-size:.78rem;font-weight:700;cursor:pointer;";b.addEventListener("click",fn);return b;}
    qr.appendChild(qB("+ S, M, L, XL","#1e3a8a",function(){addB(["S","M","L","XL"]);}));
    qr.appendChild(qB("+ 28-36","#0369a1",function(){addB(["28","30","32","34","36"]);}));
    qr.appendChild(qB("Clear All","#64748b",function(){rows=[];render();}));box.appendChild(qr);
    var cw=document.createElement("div");cw.style.cssText="display:flex;gap:5px;flex-wrap:wrap;margin-bottom:8px;";var cm={};
    PRESETS.forEach(function(x){var c=document.createElement("button");c.type="button";c.textContent=x;c.style.cssText="padding:4px 9px;border:1.5px solid #94a3b8;border-radius:999px;background:#fff;color:#334155;font-size:.78rem;font-weight:700;cursor:pointer;";c.addEventListener("click",function(){var i=idxOf(x);if(i>=0)rows.splice(i,1);else rows.push({size:x,qty:1});render();});cm[x.toUpperCase()]=c;cw.appendChild(c);});box.appendChild(cw);
    var rw=document.createElement("div");rw.style.cssText="display:flex;flex-direction:column;gap:5px;margin-bottom:7px;";box.appendChild(rw);
    var cr=document.createElement("div");cr.style.cssText="display:flex;gap:6px;flex-wrap:wrap;margin-bottom:6px;";var ci=document.createElement("input");ci.placeholder="Custom size (e.g. 3XL, 40)";ci.style.cssText="flex:1;min-width:140px;padding:6px 8px;border:1px solid #94a3b8;border-radius:6px;font-size:.83rem;";var cb=qB("+ Add","#0284c7",function(){var l=cln(ci.value);if(l){addB([l]);ci.value="";}});ci.addEventListener("keydown",function(e){if(e.key==="Enter"){e.preventDefault();cb.click();}});cr.appendChild(ci);cr.appendChild(cb);box.appendChild(cr);
    var sm=document.createElement("div");sm.style.cssText="font-size:.8rem;font-weight:700;color:#475569;";box.appendChild(sm);
    function idxOf(l){var u=l.toUpperCase();for(var i=0;i<rows.length;i++)if(rows[i].size.toUpperCase()===u)return i;return -1;}
    function addB(arr){arr.forEach(function(x){var l=cln(x);if(l&&idxOf(l)<0)rows.push({size:l,qty:1});});render();}
    function parseSz(){if(!sz)return[];var raw=String(sz.value||"").split("/").join(",").split("|").join(",").split(","),o=[],sn={};raw.forEach(function(p){var l=cln(p);if(l&&!sn[l.toUpperCase()]){sn[l.toUpperCase()]=1;o.push(l);}});return o.slice(0,15);}
    function chkSplit(){if(rows.length||!sz){sb.style.display="none";return;}var ar=parseSz();if(ar.length>=2){st.textContent="Detected: "+ar.join(", ");sb.style.display="flex";}else sb.style.display="none";}
    sbtn.addEventListener("click",function(){addB(parseSz());});
    if(sz)sz.addEventListener("input",function(){if(!auto)chkSplit();});
    function sync(){
      PRESETS.forEach(function(x){var c=cm[x.toUpperCase()];if(!c)return;var on=idxOf(x)>=0;c.style.background=on?"#1e3a8a":"#fff";c.style.color=on?"#fff":"#334155";c.style.borderColor=on?"#1e3a8a":"#94a3b8";});
      if(!rows.length){hid.value="";if(qt){qt.readOnly=oRO;qt.style.background=oBg;}sm.textContent="Optional: tap sizes above to track stock per size.";sm.style.color="#475569";chkSplit();return;}
      var tot=0,ns=[],pl=[];rows.forEach(function(r){var q=Math.max(0,Math.floor(Number(r.qty)||0));r.qty=q;tot+=q;ns.push(r.size);pl.push({size:r.size,qty:q});});
      auto=true;if(sz)sz.value=ns.join(", ");if(qt){qt.value=String(tot);qt.readOnly=true;qt.style.background="#eff6ff";}auto=false;
      hid.value=JSON.stringify(pl);sb.style.display="none";
      sm.style.color=tot>0?"#15803d":"#991b1b";sm.textContent="Total: "+tot+" pcs across "+rows.length+" size(s) ("+ns.join(", ")+") - unique barcode per size.";
    }
    function render(){
      while(rw.firstChild)rw.removeChild(rw.firstChild);
      rows.forEach(function(r,i){
        var d=document.createElement("div");d.style.cssText="display:flex;align-items:center;gap:8px;background:#fff;border:1px solid #cbd5e1;border-radius:7px;padding:5px 8px;";
        var b=document.createElement("span");b.textContent=r.size;b.style.cssText="min-width:42px;text-align:center;padding:2px 8px;border-radius:999px;background:#e0f2fe;color:#0369a1;font-weight:800;font-size:.82rem;";
        var qi=document.createElement("input");qi.type="number";qi.min="0";qi.value=String(r.qty);qi.style.cssText="width:74px;padding:4px 7px;border:1px solid #94a3b8;border-radius:6px;font-weight:700;";qi.addEventListener("input",function(){rows[i].qty=Math.max(0,Math.floor(Number(qi.value)||0));sync();});
        var rm=document.createElement("button");rm.type="button";rm.textContent="X";rm.style.cssText="margin-left:auto;padding:3px 8px;border:1px solid #fca5a5;border-radius:6px;background:#fef2f2;color:#b91c1c;font-weight:800;cursor:pointer;";rm.addEventListener("click",function(){rows.splice(i,1);render();});
        d.appendChild(b);d.appendChild(document.createTextNode("Qty:"));d.appendChild(qi);d.appendChild(rm);rw.appendChild(d);
      });
      sync();
    }
    f.addEventListener("submit",sync);
    var anc=sz||qt;
    if(anc&&anc.parentElement&&anc.parentElement!==f)anc=anc.parentElement;
    if(anc&&anc.parentNode){if(anc.nextSibling)anc.parentNode.insertBefore(box,anc.nextSibling);else anc.parentNode.appendChild(box);}else f.appendChild(box);
    render();
  }
  if(document.readyState==="loading")document.addEventListener("DOMContentLoaded",mount);else mount();
})();
</script>
<!-- SH_FORM_SIZE_VARIANTS_END -->"""

def _af_parse_variants_json(raw_json):
    if not raw_json or not str(raw_json).strip(): return []
    try: data = _af_json.loads(str(raw_json))
    except (TypeError, ValueError): return []
    if not isinstance(data, list): return []
    merged, order = {}, []
    for entry in data[:40]:
        if not isinstance(entry, dict): continue
        lbl = _sv_clean_size_label(entry.get("size") or entry.get("size_label") or "")
        if not lbl: continue
        try: qty = max(0, int(float(entry.get("qty", entry.get("quantity", 0)) or 0)))
        except (TypeError, ValueError): qty = 0
        k = lbl.upper()
        if k in merged: merged[k]["qty"] += qty
        else: merged[k] = {"size": lbl, "qty": qty}; order.append(k)
    return [merged[k] for k in order]

@bp.before_app_request
def _af_before_add_article():
    if _af_req.method != "POST": return None
    vs = _af_parse_variants_json(_af_req.form.get("sh_size_variants_json", ""))
    sid = _af_session.get("shop_id")
    if not vs or not sid: return None
    try:
        r = get_db().execute("SELECT COALESCE(MAX(id), 0) FROM items WHERE shop_id = ?", (int(sid),)).fetchone()
        _af_g._sh_pv = vs
        _af_g._sh_pm = int(r[0] or 0) if r else 0
        _af_g._sh_ps = int(sid)
        _af_g._sh_pn = str(_af_req.form.get("name") or _af_req.form.get("article_name") or _af_req.form.get("title") or "").strip().lower()
    except Exception:
        pass
    return None

@bp.after_app_request
def _af_after_add_article(response):
    pv = getattr(_af_g, "_sh_pv", None)
    if pv:
        _af_g._sh_pv = None
        if response.status_code in (200, 201, 301, 302, 303):
            db = None
            try:
                sid = int(getattr(_af_g, "_sh_ps", 0))
                pm = int(getattr(_af_g, "_sh_pm", 0))
                wn = str(getattr(_af_g, "_sh_pn", "") or "").strip().lower()
                if sid > 0:
                    db = get_db(); _sv_ensure_schema(db)
                    cols = _sv_col_names(db, "items")
                    ncol = "name" if "name" in cols else ("title" if "title" in cols else None)
                    sql = f"SELECT id, {ncol} FROM items WHERE shop_id = ? AND id > ? ORDER BY id DESC LIMIT 10" if ncol else "SELECT id FROM items WHERE shop_id = ? AND id > ? ORDER BY id DESC LIMIT 10"
                    rows = db.execute(sql, (sid, pm)).fetchall()
                    tid = None
                    if rows:
                        if wn and ncol:
                            for r in rows:
                                if str(r[1] or "").strip().lower() == wn: tid = int(r[0]); break
                        if tid is None and len(rows) == 1: tid = int(rows[0][0])
                    if tid is not None:
                        now = _af_dt.now().strftime("%Y-%m-%d %H:%M"); codes = []
                        for v in pv:
                            lbl, qty = v["size"], int(v["qty"])
                            ex = db.execute("SELECT id, barcode_token FROM item_variants WHERE item_id = ? AND shop_id = ? AND UPPER(size_label) = ?", (tid, sid, lbl.upper())).fetchone()
                            if ex:
                                db.execute("UPDATE item_variants SET quantity = ?, updated_at = ? WHERE id = ? AND shop_id = ?", (qty, now, int(ex[0]), sid))
                                codes.append(f"{lbl}:{ex[1]}")
                            else:
                                tok = _sv_unique_token(db, sid, tid, lbl)
                                db.execute("INSERT INTO item_variants (item_id, shop_id, size_label, quantity, barcode_token, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?)", (tid, sid, lbl, qty, tok, now, now))
                                codes.append(f"{lbl}:{tok}")
                        tot = _sv_sync_parent_item(db, sid, tid); db.commit()
                        _af_flash(f"Created {len(codes)} size barcode(s) (Total: {tot}): " + ", ".join(codes), "success")
            except Exception as exc:
                if db is not None:
                    try: db.rollback()
                    except Exception: pass
                print(f"[ADD FORM SIZE SAVE ERROR] {exc}")
        return response
    try:
        if _af_req.method != "GET" or response.status_code != 200 or response.direct_passthrough or response.headers.get("Content-Encoding") or not _af_session.get("shop_id") or _af_req.path.startswith("/qr/"):
            return response
        if not (response.content_type or "").lower().startswith("text/html"):
            return response
        html = response.get_data(as_text=True)
        if "shSizeVarBox" in html: return response
        low = html.lower()
        if ("add single article" not in low) and ("/add_item" not in low) and not ("stock qty" in low and "article name" in low):
            return response
        new_html, n = _af_re.subn(r"</body\s*>", lambda m: _AF_WIDGET_HTML + m.group(0), html, count=1, flags=_af_re.I)
        response.set_data(new_html if n else (html + _AF_WIDGET_HTML))
    except Exception:
        pass
    return response
# SH_ADD_FORM_VARIANTS_END

# SH_POS_BILLING_START
import csv as _pos_csv, io as _pos_io, math as _pos_math, random as _pos_rand, re as _pos_re, string as _pos_str
from datetime import datetime as _pos_dt, timedelta as _pos_td, timezone as _pos_tz
from flask import Response as _pos_Response, redirect as _pos_redirect, render_template_string as _pos_rts, request as _pos_req, session as _pos_session

_POS_SCHEMA_READY = False
_POS_IST = _pos_tz(_pos_td(hours=5, minutes=30))
_POS_LOW_STOCK = 3

def _pos_now(): return _pos_dt.now(_POS_IST)
def _pos_pmode(r):
    v = str(r or "Cash").strip().lower()
    return {"upi": "UPI", "card": "Card", "other": "Other"}.get(v, "Cash")
def _pos_num(v, d=0.0):
    try: x = float(v); return x if _pos_math.isfinite(x) else d
    except (TypeError, ValueError): return d
def _pos_fmt(v):
    x = _pos_num(v, 0.0)
    return str(int(round(x))) if abs(x - round(x)) < 0.005 else f"{x:.2f}"
def _pos_csv_s(v):
    t = str(v if v is not None else "")
    return ("'" + t) if t and t[0] in ("=", "+", "-", "@", "\t", "\r") else t
def _pos_disp(dt_str):
    r = str(dt_str or "").strip()
    for f in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"):
        try: d = _pos_dt.strptime(r[:19], f); return d.strftime("%I:%M:%S %p"), d.strftime("%d %b %Y"), d.strftime("%d %b %Y, %I:%M %p")
        except ValueError: pass
    return r[11:19] if len(r) >= 19 else r, r[:10], r

def _pos_init_schema(db):
    db.execute("""CREATE TABLE IF NOT EXISTS pos_bills (
        id INTEGER PRIMARY KEY AUTOINCREMENT, shop_id INTEGER NOT NULL, bill_no TEXT NOT NULL,
        customer_name TEXT DEFAULT 'Walk-in Customer', customer_phone TEXT DEFAULT '',
        payment_mode TEXT NOT NULL DEFAULT 'Cash', subtotal REAL NOT NULL DEFAULT 0,
        discount REAL NOT NULL DEFAULT 0, grand_total REAL NOT NULL DEFAULT 0,
        total_items INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL, created_date TEXT NOT NULL,
        UNIQUE(shop_id, bill_no))""")
    db.execute("""CREATE TABLE IF NOT EXISTS sales_history (
        id INTEGER PRIMARY KEY AUTOINCREMENT, shop_id INTEGER NOT NULL, bill_id INTEGER,
        bill_no TEXT DEFAULT '', item_id INTEGER, variant_id INTEGER, item_name TEXT NOT NULL,
        size_label TEXT DEFAULT '', barcode_code TEXT DEFAULT '', qty INTEGER NOT NULL DEFAULT 1,
        unit_price REAL NOT NULL DEFAULT 0, line_total REAL NOT NULL DEFAULT 0,
        payment_mode TEXT NOT NULL DEFAULT 'Cash', customer_name TEXT DEFAULT 'Walk-in Customer',
        sale_type TEXT NOT NULL DEFAULT 'POS', sold_at TEXT NOT NULL, sold_date TEXT NOT NULL, sold_time TEXT NOT NULL)""")
    db.execute("CREATE INDEX IF NOT EXISTS idx_pos_bills_sd ON pos_bills(shop_id, created_date)")
    db.execute("CREATE INDEX IF NOT EXISTS idx_sales_hist_sd ON sales_history(shop_id, sold_date)")
    db.commit()

try:
    from core.db import register_schema_init as _pos_reg
    _pos_reg(_pos_init_schema)
except Exception:
    pass

def _pos_ensure_schema(db, force=False):
    global _POS_SCHEMA_READY
    if _POS_SCHEMA_READY and not force: return
    try: _pos_init_schema(db); _POS_SCHEMA_READY = True
    except Exception:
        try: db.rollback()
        except Exception: pass
        raise

def _pos_next_bill(db, shop_id, now_dt):
    ymd = now_dt.strftime("%Y%m%d")
    lr = db.execute("SELECT id FROM pos_bills WHERE shop_id = ? ORDER BY id DESC LIMIT 1", (int(shop_id),)).fetchone()
    seq = (int(lr[0]) if lr else 0) + 1
    for off in range(6):
        c = f"SH{int(shop_id)}-{ymd}-{seq + off:04d}"
        if not db.execute("SELECT id FROM pos_bills WHERE shop_id = ? AND bill_no = ? LIMIT 1", (int(shop_id), c)).fetchone(): return c
    sfx = "".join(_pos_rand.choice(_pos_str.ascii_uppercase + _pos_str.digits) for _ in range(4))
    return f"SH{int(shop_id)}-{ymd}-{sfx}"

def _pos_execute_sell_with_log():
    sid = _pos_session.get("shop_id")
    pm = _pos_pmode((_pos_req.get_json(silent=True) or {}).get("payment_mode") or _pos_req.form.get("payment_mode") or "Cash")
    resp = _sv_execute_sell()
    db = None
    try:
        if resp.status_code != 200 or not sid: return resp
        d = resp.get_json(silent=True) or {}
        if not d.get("ok"): return resp
        sid = int(sid); db = get_db(); _pos_ensure_schema(db); cols = _sv_col_names(db, "items")
        iid = int(d["item_id"]); vid = int(d["variant_id"]) if d.get("variant_id") is not None else None
        price = 0.0
        if "price" in cols:
            pr = db.execute("SELECT price FROM items WHERE id = ? AND shop_id = ?", (iid, sid)).fetchone()
            price = max(0.0, _pos_num(pr[0] if pr else 0, 0.0))
        bcode = str(d.get("barcode_token") or "")
        if not bcode and "qr_token" in cols:
            tr = db.execute("SELECT qr_token FROM items WHERE id = ? AND shop_id = ?", (iid, sid)).fetchone()
            bcode = str(tr[0] or "") if tr else ""
        nd = _pos_now()
        db.execute("INSERT INTO sales_history (shop_id,bill_id,bill_no,item_id,variant_id,item_name,size_label,barcode_code,qty,unit_price,line_total,payment_mode,customer_name,sale_type,sold_at,sold_date,sold_time) VALUES (?,NULL,'',?,?,?,?,?,1,?,?,?,'Walk-in Customer','QUICK',?,?,?)",
                   (sid, iid, vid, str(d.get("item_name") or f"Item #{iid}"), str(d.get("size_label") or ""), bcode, round(price, 2), round(price, 2), pm, nd.strftime("%Y-%m-%d %H:%M:%S"), nd.strftime("%Y-%m-%d"), nd.strftime("%H:%M:%S")))
        db.commit(); d["unit_price"] = round(price, 2); d["history_logged"] = True
        return _sv_json(d, 200)
    except Exception:
        if db is not None:
            try: db.rollback()
            except Exception: pass
        return resp

@bp.route("/api/pos/lookup")
def _pos_api_lookup():
    sid = _pos_session.get("shop_id")
    if not sid: return _sv_json({"ok": False, "message": "Login required."}, 401)
    sid = int(sid); raw = str(_pos_req.args.get("code") or "").strip()
    if not raw: return _sv_json({"ok": False, "message": "Enter a barcode."}, 400)
    db = get_db(); _sv_ensure_schema(db); cols = _sv_col_names(db, "items")
    v, it, cl = _sv_find_variant_and_item(db, sid, raw, cols)
    if v and it:
        q = max(0, int(float(v.get("quantity") or 0)))
        return _sv_json({"ok": True, "item_id": int(it["id"]), "variant_id": int(v["id"]), "name": str(it.get("name") or it.get("title") or f"Item #{it['id']}"), "size_label": str(v.get("size_label") or ""), "barcode_code": str(v.get("barcode_token") or ""), "price": round(max(0.0, _pos_num(it.get("price", 0))), 2), "stock_qty": q})
    if not it: return _sv_json({"ok": False, "message": f"Code '{cl}' not found."}, 404)
    iid = int(it["id"]); nm = str(it.get("name") or it.get("title") or f"Item #{iid}"); pr = round(max(0.0, _pos_num(it.get("price", 0))), 2)
    evs = _sv_get_item_variants(db, sid, iid)
    if evs:
        return _sv_json({"ok": False, "needs_size": True, "item_id": iid, "item_name": nm, "price": pr, "message": f"'{nm}' tracks separate sizes. Pick exact size:", "variants": [{"id": int(x["id"]), "size_label": str(x["size_label"]), "quantity": max(0, int(float(x.get("quantity") or 0))), "barcode_token": str(x.get("barcode_token") or ""), "price": pr} for x in evs]})
    qc = "quantity" if "quantity" in cols else ("qty" if "qty" in cols else None)
    return _sv_json({"ok": True, "item_id": iid, "variant_id": None, "name": nm, "size_label": str(it.get("size") or ""), "barcode_code": str(it.get("qr_token") or f"KK{sid}-{iid}"), "price": pr, "stock_qty": max(0, int(float(it.get(qc) or 0))) if qc else 0})

@bp.route("/api/pos/items")
def _pos_api_items():
    sid = _pos_session.get("shop_id")
    if not sid: return _sv_json({"ok": False, "message": "Login required."}, 401)
    sid = int(sid); q = str(_pos_req.args.get("q") or "").strip().lower()
    db = get_db(); _sv_ensure_schema(db); vmap = _sv_find_item_variants_map(db, sid); out = []
    for r in db.execute("SELECT * FROM items WHERE shop_id = ? ORDER BY id DESC LIMIT 120", (sid,)).fetchall():
        it = dict(r); iid = int(it["id"]); nm = str(it.get("name") or it.get("title") or f"Item #{iid}"); pr = round(max(0.0, _pos_num(it.get("price", 0))), 2)
        vs = vmap.get(iid) or []
        if vs:
            for v in vs:
                if q and q not in f"{iid} {nm} {v['size_label']} {v['barcode_token']}".lower(): continue
                out.append({"item_id": iid, "variant_id": int(v["id"]), "name": nm, "size_label": str(v["size_label"]), "barcode_code": str(v["barcode_token"]), "price": pr, "stock_qty": max(0, int(float(v.get("quantity") or 0)))})
        else:
            tok = str(it.get("qr_token") or f"KK{sid}-{iid}")
            if q and q not in f"{iid} {nm} {it.get('size') or ''} {tok}".lower(): continue
            out.append({"item_id": iid, "variant_id": None, "name": nm, "size_label": str(it.get("size") or ""), "barcode_code": tok, "price": pr, "stock_qty": max(0, int(float(it.get("quantity") or it.get("qty") or 0)))})
        if len(out) >= 24: break
    return _sv_json({"ok": True, "items": out[:24]})

@bp.route("/api/pos/checkout", methods=["POST"])
def _pos_api_checkout():
    sid = _pos_session.get("shop_id")
    if not sid: return _sv_json({"ok": False, "message": "Login required."}, 401)
    sid = int(sid); pay = _pos_req.get_json(silent=True) or {}; raw = pay.get("items") or []
    if not isinstance(raw, list) or not raw: return _sv_json({"ok": False, "message": "Cart is empty."}, 400)
    cname = str(pay.get("customer_name") or "").strip()[:80] or "Walk-in Customer"
    cphone = "".join(c for c in str(pay.get("customer_phone") or "") if c.isdigit())[:15]
    pm = _pos_pmode(pay.get("payment_mode")); disc = round(max(0.0, _pos_num(pay.get("discount", 0))), 2)
    merged, order = {}, []
    for e in raw[:100]:
        try: iid = int(e.get("item_id")); qty = int(e.get("qty", 1))
        except (TypeError, ValueError): return _sv_json({"ok": False, "message": "Invalid item/qty."}, 400)
        if qty <= 0: return _sv_json({"ok": False, "message": "Qty must be >= 1."}, 400)
        vr = e.get("variant_id"); vid = int(vr) if (vr is not None and str(vr).strip() != "") else None
        po = round(_pos_num(e.get("unit_price"), -1.0), 2) if e.get("unit_price") not in (None, "") else None
        if po is not None and po < 0: return _sv_json({"ok": False, "message": "Negative price invalid."}, 400)
        k = (iid, vid)
        if k in merged: merged[k]["qty"] += qty; merged[k]["po"] = po if po is not None else merged[k]["po"]
        else: merged[k] = {"iid": iid, "vid": vid, "qty": qty, "po": po}; order.append(k)
    db = get_db()
    try:
        _sv_ensure_schema(db); _pos_ensure_schema(db); cols = _sv_col_names(db, "items")
        qc = "quantity" if "quantity" in cols else ("qty" if "qty" in cols else None)
        prep, sub, tot_i = [], 0.0, 0
        for k in order:
            en = merged[k]; ir = db.execute("SELECT * FROM items WHERE id = ? AND shop_id = ?", (en["iid"], sid)).fetchone()
            if not ir: return _sv_json({"ok": False, "message": f"Product #{en['iid']} not found."}, 404)
            it = dict(ir); nm = str(it.get("name") or it.get("title") or f"Item #{en['iid']}")
            up = round(max(0.0, _pos_num(it.get("price", 0))), 2) if en["po"] is None else en["po"]
            if en["vid"] is not None:
                vr = db.execute("SELECT * FROM item_variants WHERE id = ? AND item_id = ? AND shop_id = ?", (en["vid"], en["iid"], sid)).fetchone()
                if not vr: return _sv_json({"ok": False, "message": f"Size not found for '{nm}'."}, 404)
                vd = dict(vr); av = max(0, int(float(vd.get("quantity") or 0)))
                if av < en["qty"]: return _sv_json({"ok": False, "message": f"Only {av} left for '{nm}' ({vd['size_label']})."}, 400)
                is_v, sz, bc = True, str(vd["size_label"]), str(vd["barcode_token"])
            else:
                if _sv_get_item_variants(db, sid, en["iid"]): return _sv_json({"ok": False, "needs_size": True, "message": f"Pick exact size for '{nm}'."}, 409)
                av = max(0, int(float(it.get(qc) or 0)))
                if av < en["qty"]: return _sv_json({"ok": False, "message": f"Only {av} left for '{nm}'."}, 400)
                is_v, sz, bc = False, str(it.get("size") or ""), str(it.get("qr_token") or f"KK{sid}-{en['iid']}")
            lt = round(up * en["qty"], 2); sub += lt; tot_i += en["qty"]
            prep.append({"iid": en["iid"], "vid": en["vid"], "is_v": is_v, "nm": nm, "sz": sz, "bc": bc, "qty": en["qty"], "up": up, "lt": lt, "av": av})
        sub = round(sub, 2)
        if disc > sub: return _sv_json({"ok": False, "message": "Discount exceeds subtotal."}, 400)
        grand = round(sub - disc, 2); nd = _pos_now(); cat = nd.strftime("%Y-%m-%d %H:%M:%S"); cdt = nd.strftime("%Y-%m-%d"); stm = nd.strftime("%H:%M:%S")
        bno = _pos_next_bill(db, sid, nd); touched, alerts = set(), []
        for ln in prep:
            if ln["is_v"]:
                cur = db.execute("UPDATE item_variants SET quantity = quantity - ?, updated_at = ? WHERE id = ? AND shop_id = ? AND COALESCE(quantity,0) >= ?", (ln["qty"], cat[:16], ln["vid"], sid, ln["qty"]))
                if getattr(cur, "rowcount", None) == 0: db.rollback(); return _sv_json({"ok": False, "message": f"Stock changed for '{ln['nm']}'. Retry."}, 409)
                nq = int(float(db.execute("SELECT quantity FROM item_variants WHERE id = ? AND shop_id = ?", (ln["vid"], sid)).fetchone()[0] or 0)); touched.add(ln["iid"])
            else:
                cur = db.execute(f"UPDATE items SET {qc} = {qc} - ? WHERE id = ? AND shop_id = ? AND COALESCE({qc},0) >= ?", (ln["qty"], ln["iid"], sid, ln["qty"]))
                if getattr(cur, "rowcount", None) == 0: db.rollback(); return _sv_json({"ok": False, "message": f"Stock changed for '{ln['nm']}'. Retry."}, 409)
                nq = int(float(db.execute(f"SELECT {qc} FROM items WHERE id = ? AND shop_id = ?", (ln["iid"], sid)).fetchone()[0] or 0))
                if "in_stock" in cols: db.execute("UPDATE items SET in_stock = ? WHERE id = ? AND shop_id = ?", (1 if nq > 0 else 0, ln["iid"], sid))
            if nq == 0: alerts.append(f"{ln['nm']}: OUT OF STOCK")
            elif nq <= _POS_LOW_STOCK: alerts.append(f"{ln['nm']}: {nq} left")
        for pid in touched: _sv_sync_parent_item(db, sid, pid)
        db.execute("INSERT INTO pos_bills (shop_id,bill_no,customer_name,customer_phone,payment_mode,subtotal,discount,grand_total,total_items,created_at,created_date) VALUES (?,?,?,?,?,?,?,?,?,?,?)", (sid, bno, cname, cphone, pm, sub, disc, grand, tot_i, cat, cdt))
        bid = int(db.execute("SELECT id FROM pos_bills WHERE shop_id = ? AND bill_no = ? LIMIT 1", (sid, bno)).fetchone()[0])
        rlines = []
        for ln in prep:
            db.execute("INSERT INTO sales_history (shop_id,bill_id,bill_no,item_id,variant_id,item_name,size_label,barcode_code,qty,unit_price,line_total,payment_mode,customer_name,sale_type,sold_at,sold_date,sold_time) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,'POS',?,?,?)", (sid, bid, bno, ln["iid"], ln["vid"], ln["nm"], ln["sz"], ln["bc"], ln["qty"], ln["up"], ln["lt"], pm, cname, cat, cdt, stm))
            rlines.append({"item_name": ln["nm"], "size_label": ln["sz"], "qty": ln["qty"], "unit_price": ln["up"], "line_total": ln["lt"]})
        db.commit()
        sr = db.execute("SELECT shop_name FROM shops WHERE id = ?", (sid,)).fetchone()
        return _sv_json({"ok": True, "bill": {"id": bid, "bill_no": bno, "shop_name": str(sr[0]) if sr else "Shop House", "customer_name": cname, "customer_phone": cphone, "payment_mode": pm, "subtotal": sub, "discount": disc, "grand_total": grand, "total_items": tot_i, "created_at": cat, "created_display": _pos_disp(cat)[2]}, "lines": rlines, "low_stock_alerts": alerts})
    except Exception as exc:
        try: db.rollback()
        except Exception: pass
        return _sv_json({"ok": False, "message": f"Server error: {exc}"}, 500)

@bp.route("/api/pos/bill/<bill_no>")
def _pos_api_bill(bill_no):
    sid = _pos_session.get("shop_id")
    if not sid: return _sv_json({"ok": False, "message": "Login required."}, 401)
    sid = int(sid); db = get_db(); _pos_ensure_schema(db)
    br = db.execute("SELECT * FROM pos_bills WHERE shop_id = ? AND bill_no = ? LIMIT 1", (sid, str(bill_no).strip())).fetchone()
    if not br: return _sv_json({"ok": False, "message": "Bill not found."}, 404)
    bill = dict(br); sr = db.execute("SELECT shop_name FROM shops WHERE id = ?", (sid,)).fetchone()
    bill["shop_name"] = str(sr[0]) if sr else "Shop House"; bill["created_display"] = _pos_disp(bill.get("created_at", ""))[2]
    lines = [{"item_name": str(r[0]), "size_label": str(r[1]), "qty": int(r[2]), "unit_price": round(_pos_num(r[3]), 2), "line_total": round(_pos_num(r[4]), 2)} for r in db.execute("SELECT item_name,size_label,qty,unit_price,line_total FROM sales_history WHERE shop_id = ? AND bill_id = ? ORDER BY id ASC", (sid, int(bill["id"]))).fetchall()]
    return _sv_json({"ok": True, "bill": bill, "lines": lines})

def _pos_totals(db, sid, df):
    if df == "all":
        br = db.execute("SELECT payment_mode, grand_total FROM pos_bills WHERE shop_id = ?", (sid,)).fetchall()
        qr = db.execute("SELECT payment_mode, line_total FROM sales_history WHERE shop_id = ? AND sale_type = 'QUICK'", (sid,)).fetchall()
        ur = db.execute("SELECT COALESCE(SUM(qty),0) FROM sales_history WHERE shop_id = ?", (sid,)).fetchone()
    else:
        br = db.execute("SELECT payment_mode, grand_total FROM pos_bills WHERE shop_id = ? AND created_date = ?", (sid, df)).fetchall()
        qr = db.execute("SELECT payment_mode, line_total FROM sales_history WHERE shop_id = ? AND sale_type = 'QUICK' AND sold_date = ?", (sid, df)).fetchall()
        ur = db.execute("SELECT COALESCE(SUM(qty),0) FROM sales_history WHERE shop_id = ? AND sold_date = ?", (sid, df)).fetchone()
    mt, rev = {"Cash": 0.0, "UPI": 0.0, "Card": 0.0, "Other": 0.0}, 0.0
    for r in list(br) + list(qr):
        v = _pos_num(r[1]); mt[_pos_pmode(r[0])] += v; rev += v
    return {"rev": round(rev, 2), "units": int(float(ur[0] or 0)) if ur else 0, "bills": len(br) + len(qr), "cash": round(mt["Cash"], 2), "upi": round(mt["UPI"], 2)}

@bp.route("/api/sales/history")
def _pos_api_hist():
    sid = _pos_session.get("shop_id")
    if not sid: return _sv_json({"ok": False, "message": "Login required."}, 401)
    sid = int(sid); today = _pos_now().strftime("%Y-%m-%d")
    dp = str(_pos_req.args.get("date") or "today").strip().lower()
    sel = today if (dp == "today" or not dp) else ("all" if dp == "all" else dp[:10])
    db = get_db(); _pos_ensure_schema(db)
    tt = _pos_totals(db, sid, today); st = tt if sel == today else _pos_totals(db, sid, sel)
    rows = db.execute("SELECT * FROM sales_history WHERE shop_id = ? ORDER BY id DESC LIMIT 60", (sid,)).fetchall() if sel == "all" else db.execute("SELECT * FROM sales_history WHERE shop_id = ? AND sold_date = ? ORDER BY id DESC LIMIT 60", (sid, sel)).fetchall()
    sales = []
    for r in rows:
        d = dict(r); td, dd, _ = _pos_disp(d.get("sold_at", ""))
        sales.append({"id": int(d["id"]), "bill_no": str(d.get("bill_no") or ""), "item_name": str(d.get("item_name") or ""), "size_label": str(d.get("size_label") or ""), "qty": int(d.get("qty") or 1), "unit_price": round(_pos_num(d.get("unit_price")), 2), "line_total": round(_pos_num(d.get("line_total")), 2), "payment_mode": str(d.get("payment_mode") or "Cash"), "sale_type": str(d.get("sale_type") or "POS"), "time_display": td, "date_display": dd})
    return _sv_json({"ok": True, "summary": {"today_revenue": tt["rev"], "today_units": tt["units"], "today_bills": tt["bills"], "cash_total": st["cash"], "upi_total": st["upi"]}, "sales": sales})

@bp.route("/api/sales/export.csv")
def _pos_api_csv():
    sid = _pos_session.get("shop_id")
    if not sid: return _pos_redirect("/login")
    sid = int(sid); today = _pos_now().strftime("%Y-%m-%d"); dp = str(_pos_req.args.get("date") or "today").strip().lower()
    db = get_db(); _pos_ensure_schema(db)
    if dp == "all":
        rows = db.execute("SELECT * FROM sales_history WHERE shop_id = ? ORDER BY id DESC", (sid,)).fetchall()
        fn = f"sales_all_{today}.csv"
    else:
        sel = today if dp == "today" else (_pos_re.sub(r"[^0-9-]", "", dp)[:10] or today)
        rows = db.execute("SELECT * FROM sales_history WHERE shop_id = ? AND sold_date = ? ORDER BY id DESC", (sid, sel)).fetchall()
        fn = f"sales_{sel}.csv"
    buf = _pos_io.StringIO(); w = _pos_csv.writer(buf)
    w.writerow(["Date", "Time", "Bill No", "Type", "Product", "Size", "Barcode", "Qty", "Price", "Total", "Payment", "Customer"])
    for r in rows:
        d = dict(r)
        w.writerow([_pos_csv_s(d.get("sold_date")), _pos_csv_s(_pos_disp(d.get("sold_at"))[0]), _pos_csv_s(d.get("bill_no")), _pos_csv_s(d.get("sale_type")), _pos_csv_s(d.get("item_name")), _pos_csv_s(d.get("size_label")), _pos_csv_s(d.get("barcode_code")), int(d.get("qty") or 1), _pos_fmt(d.get("unit_price")), _pos_fmt(d.get("line_total")), _pos_csv_s(d.get("payment_mode")), _pos_csv_s(d.get("customer_name"))])
    resp = _pos_Response("\ufeff" + buf.getvalue(), mimetype="text/csv; charset=utf-8")
    resp.headers["Content-Disposition"] = f'attachment; filename="{fn}"'
    return resp

_POS_RCPT_HTML = """<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Receipt {{ bill.bill_no }}</title>
<style>body{margin:0;padding:16px;background:#f0f9ff;font-family:system-ui,sans-serif}.r{max-width:380px;margin:0 auto;background:#fff;border:1.5px solid #bae6fd;border-radius:10px;padding:16px}h1{margin:0;font-size:1.2rem;color:#1e3a8a;text-align:center}.m{font-size:.82rem;color:#475569;text-align:center}.d{border-top:1.5px dashed #94a3b8;margin:10px 0}table{width:100%;border-collapse:collapse;font-size:.85rem}th,td{padding:5px 3px;border-bottom:1px solid #f1f5f9}.n{text-align:right}.t{display:flex;justify-content:space-between;margin:4px 0}.g{font-size:1.15rem;font-weight:800;color:#15803d}@media print{body{background:#fff;padding:0}.r{border:none}.no-print{display:none!important}}</style></head>
<body><div class="r"><h1>{{ shop_name }}</h1><div class="m"><strong>{{ bill.bill_no }}</strong> | {{ cdisp }}</div><div class="m">{{ bill.customer_name }} | {{ bill.payment_mode }}</div><div class="d"></div>
<table><thead><tr><th style="text-align:left">Product</th><th class="n">Qty</th><th class="n">Price</th><th class="n">Total</th></tr></thead><tbody>{% for l in lines %}<tr><td>{{ l.n }}{% if l.s %} ({{ l.s }}){% endif %}</td><td class="n">{{ l.q }}</td><td class="n">&#8377;{{ l.p }}</td><td class="n"><strong>&#8377;{{ l.t }}</strong></td></tr>{% endfor %}</tbody></table>
<div class="d"></div><div class="t"><span>Subtotal ({{ bill.total_items }} pcs)</span><span>&#8377;{{ sub }}</span></div>{% if bill.discount>0 %}<div class="t"><span>Discount</span><span>-&#8377;{{ disc }}</span></div>{% endif %}<div class="t g"><span>Grand Total</span><span>&#8377;{{ grd }}</span></div><div class="d"></div><div class="m">Thank you!</div>
<div class="no-print" style="text-align:center;margin-top:12px"><button onclick="window.print()" style="padding:9px 14px;border:none;border-radius:8px;background:#1e3a8a;color:#fff;font-weight:700">Print</button> <a href="/qr/scan" style="padding:9px 14px;border-radius:8px;background:#e2e8f0;color:#0f172a;text-decoration:none;font-weight:700">Back</a></div></div></body></html>"""

@bp.route("/pos/receipt/<bill_no>")
def _pos_receipt_page(bill_no):
    sid = _pos_session.get("shop_id")
    if not sid: return _pos_redirect("/login")
    sid = int(sid); db = get_db(); _pos_ensure_schema(db)
    br = db.execute("SELECT * FROM pos_bills WHERE shop_id = ? AND bill_no = ? LIMIT 1", (sid, str(bill_no).strip())).fetchone()
    if not br: return _pos_Response("Receipt not found.", status=404)
    bill = dict(br); sr = db.execute("SELECT shop_name FROM shops WHERE id = ?", (sid,)).fetchone()
    lines = [{"n": r[0], "s": r[1], "q": r[2], "p": _pos_fmt(r[3]), "t": _pos_fmt(r[4])} for r in db.execute("SELECT item_name,size_label,qty,unit_price,line_total FROM sales_history WHERE shop_id = ? AND bill_id = ? ORDER BY id ASC", (sid, int(bill["id"]))).fetchall()]
    return _pos_rts(_POS_RCPT_HTML, shop_name=str(sr[0]) if sr else "Shop House", bill=bill, lines=lines, cdisp=_pos_disp(bill.get("created_at", ""))[2], sub=_pos_fmt(bill["subtotal"]), disc=_pos_fmt(bill["discount"]), grd=_pos_fmt(bill["grand_total"]))
# SH_POS_BILLING_END


# SH_BLINKIT_STOCK_START
import math as _bs_math
import re as _bs_re
from datetime import datetime as _bs_dt

from flask import (
    Response as _bs_Response,
    jsonify as _bs_jsonify,
    redirect as _bs_redirect,
    render_template_string as _bs_rts,
    request as _bs_req,
    session as _bs_session,
)

_BS_LOW_STOCK = 3
_BS_C128_JSON = '["212222", "222122", "222221", "121223", "121322", "131222", "122213", "122312", "132212", "221213", "221312", "231212", "112232", "122132", "122231", "113222", "123122", "123221", "223211", "221132", "221231", "213212", "223112", "312131", "311222", "321122", "321221", "312212", "322112", "322211", "212123", "212321", "232121", "111323", "131123", "131321", "112313", "132113", "132311", "211313", "231113", "231311", "112133", "112331", "132131", "113123", "113321", "133121", "313121", "211331", "231131", "213113", "213311", "213131", "311123", "311321", "331121", "312113", "312311", "332111", "314111", "221411", "431111", "111224", "111422", "121124", "121421", "141122", "141221", "112214", "112412", "122114", "122411", "142112", "142211", "241211", "221114", "413111", "241112", "134111", "111242", "121142", "121241", "114212", "124112", "124211", "411212", "421112", "421211", "212141", "214121", "412121", "111143", "111341", "131141", "114113", "114311", "411113", "411311", "113141", "114131", "311141", "411131", "211412", "211214", "211232", "2331112"]'


def _bs_col_names(db, table_name):
    cols = set()
    try:
        rows = db.execute(f"PRAGMA table_info({table_name})").fetchall()
    except Exception:
        try: db.rollback()
        except Exception: pass
        return cols
    for r in rows:
        try: cols.add(str(r[1]).lower())
        except Exception:
            try: cols.add(str(r["name"]).lower())
            except Exception: pass
    return cols


def _bs_has_table(db, table_name):
    return len(_bs_col_names(db, table_name)) > 0


def _bs_safe_num(val, default=0.0):
    try:
        x = float(val)
        return x if _bs_math.isfinite(x) else default
    except (TypeError, ValueError):
        return default


def _bs_fmt_price(val):
    x = _bs_safe_num(val, 0.0)
    return str(int(round(x))) if abs(x - round(x)) < 0.005 else f"{x:.2f}"


def _bs_img_url(fn):
    raw = str(fn or "").strip()
    if not raw: return ""
    if raw.startswith("http://") or raw.startswith("https://") or raw.startswith("/"):
        return raw
    return "/uploads/" + raw


def _bs_json(payload, code=200):
    resp = _bs_jsonify(payload)
    resp.status_code = code
    resp.headers["Cache-Control"] = "no-store"
    return resp


def _bs_lookup_code(db, shop_id, raw_code):
    cols = _bs_col_names(db, "items")
    code = _bs_re.sub(r"^#+", "", str(raw_code or "").strip().strip('"').strip("'").replace("*", "")).strip()
    if not code:
        return None, None, ""
    if "_sv_find_variant_and_item" in globals():
        try:
            if _bs_has_table(db, "item_variants"):
                return _sv_find_variant_and_item(db, shop_id, code, cols)
        except Exception:
            try: db.rollback()
            except Exception: pass
    m_kk = _bs_re.match(r"^(?:KK|SH)\d+-(\d+)$", code, flags=_bs_re.I)
    if m_kk:
        r = db.execute("SELECT * FROM items WHERE id = ? AND shop_id = ?", (int(m_kk.group(1)), shop_id)).fetchone()
        if r: return None, dict(r), code
    if code.isdigit():
        r = db.execute("SELECT * FROM items WHERE id = ? AND shop_id = ?", (int(code), shop_id)).fetchone()
        if r: return None, dict(r), code
    return None, None, code


@bp.route("/api/blinkit/lookup")
def _bs_api_lookup():
    sid = _bs_session.get("shop_id")
    if not sid:
        return _bs_json({"ok": False, "message": "Session expired. Please login as shop owner."}, 401)
    sid = int(sid)
    raw = str(_bs_req.args.get("code") or "").strip()
    if not raw:
        return _bs_json({"ok": False, "message": "Empty barcode."}, 400)
    db = get_db()
    cols = _bs_col_names(db, "items")
    variant, item, cleaned = _bs_lookup_code(db, sid, raw)
    if variant is not None and item is not None:
        qty = max(0, int(_bs_safe_num(variant.get("quantity"), 0)))
        price = round(max(0.0, _bs_safe_num(item.get("price"), 0)), 2)
        name = str(item.get("name") or item.get("title") or f"Item #{item['id']}")
        return _bs_json({"ok": True, "recognized": True, "mode": "variant", "item_id": int(item["id"]), "variant_id": int(variant["id"]), "name": name, "size_label": str(variant.get("size_label") or ""), "barcode_code": str(variant.get("barcode_token") or cleaned), "price": price, "stock_qty": qty, "out_of_stock": qty <= 0, "low_stock": 0 < qty <= _BS_LOW_STOCK})
    if item is None:
        return _bs_json({"ok": False, "recognized": False, "message": f"Code '{cleaned}' is not in your shop."}, 404)
    iid = int(item["id"])
    name = str(item.get("name") or item.get("title") or f"Item #{iid}")
    price = round(max(0.0, _bs_safe_num(item.get("price"), 0)), 2)
    if _bs_has_table(db, "item_variants") and "_sv_get_item_variants" in globals():
        evs = _sv_get_item_variants(db, sid, iid)
        if evs:
            total_v = sum(max(0, int(_bs_safe_num(x.get("quantity"), 0))) for x in evs)
            return _bs_json({"ok": False, "recognized": True, "needs_size": True, "item_id": iid, "item_name": name, "name": name, "price": price, "stock_qty": total_v, "out_of_stock": total_v <= 0, "barcode_code": str(item.get("qr_token") or f"KK{sid}-{iid}"), "variants": [{"id": int(x["id"]), "size_label": str(x.get("size_label") or ""), "quantity": max(0, int(_bs_safe_num(x.get("quantity"), 0))), "barcode_token": str(x.get("barcode_token") or ""), "price": price} for x in evs]}, 200)
    qcol = "quantity" if "quantity" in cols else ("qty" if "qty" in cols else None)
    qty = max(0, int(_bs_safe_num(item.get(qcol), 0))) if qcol else 0
    in_st = int(_bs_safe_num(item.get("in_stock"), 1)) if "in_stock" in cols else (1 if qty > 0 else 0)
    is_oos = (qty <= 0 or in_st == 0)
    return _bs_json({"ok": True, "recognized": True, "mode": "item", "item_id": iid, "variant_id": None, "name": name, "size_label": str(item.get("size") or "") if "size" in cols else "", "barcode_code": str(item.get("qr_token") or f"KK{sid}-{iid}") if "qr_token" in cols else f"KK{sid}-{iid}", "price": price, "stock_qty": qty, "out_of_stock": is_oos, "low_stock": (not is_oos and qty <= _BS_LOW_STOCK)})


def _bs_build_stock_overview(db, shop_id):
    cols = _bs_col_names(db, "items")
    qcol = "quantity" if "quantity" in cols else ("qty" if "qty" in cols else None)
    vmap = {}
    if _bs_has_table(db, "item_variants"):
        for vr in db.execute("SELECT * FROM item_variants WHERE shop_id = ?", (shop_id,)).fetchall():
            vd = dict(vr)
            vmap.setdefault(int(vd["item_id"]), []).append(vd)
        if "_sv_sort_key" in globals():
            for iid in vmap:
                vmap[iid].sort(key=_sv_sort_key)
    rows = db.execute("SELECT * FROM items WHERE shop_id = ? ORDER BY id DESC", (shop_id,)).fetchall()
    items, ta, aa, oa, la, pa, tq = [], 0, 0, 0, 0, 0, 0
    for r in rows:
        it = dict(r)
        iid = int(it["id"])
        name = str(it.get("name") or it.get("title") or f"Item #{iid}")
        cat = str(it.get("category") or "") if "category" in cols else ""
        price = round(max(0.0, _bs_safe_num(it.get("price"), 0)), 2)
        img_url = _bs_img_url(it.get("image_filename") or "") if "image_filename" in cols else ""
        vs = vmap.get(iid) or []
        vout, oos_sz = [], []
        if vs:
            total_qty = 0
            for v in vs:
                vq = max(0, int(_bs_safe_num(v.get("quantity"), 0)))
                sz = str(v.get("size_label") or "")
                total_qty += vq
                if vq <= 0: oos_sz.append(sz)
                vout.append({"id": int(v["id"]), "size_label": sz, "quantity": vq, "barcode_token": str(v.get("barcode_token") or ""), "is_oos": vq <= 0})
            is_oos = (total_qty <= 0)
            sz_txt = ", ".join(v["size_label"] for v in vout)
        else:
            total_qty = max(0, int(_bs_safe_num(it.get(qcol), 0))) if qcol else 0
            in_st = int(_bs_safe_num(it.get("in_stock"), 1)) if "in_stock" in cols else (1 if total_qty > 0 else 0)
            is_oos = (total_qty <= 0 or in_st == 0)
            sz_txt = str(it.get("size") or "") if "size" in cols else ""
        is_low = (not is_oos and 0 < total_qty <= _BS_LOW_STOCK)
        has_part = (not is_oos and len(oos_sz) > 0)
        ta += 1; tq += total_qty
        if is_oos: oa += 1
        else: aa += 1
        if is_low: la += 1
        if has_part: pa += 1
        items.append({"id": iid, "name": name, "category": cat, "price": price, "price_fmt": _bs_fmt_price(price), "size": sz_txt, "image_url": img_url, "total_qty": total_qty, "is_oos": is_oos, "is_low": is_low, "has_partial_oos": has_part, "oos_sizes": oos_sz, "variants": vout})
    sr = db.execute("SELECT shop_name FROM shops WHERE id = ?", (shop_id,)).fetchone()
    return {"shop_name": str(sr[0]) if sr else str(_bs_session.get("shop_name") or "Shop House"), "summary": {"total_articles": ta, "available_articles": aa, "out_of_stock_articles": oa, "low_stock_articles": la, "partial_oos_articles": pa, "total_stock_qty": tq}, "items": items}


@bp.route("/api/stock/overview")
def _bs_api_stock_overview():
    sid = _bs_session.get("shop_id")
    if not sid: return _bs_json({"ok": False, "message": "Login required."}, 401)
    data = _bs_build_stock_overview(get_db(), int(sid))
    data["ok"] = True
    return _bs_json(data, 200)


@bp.route("/api/stock/restock", methods=["POST"])
def _bs_api_restock():
    sid = _bs_session.get("shop_id")
    if not sid: return _bs_json({"ok": False, "message": "Login required."}, 401)
    sid = int(sid)
    pay = _bs_req.get_json(silent=True) or {}
    try: item_id = int(pay.get("item_id"))
    except (TypeError, ValueError): return _bs_json({"ok": False, "message": "Invalid item_id."}, 400)
    vid_raw = pay.get("variant_id")
    variant_id = int(vid_raw) if (vid_raw is not None and str(vid_raw).strip() != "") else None
    has_set = ("set_qty" in pay and pay.get("set_qty") not in (None, ""))
    val = max(0, int(_bs_safe_num(pay.get("set_qty") if has_set else pay.get("add_qty", 1), 0)))
    db = get_db()
    try:
        cols = _bs_col_names(db, "items")
        qcol = "quantity" if "quantity" in cols else ("qty" if "qty" in cols else None)
        ir = db.execute("SELECT * FROM items WHERE id = ? AND shop_id = ?", (item_id, sid)).fetchone()
        if not ir: return _bs_json({"ok": False, "message": "Article not found."}, 404)
        it = dict(ir)
        name = str(it.get("name") or it.get("title") or f"Item #{item_id}")
        now_s = _bs_dt.now().strftime("%Y-%m-%d %H:%M")
        if variant_id is not None and _bs_has_table(db, "item_variants"):
            vr = db.execute("SELECT * FROM item_variants WHERE id = ? AND item_id = ? AND shop_id = ?", (variant_id, item_id, sid)).fetchone()
            if not vr: return _bs_json({"ok": False, "message": "Size variant not found."}, 404)
            vd = dict(vr)
            old_q = max(0, int(_bs_safe_num(vd.get("quantity"), 0)))
            new_q = val if has_set else (old_q + val)
            db.execute("UPDATE item_variants SET quantity = ?, updated_at = ? WHERE id = ? AND shop_id = ?", (new_q, now_s, variant_id, sid))
            new_total = _sv_sync_parent_item(db, sid, item_id) if "_sv_sync_parent_item" in globals() else new_q
            db.commit()
            return _bs_json({"ok": True, "item_id": item_id, "variant_id": variant_id, "new_qty": new_q, "total_qty": new_total, "message": f"Updated '{name}' [{vd.get('size_label')}]: {old_q} -> {new_q}"})
        old_q = max(0, int(_bs_safe_num(it.get(qcol), 0)))
        new_q = val if has_set else (old_q + val)
        sets, vals = [f"{qcol} = ?"], [new_q]
        if "in_stock" in cols: sets.append("in_stock = ?"); vals.append(1 if new_q > 0 else 0)
        if "updated_at" in cols: sets.append("updated_at = ?"); vals.append(now_s)
        vals.extend([item_id, sid])
        db.execute(f"UPDATE items SET {', '.join(sets)} WHERE id = ? AND shop_id = ?", tuple(vals))
        db.commit()
        return _bs_json({"ok": True, "item_id": item_id, "variant_id": None, "new_qty": new_q, "total_qty": new_q, "message": f"Updated '{name}' stock: {old_q} -> {new_q}"})
    except Exception as exc:
        try: db.rollback()
        except Exception: pass
        return _bs_json({"ok": False, "message": f"Server error: {exc}"}, 500)


_BS_STOCK_PAGE_HTML = """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Stock Status - {{ shop_name }}</title>
  <style>
    body { margin: 0; font-family: system-ui, -apple-system, Segoe UI, Roboto, sans-serif; background: #f0f9ff; color: #0f172a; }
    .wrap { max-width: 1040px; margin: 0 auto; padding: 14px; }
    .top { background: #fff; border: 1px solid #bae6fd; border-radius: 12px; padding: 14px; display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 10px; }
    .top h1 { margin: 0; font-size: 1.2rem; color: #1e3a8a; }
    .btns { display: flex; gap: 8px; flex-wrap: wrap; }
    .btn { display: inline-block; padding: 8px 12px; border-radius: 8px; text-decoration: none; font-size: 0.84rem; font-weight: 700; border: none; cursor: pointer; }
    .b-blue { background: #1e3a8a; color: #fff; }
    .b-sky { background: #0284c7; color: #fff; }
    .b-green { background: #15803d; color: #fff; }
    .b-light { background: #e2e8f0; color: #0f172a; }
    .kpis { display: grid; grid-template-columns: repeat(auto-fit, minmax(140px, 1fr)); gap: 9px; margin: 12px 0; }
    .kpi { background: #fff; border: 2px solid #cbd5e1; border-radius: 12px; padding: 11px 12px; text-decoration: none; color: #0f172a; display: block; }
    .kpi .l { font-size: 0.74rem; font-weight: 800; text-transform: uppercase; color: #475569; }
    .kpi .v { font-size: 1.5rem; font-weight: 900; margin-top: 2px; color: #1e3a8a; }
    .kpi.k-oos { border-color: #dc2626; background: #fef2f2; }
    .kpi.k-oos .v { color: #dc2626; }
    .kpi.k-in { border-color: #16a34a; background: #f0fdf4; }
    .kpi.k-in .v { color: #15803d; }
    .kpi.k-low { border-color: #f59e0b; background: #fffbeb; }
    .kpi.k-low .v { color: #b45309; }
    .kpi.active { box-shadow: 0 0 0 3px rgba(30, 58, 138, 0.2); }
    .grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(235px, 1fr)); gap: 12px; margin-top: 12px; }
    .card { background: #fff; border: 1.5px solid #cbd5e1; border-radius: 12px; overflow: hidden; display: flex; flex-direction: column; }
    .card.is-oos { border: 2.5px solid #dc2626; background: #fef2f2; }
    .pic-box { position: relative; height: 155px; background: #e2e8f0; display: flex; align-items: center; justify-content: center; overflow: hidden; }
    .pic-box img { width: 100%; height: 100%; object-fit: cover; }
    .card.is-oos .pic-box img { filter: grayscale(40%); opacity: 0.72; }
    .oos-banner { background: #dc2626; color: #ffffff; font-size: 1.08rem; font-weight: 900; letter-spacing: 0.08em; text-align: center; padding: 8px 6px; text-transform: uppercase; width: 100%; box-sizing: border-box; }
    .oos-stamp { position: absolute; left: 50%; top: 50%; transform: translate(-50%, -50%) rotate(-8deg); background: rgba(220, 38, 38, 0.94); color: #fff; border: 3px solid #fff; border-radius: 8px; padding: 8px 14px; font-size: 1.08rem; font-weight: 900; letter-spacing: 0.08em; white-space: nowrap; }
    .body { padding: 10px 12px; flex: 1; display: flex; flex-direction: column; gap: 5px; }
    .chip { display: inline-block; padding: 2px 7px; border-radius: 999px; font-size: 0.74rem; font-weight: 800; margin: 2px 3px 0 0; background: #e0f2fe; color: #0369a1; }
    .chip-oos { background: #dc2626; color: #fff; }
    .acts { display: flex; gap: 6px; flex-wrap: wrap; margin-top: auto; padding-top: 8px; }
    .toast { display: none; margin: 8px 0; padding: 9px 12px; border-radius: 8px; font-weight: 700; font-size: 0.88rem; }
  </style>
</head>
<body>
  <div class="wrap">
    <div class="top">
      <div><h1>Stock Status - {{ shop_name }}</h1><div style="font-size:0.84rem;color:#475569;">Tap any card below to filter stock.</div></div>
      <div class="btns">
        <a class="btn b-green" href="/qr/scan">Blinkit Auto-Scanner</a>
        <a class="btn b-sky" href="/qr/sizes">Manage Sizes</a>
        <a class="btn b-light" href="/dashboard">Dashboard</a>
      </div>
    </div>
    <div class="kpis">
      <a class="kpi {{ 'active' if flt == 'all' else '' }}" href="/qr/stock-status?filter=all"><div class="l">Total Articles</div><div class="v">{{ summary.total_articles }}</div></a>
      <a class="kpi k-in {{ 'active' if flt == 'in' else '' }}" href="/qr/stock-status?filter=in"><div class="l">Available Stock</div><div class="v">{{ summary.available_articles }}</div></a>
      <a class="kpi k-oos {{ 'active' if flt == 'out' else '' }}" href="/qr/stock-status?filter=out"><div class="l">Out of Stock</div><div class="v">{{ summary.out_of_stock_articles }}</div></a>
      <a class="kpi k-low {{ 'active' if flt == 'low' else '' }}" href="/qr/stock-status?filter=low"><div class="l">Low Stock (1-3)</div><div class="v">{{ summary.low_stock_articles }}</div></a>
      <a class="kpi" href="/qr/stock-status?filter=all"><div class="l">Total Stock Qty</div><div class="v">{{ summary.total_stock_qty }}</div></a>
    </div>
    <div id="stToast" class="toast"></div>
    {% if filtered %}
      <div class="grid">
        {% for it in filtered %}
          <div class="card {{ 'is-oos' if it.is_oos else '' }}">
            {% if it.is_oos %}<div class="oos-banner">OUT OF STOCK</div>{% endif %}
            <div class="pic-box">
              {% if it.image_url %}<img src="{{ it.image_url }}" alt="{{ it.name }}">{% else %}<span style="color:#64748b;font-weight:700;">No Photo</span>{% endif %}
              {% if it.is_oos %}<div class="oos-stamp">OUT OF STOCK</div>{% endif %}
            </div>
            <div class="body">
              <div style="font-size:0.96rem;font-weight:800;">{{ it.name }}</div>
              <div style="font-size:0.82rem;color:#475569;font-weight:600;">&#8377;{{ it.price_fmt }} | Qty: <strong>{{ it.total_qty }}</strong>{% if it.category %} | {{ it.category }}{% endif %}</div>
              {% if it.variants %}<div>{% for v in it.variants %}<span class="chip {{ 'chip-oos' if v.is_oos else '' }}">{{ v.size_label }}: {{ 'OUT OF STOCK' if v.is_oos else v.quantity }}</span>{% endfor %}</div>{% endif %}
              <div class="acts">
                {% if not it.variants %}
                  <button type="button" class="btn b-green" onclick="quickRestock({{ it.id }}, null, 5)">+5 Stock</button>
                  <button type="button" class="btn b-sky" onclick="quickRestock({{ it.id }}, null, 1)">+1</button>
                {% endif %}
                <a class="btn b-blue" href="/qr/sizes/{{ it.id }}">Manage Sizes</a>
              </div>
            </div>
          </div>
        {% endfor %}
      </div>
    {% else %}
      <div class="card" style="padding:20px;text-align:center;color:#475569;font-weight:700;">No articles in this filter.</div>
    {% endif %}
  </div>
  <script>
    function quickRestock(itemId, variantId, addQty) {
      fetch("/qr/api/stock/restock", {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ item_id: itemId, variant_id: variantId, add_qty: addQty })
      }).then(function (r) {
        return r.json();
      }).then(function (d) {
        var t = document.getElementById("stToast");
        t.style.display = "block";
        t.textContent = d.message || "Updated";
        t.style.background = d.ok ? "#dcfce7" : "#fee2e2";
        t.style.color = d.ok ? "#166534" : "#991b1b";
        if (d.ok) {
          setTimeout(function () {
            location.reload();
          }, 400);
        }
      });
    }
  </script>
</body>
</html>
"""


@bp.route("/stock-status")
def _bs_stock_status_page():
    sid = _bs_session.get("shop_id")
    if not sid: return _bs_redirect("/login")
    data = _bs_build_stock_overview(get_db(), int(sid))
    flt = str(_bs_req.args.get("filter") or "out").strip().lower()
    items = data["items"]
    if flt == "out": filtered = [x for x in items if x["is_oos"]]
    elif flt == "in": filtered = [x for x in items if not x["is_oos"]]
    elif flt == "low": filtered = [x for x in items if x["is_low"]]
    elif flt == "partial": filtered = [x for x in items if x["has_partial_oos"]]
    else: flt = "all"; filtered = items
    return _bs_rts(_BS_STOCK_PAGE_HTML, shop_name=data["shop_name"], summary=data["summary"], filtered=filtered, flt=flt)


_BS_SCAN_HTML = """<!-- SH_BLINKIT_CAM_START -->
<style>
  #shBlinkitBar { margin: 10px auto; max-width: 920px; padding: 12px; background: linear-gradient(135deg, #eff6ff 0%, #e0f2fe 100%); border: 2px solid #0284c7; border-radius: 14px; font-family: system-ui, -apple-system, Segoe UI, Roboto, sans-serif; text-align: center; }
  .sh-bk-open-btn { display: inline-flex; align-items: center; justify-content: center; gap: 8px; width: 100%; max-width: 440px; padding: 14px 18px; border: none; border-radius: 12px; background: #1e3a8a; color: #fff; font-size: 1.05rem; font-weight: 900; cursor: pointer; }
  .sh-bk-sub { display: flex; gap: 8px; flex-wrap: wrap; justify-content: center; margin-top: 9px; }
  .sh-bk-chip { padding: 7px 12px; border-radius: 8px; border: 1.5px solid #93c5fd; background: #fff; color: #1e3a8a; font-size: 0.83rem; font-weight: 800; cursor: pointer; text-decoration: none; }
  #shBkLastResult { display: none; margin-top: 10px; padding: 10px 12px; border-radius: 10px; font-weight: 800; font-size: 0.94rem; }
  #shBkOverlay { display: none; position: fixed; inset: 0; z-index: 10050; background: #020617; flex-direction: column; font-family: system-ui, sans-serif; }
  #shBkTopBar { display: flex; justify-content: space-between; align-items: center; padding: 12px 14px; background: rgba(15, 23, 42, 0.92); color: #fff; z-index: 3; }
  .sh-bk-ctrl { border: 1px solid rgba(255, 255, 255, 0.3); background: rgba(255, 255, 255, 0.14); color: #fff; border-radius: 9px; padding: 7px 12px; font-weight: 800; font-size: 0.84rem; cursor: pointer; }
  #shBkStage { position: relative; flex: 1; overflow: hidden; display: flex; align-items: center; justify-content: center; }
  #shBkVideo { position: absolute; inset: 0; width: 100%; height: 100%; object-fit: cover; }
  #shBkAim { position: relative; z-index: 2; width: min(88vw, 430px); height: clamp(135px, 25vh, 210px); border: 3px solid rgba(255, 255, 255, 0.9); border-radius: 16px; box-shadow: 0 0 0 9999px rgba(2, 6, 23, 0.45); overflow: hidden; }
  #shBkAim.locked-ok { border-color: #22c55e; box-shadow: 0 0 0 9999px rgba(2, 6, 23, 0.45), 0 0 28px rgba(34, 197, 94, 0.95); }
  #shBkAim.locked-oos { border-color: #ef4444; box-shadow: 0 0 0 9999px rgba(2, 6, 23, 0.45), 0 0 28px rgba(239, 68, 68, 0.95); }
  #shBkAim.locked-warn { border-color: #f59e0b; }
  #shBkLaser { position: absolute; left: 6%; right: 6%; height: 3px; background: linear-gradient(90deg, transparent, #38bdf8, #fff, #38bdf8, transparent); animation: shBkSweep 1.6s ease-in-out infinite; }
  @keyframes shBkSweep {
    0% { top: 10%; }
    50% { top: 88%; }
    100% { top: 10%; }
  }
  #shBkBadge { position: absolute; left: 50%; top: 16%; transform: translateX(-50%); z-index: 4; padding: 9px 16px; border-radius: 999px; background: rgba(15, 23, 42, 0.88); color: #fff; font-size: 0.92rem; font-weight: 900; white-space: nowrap; max-width: 92vw; overflow: hidden; text-overflow: ellipsis; }
  #shBkBotBar { padding: 12px 14px 18px; background: rgba(15, 23, 42, 0.94); color: #fff; display: flex; gap: 8px; flex-wrap: wrap; justify-content: center; align-items: center; z-index: 3; }
</style>
<script>
(function () {
  var C128_PATS = __C128_JS__;
  var PAT_NUMS = C128_PATS.map(function (st) {
    return st.split("").map(function (ch) {
      return parseInt(ch, 10);
    });
  });
  var STOP_PAT = PAT_NUMS.length === 107 ? PAT_NUMS[106] : [2, 3, 3, 1, 1, 1, 2];

  var bkStream = null;
  var bkRunning = false;
  var bkBusy = false;
  var bkTorchOn = false;
  var bkDetector = null;
  var bkRaf = 0;
  var bkLastTick = 0;
  var bkCanvas = document.createElement("canvas");
  var bkCtx = bkCanvas.getContext("2d", { willReadFrequently: true });
  var bkBadCache = {};
  var bkPickedLock = false;
  var bkAutoClose = true;

  function apiBase() {
    var p = window.location.pathname || "/qr/scan";
    if (p.length > 1 && p.slice(-1) === "/") {
      p = p.slice(0, -1);
    }
    return p.slice(-5) === "/scan" ? p.slice(0, -5) : "/qr";
  }

  function beep(kind) {
    try {
      var AC = window.AudioContext || window.webkitAudioContext;
      if (!AC) {
        return;
      }
      var c = new AC();
      var o = c.createOscillator();
      var g = c.createGain();
      o.frequency.value = kind === "ok" ? 1050 : (kind === "oos" ? 210 : 420);
      g.gain.value = 0.1;
      o.connect(g);
      g.connect(c.destination);
      o.start();
      setTimeout(function () {
        o.stop();
        if (c.close) {
          c.close();
        }
      }, kind === "ok" ? 100 : 260);
    } catch (e) {
    }
  }

  function buzz(kind) {
    try {
      if (!navigator.vibrate) {
        return;
      }
      if (kind === "ok") {
        navigator.vibrate([70, 30, 70]);
      } else if (kind === "oos") {
        navigator.vibrate([220, 70, 220]);
      }
    } catch (e) {
    }
  }

  function setLastResult(msg, kind) {
    var el = document.getElementById("shBkLastResult");
    if (!el) {
      return;
    }
    el.style.display = "block";
    el.textContent = msg;
    if (kind === "ok") {
      el.style.background = "#dcfce7";
      el.style.color = "#166534";
      el.style.border = "2px solid #22c55e";
    } else if (kind === "oos") {
      el.style.background = "#dc2626";
      el.style.color = "#ffffff";
      el.style.border = "2px solid #991b1b";
    } else if (kind === "warn") {
      el.style.background = "#fef3c7";
      el.style.color = "#92400e";
      el.style.border = "2px solid #f59e0b";
    } else {
      el.style.background = "#fee2e2";
      el.style.color = "#991b1b";
      el.style.border = "2px solid #ef4444";
    }
  }

  function setAim(cls, text) {
    var aim = document.getElementById("shBkAim");
    var badge = document.getElementById("shBkBadge");
    if (aim) {
      aim.className = cls || "";
    }
    if (badge) {
      badge.textContent = text;
    }
  }

  function matchStop(runs, idx) {
    if (idx + 6 >= runs.length) {
      return false;
    }
    var tot = 0;
    for (var z = 0; z < 7; z++) {
      tot += runs[idx + z];
    }
    if (tot < 7) {
      return false;
    }
    var inv = 13.0 / tot;
    var err = 0;
    for (var k = 0; k < 6; k++) {
      err += Math.abs((runs[idx + k] + runs[idx + k + 1]) * inv - (STOP_PAT[k] + STOP_PAT[k + 1]));
    }
    for (var q = 0; q < 7; q++) {
      err += 0.25 * Math.abs(runs[idx + q] * inv - STOP_PAT[q]);
    }
    return err < 3.4;
  }

  function matchSym(runs, idx, onlyStarts) {
    if (idx + 5 >= runs.length) {
      return null;
    }
    var tot = 0;
    for (var z = 0; z < 6; z++) {
      tot += runs[idx + z];
    }
    if (tot < 5) {
      return null;
    }
    var inv = 11.0 / tot;
    var a = [];
    for (var t = 0; t < 6; t++) {
      a.push(runs[idx + t] * inv);
    }
    var bestV = -1;
    var bestErr = 999;
    for (var v = (onlyStarts ? 103 : 0); v < 106; v++) {
      var pt = PAT_NUMS[v];
      var err = 0;
      for (var k = 0; k < 5; k++) {
        err += Math.abs((a[k] + a[k + 1]) - (pt[k] + pt[k + 1]));
      }
      for (var q = 0; q < 6; q++) {
        err += 0.25 * Math.abs(a[q] - pt[q]);
      }
      if (err < bestErr) {
        bestErr = err;
        bestV = v;
      }
    }
    return { v: bestV, err: bestErr, scale: tot / 11.0 };
  }

  function decodeSyms(startV, syms) {
    if (syms.length < 2) {
      return null;
    }
    var cv = syms[syms.length - 1];
    var data = syms.slice(0, syms.length - 1);
    var csum = startV;
    for (var i = 0; i < data.length; i++) {
      csum += data[i] * (i + 1);
    }
    if ((csum % 103) !== cv) {
      return null;
    }
    var mode = startV === 103 ? "A" : (startV === 104 ? "B" : "C");
    var out = "";
    for (var j = 0; j < data.length; j++) {
      var val = data[j];
      if (mode === "C") {
        if (val === 100) mode = "B";
        else if (val === 101) mode = "A";
        else if (val !== 102 && val < 100) out += (val < 10 ? "0" : "") + String(val);
      } else if (mode === "B") {
        if (val === 99) mode = "C";
        else if (val === 101) mode = "A";
        else if (val === 98 && j + 1 < data.length) {
          j++;
          var nv = data[j];
          out += nv < 64 ? String.fromCharCode(nv + 32) : String.fromCharCode(nv - 64);
        } else if (val !== 102 && val < 95) {
          out += String.fromCharCode(val + 32);
        }
      } else {
        if (val === 99) mode = "C";
        else if (val === 100) mode = "B";
        else if (val === 98 && j + 1 < data.length) {
          j++;
          if (data[j] < 95) out += String.fromCharCode(data[j] + 32);
        } else if (val < 64) out += String.fromCharCode(val + 32);
        else if (val < 96) out += String.fromCharCode(val - 64);
      }
    }
    return out.trim() || null;
  }

  function decodeGrayRow(g, thr) {
    var n = g.length;
    var fb = -1;
    var pb = g[0] < thr;
    var edges = [];
    if (pb) {
      fb = 0;
      edges.push(0);
    }
    for (var x = 1; x < n; x++) {
      var cb = g[x] < thr;
      if (cb !== pb) {
        var d0 = g[x - 1] - thr;
        var d1 = g[x] - thr;
        var frac = d1 !== d0 ? (-d0 / (d1 - d0)) : 0.5;
        if (frac < 0) frac = 0;
        if (frac > 1) frac = 1;
        var ex = (x - 1) + frac;
        if (fb < 0) fb = ex;
        edges.push(ex);
        pb = cb;
      }
    }
    if (edges.length < 21 || fb < 0) {
      return null;
    }
    var runs = [];
    for (var e = 0; e < edges.length - 1; e++) {
      runs.push(edges[e + 1] - edges[e]);
    }
    for (var s = 0; s + 19 < runs.length; s += 2) {
      var st = matchSym(runs, s, true);
      if (!st || st.err > 2.4 || st.scale < 0.6) {
        continue;
      }
      if (s > 0 && runs[s - 1] < st.scale * 1.1) {
        continue;
      }
      var syms = [];
      var pos = s + 6;
      var steps = 0;
      while (pos < runs.length && steps < 60) {
        if (matchStop(runs, pos)) {
          var txt = decodeSyms(st.v, syms);
          if (txt) {
            return txt;
          }
          break;
        }
        var m = matchSym(runs, pos, false);
        if (!m || m.err > 3.1 || m.scale < st.scale * 0.45 || m.scale > st.scale * 2.1) {
          break;
        }
        syms.push(m.v);
        pos += 6;
        steps++;
      }
    }
    return null;
  }

  function scanCanvasC128(canvas) {
    if (PAT_NUMS.length !== 107) {
      return null;
    }
    var w = canvas.width;
    var h = canvas.height;
    if (w < 60 || h < 12) {
      return null;
    }
    var px = bkCtx.getImageData(0, 0, w, h).data;
    var g = new Float32Array(w);
    var gr = new Float32Array(w);
    var y0 = Math.max(0, Math.floor(h * 0.35));
    var y1 = Math.min(h, Math.max(y0 + 1, Math.floor(h * 0.65)));
    var invR = 1.0 / (y1 - y0);
    var mn = 255;
    var mx = 0;
    for (var x = 0; x < w; x++) {
      var sum = 0;
      for (var y = y0; y < y1; y++) {
        var off = (y * w + x) * 4;
        sum += 0.299 * px[off] + 0.587 * px[off + 1] + 0.114 * px[off + 2];
      }
      var lum = sum * invR;
      g[x] = lum;
      gr[w - 1 - x] = lum;
      if (lum < mn) mn = lum;
      if (lum > mx) mx = lum;
    }
    if (mx - mn >= 28) {
      var rats = [0.5, 0.4, 0.6];
      for (var r = 0; r < rats.length; r++) {
        var thr = mn + (mx - mn) * rats[r];
        var d1 = decodeGrayRow(g, thr);
        if (d1) return d1;
        var d2 = decodeGrayRow(gr, thr);
        if (d2) return d2;
      }
    }
    return null;
  }

  function getActiveMode() {
    var mq = document.getElementById("shMQ");
    if (mq && mq.classList.contains("active")) {
      return "quick";
    }
    return document.getElementById("shManBtn") ? "pos" : "quick";
  }

  function stopBlinkitCam() {
    bkRunning = false;
    bkBusy = false;
    bkTorchOn = false;
    if (bkRaf) {
      cancelAnimationFrame(bkRaf);
      bkRaf = 0;
    }
    if (bkStream) {
      bkStream.getTracks().forEach(function (t) {
        try {
          t.stop();
        } catch (e) {
        }
      });
      bkStream = null;
    }
    var vid = document.getElementById("shBkVideo");
    if (vid) {
      vid.srcObject = null;
    }
    var ov = document.getElementById("shBkOverlay");
    if (ov) {
      ov.style.display = "none";
    }
  }

  function dispatchPicked(code, data) {
    var mode = getActiveMode();
    var targetCode = (data.barcode_code && String(data.barcode_code).trim()) ? String(data.barcode_code).trim() : code;
    if (mode === "pos" && document.getElementById("shManBtn")) {
      var manInp = document.querySelector("#shPosRoot input");
      var manBtn = document.getElementById("shManBtn");
      if (manInp && manBtn) {
        manInp.value = targetCode;
        manBtn.click();
        if (data.needs_size) {
          setLastResult("PICKED: " + data.name + " - Tap exact size below", "warn");
        } else if (data.out_of_stock) {
          setLastResult("OUT OF STOCK: " + data.name + (data.size_label ? " (" + data.size_label + ")" : ""), "oos");
        } else {
          setLastResult("ADDED TO BILL: " + data.name + (data.size_label ? " [" + data.size_label + "]" : ""), "ok");
        }
        return;
      }
    }
    if (data.out_of_stock) {
      setLastResult("OUT OF STOCK: " + data.name + " (Qty: 0)", "oos");
      return;
    }
    var body = data.variant_id
      ? { variant_id: data.variant_id, code: targetCode, payment_mode: window.__shPayMode || "Cash" }
      : { token: targetCode, code: targetCode, barcode: targetCode, payment_mode: window.__shPayMode || "Cash" };
    fetch(apiBase() + "/api/sell", {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body)
    }).then(function (r) {
      return r.json().then(function (d) {
        return { ok: r.ok, d: d };
      });
    }).then(function (res) {
      if (res.ok && res.d.ok) {
        setLastResult("SOLD! " + (res.d.message || data.name), res.d.new_qty <= 0 ? "oos" : "ok");
        var btns = document.querySelectorAll("#shPosRoot button");
        for (var i = 0; i < btns.length; i++) {
          if (btns[i].textContent.trim() === "Refresh") {
            btns[i].click();
            break;
          }
        }
      } else {
        setLastResult((res.d && res.d.message) || "Could not update stock.", "err");
      }
    });
  }

  async function verifyCode(rawCode) {
    var code = String(rawCode || "").trim();
    if (!code || bkPickedLock || bkBusy) {
      return;
    }
    if (bkBadCache[code] && (Date.now() - bkBadCache[code]) < 2000) {
      return;
    }
    bkBusy = true;
    setAim("", "Checking " + code + "...");
    try {
      var res = await fetch(apiBase() + "/api/blinkit/lookup?code=" + encodeURIComponent(code), { credentials: "same-origin" });
      var d = {};
      try {
        d = await res.json();
      } catch (je) {
        d = {};
      }
      if (d && d.recognized) {
        bkPickedLock = true;
        if (d.out_of_stock) {
          setAim("locked-oos", "OUT OF STOCK: " + (d.name || code));
          beep("oos");
          buzz("oos");
        } else {
          setAim("locked-ok", "PICKED UP: " + (d.name || code) + (d.size_label ? " [" + d.size_label + "]" : ""));
          beep("ok");
          buzz("ok");
        }
        if (bkAutoClose) {
          setTimeout(function () {
            stopBlinkitCam();
            bkPickedLock = false;
            dispatchPicked(code, d);
          }, d.out_of_stock ? 850 : 280);
        } else {
          dispatchPicked(code, d);
          setTimeout(function () {
            bkPickedLock = false;
            if (bkRunning) {
              setAim("", "Ready - Aim at next barcode");
            }
          }, 1500);
        }
      } else {
        bkBadCache[code] = Date.now();
        setAim("locked-warn", "Not your shop barcode - Keep aiming");
      }
    } catch (e) {
      setAim("locked-warn", "Check connection - Retrying...");
    } finally {
      bkBusy = false;
    }
  }

  async function scanLoop(ts) {
    if (!bkRunning) {
      return;
    }
    bkRaf = requestAnimationFrame(scanLoop);
    if (bkBusy || bkPickedLock || (ts - bkLastTick) < 90) {
      return;
    }
    bkLastTick = ts;
    var vid = document.getElementById("shBkVideo");
    if (!vid || vid.readyState < 2 || !vid.videoWidth || !vid.videoHeight) {
      return;
    }
    var vw = vid.videoWidth;
    var vh = vid.videoHeight;
    var cw = Math.min(vw, Math.max(360, Math.floor(vw * 0.90)));
    var ch = Math.min(vh, Math.max(150, Math.floor(vh * 0.36)));
    var outW = Math.min(960, cw);
    var outH = Math.max(120, Math.floor(ch * (outW / cw)));
    bkCanvas.width = outW;
    bkCanvas.height = outH;
    bkCtx.drawImage(vid, Math.floor((vw - cw) / 2), Math.floor((vh - ch) / 2), cw, ch, 0, 0, outW, outH);
    if (bkDetector) {
      try {
        var found = await bkDetector.detect(bkCanvas);
        if (found && found.length && found[0].rawValue) {
          verifyCode(found[0].rawValue);
          return;
        }
      } catch (e) {
      }
    }
    var c128 = scanCanvasC128(bkCanvas);
    if (c128) {
      verifyCode(c128);
    }
  }

  async function startBlinkitCam(silent) {
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      if (!silent) {
        setLastResult("Live camera requires HTTPS (Render link) or localhost. On plain HTTP Wi-Fi, use Upload Photo below.", "warn");
      }
      return;
    }
    if (typeof window.BarcodeDetector !== "undefined") {
      try {
        var want = ["code_128", "code_39", "code_93", "ean_13", "ean_8", "upc_a", "qr_code"];
        var av = window.BarcodeDetector.getSupportedFormats ? await window.BarcodeDetector.getSupportedFormats() : want;
        var fm = want.filter(function (f) {
          return av.indexOf(f) >= 0;
        });
        if (fm.length) {
          bkDetector = new window.BarcodeDetector({ formats: fm });
        }
      } catch (e) {
        bkDetector = null;
      }
    }
    var ov = document.getElementById("shBkOverlay");
    var vid = document.getElementById("shBkVideo");
    if (!ov || !vid) {
      return;
    }
    try {
      bkStream = await navigator.mediaDevices.getUserMedia({
        video: { facingMode: { ideal: "environment" }, width: { ideal: 1280 }, height: { ideal: 720 } },
        audio: false
      });
    } catch (err) {
      if (!silent) {
        setLastResult("Camera blocked. Allow camera permission in browser settings or tap Upload Photo.", "warn");
      }
      return;
    }
    ov.style.display = "flex";
    vid.srcObject = bkStream;
    try {
      await vid.play();
    } catch (e) {
    }
    var tb = document.getElementById("shBkTorchBtn");
    if (tb) {
      tb.style.display = "none";
    }
    try {
      var tr = bkStream.getVideoTracks()[0];
      if (tr && tr.getCapabilities) {
        var caps = tr.getCapabilities();
        if (caps.focusMode && caps.focusMode.indexOf("continuous") >= 0) {
          tr.applyConstraints({ advanced: [{ focusMode: "continuous" }] }).catch(function () {
          });
        }
        if (caps.torch && tb) {
          tb.style.display = "inline-block";
        }
      }
    } catch (e) {
    }
    bkRunning = true;
    bkBusy = false;
    bkPickedLock = false;
    setAim("", "Aim at product barcode or QR");
    bkLastTick = 0;
    bkRaf = requestAnimationFrame(scanLoop);
  }

  function mount() {
    if (document.getElementById("shBlinkitBar")) {
      return;
    }
    var anchor = document.getElementById("reader") || document.body.firstChild;
    if (!anchor || !anchor.parentNode) {
      return;
    }
    var bar = document.createElement("div");
    bar.id = "shBlinkitBar";
    var openBtn = document.createElement("button");
    openBtn.type = "button";
    openBtn.className = "sh-bk-open-btn";
    openBtn.textContent = "Open Blinkit Auto-Camera Scanner";
    openBtn.addEventListener("click", function () {
      startBlinkitCam(false);
    });
    bar.appendChild(openBtn);

    var hint = document.createElement("div");
    hint.style.cssText = "font-size:0.8rem;color:#334155;font-weight:600;margin-top:6px;";
    hint.textContent = "Point camera at any shop barcode/QR - auto-detects, closes camera, and updates bill/stock.";
    bar.appendChild(hint);

    var sub = document.createElement("div");
    sub.className = "sh-bk-sub";
    var upBtn = document.createElement("button");
    upBtn.type = "button";
    upBtn.className = "sh-bk-chip";
    upBtn.textContent = "Upload Photo / Screenshot";
    upBtn.addEventListener("click", function () {
      var fi = document.getElementById("qrFileInput") || document.querySelector('input[type="file"]');
      if (fi) {
        fi.click();
      }
    });
    sub.appendChild(upBtn);

    var oosA = document.createElement("a");
    oosA.href = apiBase() + "/stock-status?filter=out";
    oosA.className = "sh-bk-chip";
    oosA.style.borderColor = "#dc2626";
    oosA.style.color = "#dc2626";
    oosA.textContent = "Out of Stock Items";
    sub.appendChild(oosA);
    bar.appendChild(sub);

    var lr = document.createElement("div");
    lr.id = "shBkLastResult";
    bar.appendChild(lr);
    anchor.parentNode.insertBefore(bar, anchor);

    var ov = document.createElement("div");
    ov.id = "shBkOverlay";
    var top = document.createElement("div");
    top.id = "shBkTopBar";
    var tt = document.createElement("strong");
    tt.textContent = "Auto-Pickup Scanner";
    var tr = document.createElement("div");
    tr.style.cssText = "display:flex;gap:7px;";
    var tb = document.createElement("button");
    tb.id = "shBkTorchBtn";
    tb.type = "button";
    tb.className = "sh-bk-ctrl";
    tb.style.display = "none";
    tb.textContent = "Flash ON";
    tb.addEventListener("click", function () {
      if (!bkStream) {
        return;
      }
      var track = bkStream.getVideoTracks()[0];
      if (!track) {
        return;
      }
      bkTorchOn = !bkTorchOn;
      track.applyConstraints({ advanced: [{ torch: bkTorchOn }] }).then(function () {
        tb.textContent = bkTorchOn ? "Flash OFF" : "Flash ON";
      }).catch(function () {
      });
    });
    var cb = document.createElement("button");
    cb.type = "button";
    cb.className = "sh-bk-ctrl";
    cb.style.background = "rgba(220,38,38,0.85)";
    cb.textContent = "Close X";
    cb.addEventListener("click", stopBlinkitCam);
    tr.appendChild(tb);
    tr.appendChild(cb);
    top.appendChild(tt);
    top.appendChild(tr);

    var stage = document.createElement("div");
    stage.id = "shBkStage";
    var vid = document.createElement("video");
    vid.id = "shBkVideo";
    vid.setAttribute("playsinline", "");
    vid.setAttribute("muted", "");
    vid.muted = true;
    var badge = document.createElement("div");
    badge.id = "shBkBadge";
    badge.textContent = "Aim at product barcode or QR";
    var aim = document.createElement("div");
    aim.id = "shBkAim";
    var laser = document.createElement("div");
    laser.id = "shBkLaser";
    aim.appendChild(laser);
    stage.appendChild(vid);
    stage.appendChild(badge);
    stage.appendChild(aim);

    var bot = document.createElement("div");
    bot.id = "shBkBotBar";
    var acL = document.createElement("label");
    acL.style.cssText = "display:flex;align-items:center;gap:6px;font-size:0.84rem;font-weight:700;";
    var acC = document.createElement("input");
    acC.type = "checkbox";
    acC.checked = true;
    acC.addEventListener("change", function () {
      bkAutoClose = acC.checked;
    });
    acL.appendChild(acC);
    acL.appendChild(document.createTextNode("Auto-close on pickup"));
    bot.appendChild(acL);

    ov.appendChild(top);
    ov.appendChild(stage);
    ov.appendChild(bot);
    document.body.appendChild(ov);

    if (navigator.permissions && navigator.permissions.query) {
      navigator.permissions.query({ name: "camera" }).then(function (ps) {
        if (ps.state === "granted") {
          startBlinkitCam(true);
        }
      }).catch(function () {
      });
    }
  }

  window.addEventListener("pagehide", stopBlinkitCam);
  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", mount);
  } else {
    mount();
  }
})();
</script>
<!-- SH_BLINKIT_CAM_END -->"""


_BS_DASH_HTML = """<!-- SH_STOCK_DASH_START -->
<style>
  #shStockStrip { margin: 12px auto; max-width: 1120px; padding: 12px; background: #fff; border: 1.5px solid #bae6fd; border-radius: 14px; font-family: system-ui, sans-serif; }
  .sh-st-head { display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 8px; margin-bottom: 9px; }
  .sh-st-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(128px, 1fr)); gap: 9px; }
  .sh-st-card { border: 2px solid #cbd5e1; border-radius: 11px; padding: 10px 11px; background: #f8fafc; cursor: pointer; text-align: left; }
  .sh-st-card .k-lbl { font-size: 0.72rem; font-weight: 800; color: #475569; text-transform: uppercase; }
  .sh-st-card .k-val { font-size: 1.48rem; font-weight: 900; color: #1e3a8a; margin-top: 2px; }
  .sh-st-card .k-tap { font-size: 0.7rem; color: #0284c7; font-weight: 700; margin-top: 3px; }
  .sh-st-card.c-in { border-color: #16a34a; background: #f0fdf4; }
  .sh-st-card.c-in .k-val { color: #15803d; }
  .sh-st-card.c-oos { border-color: #dc2626; background: #fef2f2; }
  .sh-st-card.c-oos .k-val { color: #dc2626; }
  .sh-st-card.c-oos .k-tap { color: #b91c1c; font-weight: 800; }
  .sh-st-card.c-low { border-color: #f59e0b; background: #fffbeb; }
  .sh-st-card.c-low .k-val { color: #b45309; }
  .sh-oos-card-mark { border: 2.5px solid #dc2626 !important; background: #fef2f2 !important; position: relative !important; }
  .sh-oos-fullbar { display: block !important; width: 100% !important; box-sizing: border-box !important; background: #dc2626 !important; color: #fff !important; font-size: clamp(0.95rem, 2.8vw, 1.22rem) !important; font-weight: 900 !important; letter-spacing: 0.08em !important; text-transform: uppercase !important; text-align: center !important; padding: 8px 6px !important; margin: 0 0 6px 0 !important; border-radius: 6px !important; white-space: nowrap !important; }
  .sh-oos-img-wrap { position: relative !important; overflow: hidden !important; }
  .sh-oos-img-wrap img { filter: grayscale(42%) !important; opacity: 0.7 !important; }
  .sh-oos-stamp-overlay { position: absolute !important; left: 50% !important; top: 50% !important; transform: translate(-50%, -50%) rotate(-8deg) !important; background: rgba(220, 38, 38, 0.94) !important; color: #fff !important; border: 3px solid #fff !important; border-radius: 8px !important; padding: 8px 14px !important; font-size: clamp(0.9rem, 3vw, 1.24rem) !important; font-weight: 900 !important; letter-spacing: 0.08em !important; text-transform: uppercase !important; white-space: nowrap !important; z-index: 6 !important; pointer-events: none !important; }
  .sh-kpi-clickable { cursor: pointer !important; }
  #shStockModalBg { display: none; position: fixed; inset: 0; z-index: 10040; background: rgba(15, 23, 42, 0.58); align-items: center; justify-content: center; padding: 12px; font-family: system-ui, sans-serif; }
  #shStockModal { background: #fff; border: 2px solid #bae6fd; border-radius: 14px; width: 100%; max-width: 820px; max-height: 90vh; display: flex; flex-direction: column; overflow: hidden; }
  .sh-m-hdr { padding: 12px 15px; background: #f0f9ff; border-bottom: 1px solid #bae6fd; display: flex; justify-content: space-between; align-items: center; }
  .sh-m-tabs { display: flex; gap: 6px; flex-wrap: wrap; padding: 9px 14px; border-bottom: 1px solid #e2e8f0; background: #fff; }
  .sh-m-tab { padding: 6px 11px; border-radius: 999px; border: 1.5px solid #cbd5e1; background: #f8fafc; color: #334155; font-size: 0.8rem; font-weight: 800; cursor: pointer; }
  .sh-m-tab.active { background: #1e3a8a; color: #fff; border-color: #1e3a8a; }
  .sh-m-tab.t-oos.active { background: #dc2626; color: #fff; border-color: #dc2626; }
  .sh-m-body { padding: 12px 14px; overflow-y: auto; flex: 1; background: #f8fafc; }
  .sh-m-row { background: #fff; border: 1.5px solid #cbd5e1; border-radius: 10px; padding: 10px; margin-bottom: 9px; display: flex; gap: 10px; align-items: center; flex-wrap: wrap; }
  .sh-m-row.r-oos { border: 2px solid #dc2626; background: #fef2f2; }
  .sh-m-thumb { width: 68px; height: 68px; border-radius: 8px; object-fit: cover; background: #e2e8f0; }
  .sh-m-oos-pill { display: inline-block; background: #dc2626; color: #fff; font-weight: 900; font-size: 0.86rem; padding: 4px 10px; border-radius: 6px; }
  .sh-m-btn { padding: 6px 10px; border: none; border-radius: 7px; font-weight: 800; font-size: 0.8rem; cursor: pointer; text-decoration: none; }
</style>
<script>
(function () {
  var RS = String.fromCharCode(8377);
  var stockCache = null;
  var curFilter = "out";

  function el(t, cls, txt) {
    var e = document.createElement(t);
    if (cls) e.className = cls;
    if (txt !== undefined) e.textContent = txt;
    return e;
  }

  function addOos(card) {
    if (!card || card.dataset.shOosDone === "1") return;
    card.dataset.shOosDone = "1";
    card.classList.add("sh-oos-card-mark");
    card.insertBefore(el("div", "sh-oos-fullbar", "OUT OF STOCK"), card.firstChild);
    var img = card.querySelector("img");
    if (img && img.parentElement && !img.parentElement.querySelector(".sh-oos-stamp-overlay")) {
      img.parentElement.classList.add("sh-oos-img-wrap");
      img.parentElement.appendChild(el("div", "sh-oos-stamp-overlay", "OUT OF STOCK"));
    }
  }

  function stampCards(items) {
    var byId = {};
    items.forEach(function (it) {
      byId[String(it.id)] = it;
    });
    var done = {};
    document.querySelectorAll("form, a, button, [data-item-id]").forEach(function (n) {
      if (n.closest("#shStockStrip") || n.closest("#shStockModalBg")) return;
      var iid = n.getAttribute("data-item-id") || "";
      if (!iid) {
        var href = n.getAttribute("href") || n.getAttribute("action") || "";
        var segs = href.split("/");
        for (var i = 0; i < segs.length - 1; i++) {
          var key = segs[i].toLowerCase();
          if (key === "edit_item" || key === "delete_item" || key === "toggle_item" || key === "update_qty" || key === "sizes") {
            var num = segs[i + 1].split("?")[0];
            if (num && byId[num]) {
              iid = num;
              break;
            }
          }
        }
      }
      if (!iid || !byId[iid] || done[iid]) return;
      var card = n.closest(".card, .item-card, .product-card, article, li, tr");
      if (!card || card.querySelectorAll("img").length > 3) return;
      done[iid] = true;
      if (byId[iid].is_oos) {
        addOos(card);
      }
    });
  }

  function bindKpis() {
    var rules = [
      { f: "out", keys: ["out of stock", "sold out"] },
      { f: "in", keys: ["available stock", "in stock"] },
      { f: "low", keys: ["low stock"] },
      { f: "all", keys: ["total article", "total item", "total product", "total stock"] }
    ];
    document.querySelectorAll("div, section, article, a").forEach(function (node) {
      if (node.dataset.shKpiBound === "1" || node.closest("#shStockStrip") || node.closest("#shStockModalBg") || node.closest("form") || node.closest("table")) return;
      var r = node.getBoundingClientRect();
      if (r.width < 65 || r.width > 380 || r.height < 36 || r.height > 175) return;
      var txt = (node.textContent || "").trim().toLowerCase();
      if (!txt || txt.length > 75 || node.querySelector("input, select, button, textarea, img")) return;
      var hit = null;
      rules.forEach(function (rl) {
        rl.keys.forEach(function (k) {
          if (!hit && txt.indexOf(k) >= 0) hit = rl.f;
        });
      });
      if (!hit || node.querySelector("[data-sh-kpi-bound='1']")) return;
      node.dataset.shKpiBound = "1";
      node.classList.add("sh-kpi-clickable");
      node.addEventListener("click", function (ev) {
        if (node.tagName === "A") ev.preventDefault();
        openModal(hit);
      });
    });
  }

  function renderList() {
    var body = document.getElementById("shStockModalBody");
    var qEl = document.getElementById("shStockModalQ");
    if (!body || !stockCache) return;
    while (body.firstChild) body.removeChild(body.firstChild);
    var q = (qEl ? qEl.value : "").trim().toLowerCase();
    var list = stockCache.items.filter(function (it) {
      var okF = (curFilter === "all") || (curFilter === "out" && it.is_oos) || (curFilter === "in" && !it.is_oos) || (curFilter === "low" && it.is_low) || (curFilter === "partial" && it.has_partial_oos);
      return okF && (!q || (it.name + " " + it.category + " " + it.size).toLowerCase().indexOf(q) >= 0);
    });
    if (!list.length) {
      var emp = el("div", "", curFilter === "out" ? "No Out of Stock articles right now." : "No matching articles.");
      emp.style.cssText = "padding:22px;text-align:center;color:#475569;font-weight:700;";
      body.appendChild(emp);
      return;
    }
    list.forEach(function (it) {
      var row = el("div", "sh-m-row" + (it.is_oos ? " r-oos" : ""));
      if (it.image_url) {
        var im = document.createElement("img");
        im.className = "sh-m-thumb";
        im.src = it.image_url;
        if (it.is_oos) im.style.filter = "grayscale(45%)";
        row.appendChild(im);
      }
      var inf = el("div", "");
      inf.style.cssText = "flex:1;min-width:170px;";
      var nm = el("div", "", it.name);
      nm.style.cssText = "font-size:0.96rem;font-weight:900;";
      inf.appendChild(nm);
      if (it.is_oos) {
        var op = el("div", "sh-m-oos-pill", "OUT OF STOCK");
        op.style.margin = "4px 0";
        inf.appendChild(op);
      }
      var mt = el("div", "", RS + it.price_fmt + " | Total Qty: " + it.total_qty);
      mt.style.cssText = "font-size:0.82rem;color:#475569;font-weight:700;";
      inf.appendChild(mt);
      row.appendChild(inf);

      var acts = el("div", "");
      acts.style.cssText = "display:flex;gap:6px;flex-wrap:wrap;";
      if (!it.variants || !it.variants.length) {
        var b5 = el("button", "sh-m-btn", "+5 Stock");
        b5.type = "button";
        b5.style.cssText = "background:#15803d;color:#fff;";
        b5.addEventListener("click", function () {
          restock(it.id, 5);
        });
        acts.appendChild(b5);
      }
      var sa = el("a", "sh-m-btn", "Manage Sizes");
      sa.href = "/qr/sizes/" + it.id;
      sa.style.cssText = "background:#1e3a8a;color:#fff;";
      acts.appendChild(sa);
      row.appendChild(acts);
      body.appendChild(row);
    });
  }

  function restock(itemId, addQty) {
    fetch("/qr/api/stock/restock", {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ item_id: itemId, add_qty: addQty })
    }).then(function (r) {
      return r.json();
    }).then(function (d) {
      if (d.ok) loadOverview(true);
    });
  }

  function updTabs() {
    var sm = stockCache ? stockCache.summary : null;
    document.querySelectorAll(".sh-m-tab").forEach(function (b) {
      var f = b.dataset.flt;
      b.classList.toggle("active", f === curFilter);
      if (!sm) return;
      if (f === "out") b.textContent = "Out of Stock (" + sm.out_of_stock_articles + ")";
      if (f === "in") b.textContent = "Available (" + sm.available_articles + ")";
      if (f === "low") b.textContent = "Low Stock (" + sm.low_stock_articles + ")";
      if (f === "partial") b.textContent = "Sizes Out (" + sm.partial_oos_articles + ")";
      if (f === "all") b.textContent = "All (" + sm.total_articles + ")";
    });
    var fa = document.getElementById("shStockFullLink");
    if (fa) fa.href = "/qr/stock-status?filter=" + curFilter;
  }

  function ensureModal() {
    if (document.getElementById("shStockModalBg")) return;
    var bg = el("div", "");
    bg.id = "shStockModalBg";
    bg.addEventListener("click", function (ev) {
      if (ev.target === bg) bg.style.display = "none";
    });
    var mod = el("div", "");
    mod.id = "shStockModal";
    var hdr = el("div", "sh-m-hdr");
    hdr.appendChild(el("strong", "", "Live Stock Details")).style.color = "#1e3a8a";
    var hr = el("div", "");
    hr.style.cssText = "display:flex;gap:7px;";
    var fa = el("a", "sh-m-btn", "Full Page");
    fa.id = "shStockFullLink";
    fa.href = "/qr/stock-status?filter=out";
    fa.style.cssText = "background:#0284c7;color:#fff;";
    var cls = el("button", "sh-m-btn", "Close X");
    cls.type = "button";
    cls.style.cssText = "background:#e2e8f0;color:#0f172a;";
    cls.addEventListener("click", function () {
      bg.style.display = "none";
    });
    hr.appendChild(fa);
    hr.appendChild(cls);
    hdr.appendChild(hr);

    var tabs = el("div", "sh-m-tabs");
    [["out", "Out of Stock", "t-oos"], ["in", "Available", ""], ["low", "Low Stock", ""], ["partial", "Sizes Out", ""], ["all", "All", ""]].forEach(function (t) {
      var b = el("button", "sh-m-tab " + t[2], t[1]);
      b.type = "button";
      b.dataset.flt = t[0];
      b.addEventListener("click", function () {
        curFilter = t[0];
        updTabs();
        renderList();
      });
      tabs.appendChild(b);
    });

    var sw = el("div", "");
    sw.style.cssText = "padding:8px 14px;background:#fff;border-bottom:1px solid #e2e8f0;";
    var qi = document.createElement("input");
    qi.id = "shStockModalQ";
    qi.placeholder = "Search article name or size...";
    qi.style.cssText = "width:100%;box-sizing:border-box;padding:8px 10px;border:1px solid #94a3b8;border-radius:8px;";
    qi.addEventListener("input", renderList);
    sw.appendChild(qi);

    var body = el("div", "sh-m-body");
    body.id = "shStockModalBody";
    mod.appendChild(hdr);
    mod.appendChild(tabs);
    mod.appendChild(sw);
    mod.appendChild(body);
    bg.appendChild(mod);
    document.body.appendChild(bg);
  }

  function openModal(filter) {
    curFilter = filter || "out";
    ensureModal();
    document.getElementById("shStockModalBg").style.display = "flex";
    updTabs();
    if (stockCache) renderList();
    loadOverview(true);
  }

  function loadOverview(refreshModal) {
    fetch("/qr/api/stock/overview", { credentials: "same-origin" }).then(function (r) {
      return r.json();
    }).then(function (d) {
      if (!d || !d.ok) return;
      stockCache = d;
      var sm = d.summary;
      document.getElementById("shStkTotalArt").textContent = String(sm.total_articles);
      document.getElementById("shStkAvail").textContent = String(sm.available_articles);
      document.getElementById("shStkOos").textContent = String(sm.out_of_stock_articles);
      document.getElementById("shStkLow").textContent = String(sm.low_stock_articles);
      document.getElementById("shStkTotalQty").textContent = String(sm.total_stock_qty);
      stampCards(d.items || []);
      if (refreshModal) {
        updTabs();
        renderList();
      }
    }).catch(function () {
    });
  }

  function mount() {
    if (document.getElementById("shStockStrip")) return;
    var strip = el("div", "");
    strip.id = "shStockStrip";
    var head = el("div", "sh-st-head");
    head.appendChild(el("strong", "", "Live Stock Overview (Tap any box to view list)")).style.color = "#1e3a8a";
    var right = el("div", "");
    right.style.cssText = "display:flex;gap:7px;";
    var sA = el("a", "sh-m-btn", "Blinkit Scanner");
    sA.href = "/qr/scan";
    sA.style.cssText = "background:#15803d;color:#fff;";
    var oA = el("a", "sh-m-btn", "Out of Stock Page");
    oA.href = "/qr/stock-status?filter=out";
    oA.style.cssText = "background:#dc2626;color:#fff;";
    right.appendChild(sA);
    right.appendChild(oA);
    head.appendChild(right);
    strip.appendChild(head);

    var grid = el("div", "sh-st-grid");
    [
      ["shStkTotalArt", "Total Articles", "all", "", "View all ->"],
      ["shStkAvail", "Available Stock", "in", "c-in", "View in-stock ->"],
      ["shStkOos", "Out of Stock", "out", "c-oos", "Tap to view list ->"],
      ["shStkLow", "Low Stock (1-3)", "low", "c-low", "Refill soon ->"],
      ["shStkTotalQty", "Total Stock Qty", "all", "", "All items ->"]
    ].forEach(function (def) {
      var btn = el("button", "sh-st-card " + def[3]);
      btn.type = "button";
      btn.appendChild(el("div", "k-lbl", def[1]));
      var v = el("div", "k-val", "-");
      v.id = def[0];
      btn.appendChild(v);
      btn.appendChild(el("div", "k-tap", def[4]));
      btn.addEventListener("click", function () {
        openModal(def[2]);
      });
      grid.appendChild(btn);
    });
    strip.appendChild(grid);
    var target = document.querySelector("main, .container, .wrap") || document.body;
    target.insertBefore(strip, target.firstChild);
    bindKpis();
    loadOverview(false);
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", mount);
  } else {
    mount();
  }
})();
</script>
<!-- SH_STOCK_DASH_END -->"""


_BS_PUBLIC_OOS_HTML = """<!-- SH_PUBLIC_OOS_START -->
<style>
  .sh-pub-oos-card { border: 2.5px solid #dc2626 !important; background: #fef2f2 !important; }
  .sh-pub-oos-bar { display: block !important; width: 100% !important; box-sizing: border-box !important; background: #dc2626 !important; color: #fff !important; font-size: clamp(0.95rem, 3vw, 1.18rem) !important; font-weight: 900 !important; letter-spacing: 0.08em !important; text-transform: uppercase !important; text-align: center !important; padding: 7px 6px !important; border-radius: 5px !important; white-space: nowrap !important; }
  .sh-pub-oos-img { position: relative !important; overflow: hidden !important; }
  .sh-pub-oos-img img { filter: grayscale(45%) !important; opacity: 0.72 !important; }
  .sh-pub-oos-stamp { position: absolute !important; left: 50% !important; top: 50% !important; transform: translate(-50%, -50%) rotate(-8deg) !important; background: rgba(220, 38, 38, 0.94) !important; color: #fff !important; border: 3px solid #fff !important; border-radius: 8px !important; padding: 7px 13px !important; font-size: clamp(0.86rem, 3vw, 1.18rem) !important; font-weight: 900 !important; text-transform: uppercase !important; white-space: nowrap !important; z-index: 6 !important; pointer-events: none !important; }
</style>
<script>
(function () {
  var OOS_WORDS = ["out of stock", "sold out", "\u0906\u0909\u091f \u0911\u092b \u0938\u094d\u091f\u0949\u0915", "\u0938\u094d\u091f\u0949\u0915 \u0938\u092e\u093e\u092a\u094d\u0924"];
  function upgrade() {
    document.querySelectorAll(".card, .item-card, .product-card, .p-card, article").forEach(function (card) {
      if (card.dataset.shPubOos === "1" || card.querySelectorAll("img").length !== 1) return;
      var tags = card.querySelectorAll("span, div, b, strong, small");
      var hit = false;
      for (var i = 0; i < tags.length; i++) {
        if (OOS_WORDS.indexOf((tags[i].textContent || "").trim().toLowerCase()) >= 0) {
          hit = true;
          break;
        }
      }
      if (!hit) return;
      card.dataset.shPubOos = "1";
      card.classList.add("sh-pub-oos-card");
      var bar = document.createElement("div");
      bar.className = "sh-pub-oos-bar";
      bar.textContent = "OUT OF STOCK";
      card.insertBefore(bar, card.firstChild);
      var img = card.querySelector("img");
      if (img && img.parentElement && !img.parentElement.querySelector(".sh-pub-oos-stamp")) {
        img.parentElement.classList.add("sh-pub-oos-img");
        var st = document.createElement("div");
        st.className = "sh-pub-oos-stamp";
        st.textContent = "OUT OF STOCK";
        img.parentElement.appendChild(st);
      }
    });
  }
  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", upgrade);
  } else {
    upgrade();
  }
  setInterval(upgrade, 2000);
})();
</script>
<!-- SH_PUBLIC_OOS_END -->"""


@bp.after_app_request
def _bs_after_request(response):
    try:
        if _bs_req.method != "GET" or response.status_code != 200 or response.direct_passthrough or response.headers.get("Content-Encoding"):
            return response
        if not (response.content_type or "").lower().startswith("text/html"):
            return response
        path = (_bs_req.path or "").rstrip("/") or "/"
        if path in ("/qr/print-labels", "/qr/stock-status") or path.startswith("/qr/pos/receipt"):
            return response
        html = response.get_data(as_text=True)
        inject = ""
        if path in ("/qr/scan", "/scan") and "shBlinkitBar" not in html:
            inject = ''
        elif _bs_session.get("shop_id") and (path in ("/dashboard", "/owner/dashboard", "/owner") or ("add single article" in html.lower() and not path.startswith("/qr/"))) and "shStockStrip" not in html:
            inject = ''
        elif (path == "/" or path in ("/shops", "/browse") or path.startswith("/shop/") or path.startswith("/item/")) and "shPubOos" not in html:
            inject = _BS_PUBLIC_OOS_HTML
        if not inject:
            return response
        new_html, n = _bs_re.subn(r"</body\s*>", lambda m: inject + m.group(0), html, count=1, flags=_bs_re.I)
        response.set_data(new_html if n else (html + inject))
    except Exception:
        return response
    return response
# SH_BLINKIT_STOCK_END


_SH_ZOOM = """<script>
document.addEventListener("click", function (e) {
  var i = e.target;
  if (!i || i.tagName !== "IMG" || i.dataset.z || (i.getAttribute("src") || "").indexOf("/uploads/") < 0) return;
  e.preventDefault(); e.stopPropagation();
  var box = document.createElement("div"), big = document.createElement("img");
  box.style.cssText = "position:fixed;inset:0;z-index:99999;background:rgba(0,0,0,.92);display:flex;align-items:center;justify-content:center";
  big.dataset.z = "1"; big.src = i.src;
  big.style.cssText = "max-width:96%;max-height:92%;object-fit:contain";
  box.appendChild(big); box.onclick = function () { box.remove(); };
  document.body.appendChild(box);
}, true);
</script>"""

@bp.after_app_request
def _sh_zoom(resp):
    if resp.status_code == 200 and not resp.direct_passthrough and resp.mimetype == "text/html":
        head, tag, tail = resp.get_data(as_text=True).rpartition("</body>")
        if tag:
            resp.set_data(head + _SH_ZOOM + tag + tail)
    return resp

import hashlib
import io
import uuid
from datetime import datetime

import qrcode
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
    qr = qrcode.QRCode(version=1, box_size=8, border=2)
    qr.add_data(token)
    qr.make(fit=True)
    img = qr.make_image(fill_color="black", back_color="white")

    buf = io.BytesIO()
    img.save(buf, format="PNG")
    buf.seek(0)
    return Response(buf.getvalue(), mimetype="image/png")


@bp.route("/print-labels")
def print_labels():
    """दुकानदार के लिए सभी प्रोडक्ट्स के 'QR for the product' प्रिंटेबल स्टिकर।"""
    shop_id = session.get("shop_id")
    if not shop_id:
        flash("Please login as shop owner first.", "warning")
        return redirect(url_for("owner.login"))

    db = get_db()
    shop = db.execute("SELECT shop_name FROM shops WHERE id = ?", (shop_id,)).fetchone()
    items = db.execute(
        """SELECT id, shop_id, name, size, color, price, quantity, qr_token
           FROM items
           WHERE shop_id = ? AND in_stock = 1 AND quantity > 0
           ORDER BY id DESC""",
        (shop_id,),
    ).fetchall()

    # हर प्रोडक्ट का QR ऑटो-जनरेट सुनिश्चित करें
    prepared = []
    for it in items:
        tok = ensure_item_qr_token(db, it)
        prepared.append({
            "id": it["id"],
            "name": it["name"],
            "size": it["size"] or "-",
            "color": it["color"] or "-",
            "price": it["price"],
            "quantity": it["quantity"],
            "qr_token": tok,
        })

    html = """
    <!DOCTYPE html>
    <html lang="en">
    <head>
      <meta charset="utf-8">
      <meta name="viewport" content="width=device-width, initial-scale=1">
      <title>QR for the product - {{ shop_name }}</title>
      <style>
        body { font-family: system-ui, -apple-system, sans-serif; background: #f0f9ff; margin: 0; padding: 14px; color: #0f172a; }
        .top-bar { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; justify-content: space-between; margin-bottom: 14px; background: #fff; padding: 12px; border-radius: 10px; border: 1px solid #cbd5e1; }
        .btn { display: inline-flex; align-items: center; gap: 6px; padding: 9px 14px; border-radius: 8px; border: none; font-weight: 700; text-decoration: none; cursor: pointer; font-size: 0.9rem; }
        .btn-blue { background: #0284c7; color: #fff; }
        .btn-green { background: #16a34a; color: #fff; }
        .btn-gray { background: #e2e8f0; color: #0f172a; }
        .grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(185px, 1fr)); gap: 12px; }
        .card { background: #fff; border: 1.5px dashed #0284c7; border-radius: 10px; padding: 10px; text-align: center; page-break-inside: avoid; }
        .badge { display: inline-block; background: #e0f2fe; color: #0369a1; font-size: 0.7rem; font-weight: 800; padding: 2px 8px; border-radius: 999px; margin-bottom: 4px; }
        .shop { font-size: 0.72rem; color: #64748b; font-weight: 700; text-transform: uppercase; }
        .name { font-size: 0.9rem; font-weight: 800; margin: 2px 0; }
        .meta { font-size: 0.75rem; color: #475569; }
        .card img { width: 128px; height: 128px; margin: 6px auto; display: block; }
        .price { font-size: 1rem; font-weight: 800; color: #0f172a; }
        .token { font-size: 0.65rem; color: #64748b; font-family: monospace; margin-top: 2px; }
        .empty { text-align: center; background: #fff; padding: 28px; border-radius: 12px; border: 1px solid #cbd5e1; }
        @media print { .top-bar { display: none !important; } body { background: #fff; padding: 0; } .grid { gap: 8px; } }
      </style>
    </head>
    <body>
      <div class="top-bar">
        <div>
          <strong style="font-size:1.05rem;">🖨️ QR Labels — {{ shop_name }}</strong>
          <div style="font-size:0.8rem;color:#64748b;">Print these stickers and paste on each product.</div>
        </div>
        <div style="display:flex;gap:8px;flex-wrap:wrap;">
          <button class="btn btn-blue" onclick="window.print()">🖨️ Print All</button>
          <a href="/qr/scan" class="btn btn-green">📷 Scan / Photo Sell</a>
          <a href="/dashboard" class="btn btn-gray">← Dashboard</a>
        </div>
      </div>

      {% if items %}
        <div class="grid">
          {% for item in items %}
          <div class="card">
            <div class="badge">QR for the product</div>
            <div class="shop">{{ shop_name }}</div>
            <div class="name">{{ item.name }}</div>
            <div class="meta">{{ item.size }} | {{ item.color }} | Qty: {{ item.quantity }}</div>
            <img src="/qr/item/{{ item.id }}.png" alt="QR for {{ item.name }}">
            <div class="price">₹{{ item.price }}</div>
            <div class="token">{{ item.qr_token }}</div>
          </div>
          {% endfor %}
        </div>
      {% else %}
        <div class="empty">
          <h3>No active in-stock products found</h3>
          <p style="color:#64748b;">Upload a product from your dashboard first, and its QR will appear here automatically.</p>
          <a href="/dashboard" class="btn btn-blue">Go to Dashboard</a>
        </div>
      {% endif %}
    </body>
    </html>
    """
    return render_template_string(
        html,
        shop_name=shop["shop_name"] if shop else "Shop House",
        items=prepared,
    )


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
      <script src="https://unpkg.com/html5-qrcode"></script>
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
          <h2>📷 Sell by QR Scan or Photo</h2>
          <p class="sub">प्रोडक्ट के QR की <b>फ़ोटो खींचकर अपलोड करें</b> या लाइव कैमरा से स्कैन करें—स्टॉक से 1 पीस अपने आप घट जाएगा।</p>

          <!-- Option 1: Take Photo / Upload QR Image -->
          <div class="upload-box">
            <label for="qrFileInput" class="upload-btn">📸 Take Photo / Upload QR</label>
            <input type="file" id="qrFileInput" accept="image/*" capture="environment">
            <div style="font-size:0.75rem;color:#64748b;margin-top:6px;">Phone camera opens directly or pick from gallery</div>
          </div>

          <div style="font-size:0.8rem;color:#64748b;margin:8px 0;font-weight:700;">— OR LIVE SCANNER —</div>

          <!-- Option 2: Live Camera Scanner -->
          <div id="reader"></div>

          <div id="result"></div>

          <div class="nav-row">
            <a href="/qr/print-labels" class="link-btn">🖨️ Print QR Labels</a>
            <a href="/dashboard" class="link-btn">← Dashboard</a>
          </div>
        </div>
      </div>

      <script>
        let locked = false;
        const resultBox = document.getElementById("result");

        function showMsg(text, cls) {
          resultBox.style.display = "block";
          resultBox.className = cls;
          resultBox.innerText = text;
        }

        function sellByToken(token) {
          if (locked) return;
          locked = true;
          showMsg("Updating stock...", "ok");

          fetch("/qr/api/sell", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ qr_token: token.trim() })
          })
          .then(r => r.json())
          .then(data => {
            if (data.status === "sold_out") {
              showMsg(`⚠️ ${data.name}: आखिरी पीस बिक गया! ऐप से ऑटोमैटिकली हटा दिया गया (SOLD OUT).`, "sold");
            } else if (data.status === "ok") {
              showMsg(`✅ ${data.name} (Size: ${data.size || '-'}) सेल अपडेट हुआ! बचा स्टॉक: ${data.remaining}`, "ok");
            } else {
              showMsg(`❌ ${data.message || "Invalid QR"}`, "err");
            }
          })
          .catch(() => showMsg("❌ Network error. Please try again.", "err"))
          .finally(() => setTimeout(() => { locked = false; }, 1800));
        }

        // Photo Upload / Phone Camera Capture handler
        const fileInput = document.getElementById("qrFileInput");
        const fileScanner = new Html5Qrcode("reader");
        fileInput.addEventListener("change", (e) => {
          const file = e.target.files[0];
          if (!file) return;
          fileScanner.scanFile(file, true)
            .then(decodedText => sellByToken(decodedText))
            .catch(() => showMsg("❌ फ़ोटो में QR साफ नहीं दिखा। कृपया थोड़ी पास से साफ फ़ोटो लें।", "err"))
            .finally(() => { fileInput.value = ""; });
        });

        // Live Scanner fallback
        const liveScanner = new Html5QrcodeScanner("reader", { fps: 10, qrbox: 210 });
        liveScanner.render(decodedText => sellByToken(decodedText));
      </script>
    </body>
    </html>
    """
    return render_template_string(html)


@bp.route("/api/sell", methods=["POST"])
def api_sell():
    """QR टोकन मिलते ही उसी शॉप ओनर का स्टॉक 1 घटाता है और 0 होने पर Sold Out करता है।"""
    shop_id = session.get("shop_id")
    if not shop_id:
        return jsonify({"status": "error", "message": "Please login first."}), 401

    token = (request.get_json(silent=True) or {}).get("qr_token", "").strip()
    if not token:
        return jsonify({"status": "error", "message": "QR token missing."}), 400

    db = get_db()
    item = db.execute(
        "SELECT id, name, size, color, quantity, in_stock FROM items WHERE qr_token = ? AND shop_id = ?",
        (token, shop_id),
    ).fetchone()

    if not item:
        return jsonify({"status": "error", "message": "यह QR आपकी दुकान का नहीं है या प्रोडक्ट नहीं मिला।"}), 404

    if int(item["quantity"] or 0) <= 0 or int(item["in_stock"] or 0) == 0:
        return jsonify({"status": "sold_out", "name": item["name"], "remaining": 0})

    new_qty = max(0, int(item["quantity"]) - 1)
    new_in_stock = 1 if new_qty > 0 else 0
    now = datetime.now().strftime("%Y-%m-%d %H:%M")

    db.execute(
        "UPDATE items SET quantity = ?, in_stock = ?, updated_at = ? WHERE id = ?",
        (new_qty, new_in_stock, now, item["id"]),
    )
    db.commit()

    return jsonify({
        "status": "sold_out" if new_qty == 0 else "ok",
        "name": item["name"],
        "size": item["size"],
        "remaining": new_qty,
        "in_stock": bool(new_in_stock),
    })

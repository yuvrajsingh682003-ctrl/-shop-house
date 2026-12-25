import io
import ipaddress
import re
import socket
import urllib.parse

from flask import Blueprint, Response, request, url_for

from core.db import get_db
from core.i18n import register_translations, tr
from core.ui import register_nav_item, render_page

try:
    import qrcode
    import qrcode.image.svg
    HAS_QRCODE = True
except ImportError:
    qrcode = None
    HAS_QRCODE = False

bp = Blueprint("qr_code", __name__)

register_translations({
    "en": {
        "nav_qr": "QR Code", "title_qr": "Shop QR Code",
        "qr_heading": "Per-Shop QR Code Generator",
        "qr_subtitle": "Pick any shop to create its own QR code. Scanning opens that exact store directly with a 'Visit other stores as well' button at the top.",
        "qr_missing": "Install qrcode in your (.venv): python -m pip install qrcode, then restart the app.",
        "qr_target_label": "Choose Store / Page",
        "qr_all_shops_opt": "All Shops Directory (/shops)",
        "qr_welcome_opt": "Welcome Screen (/)",
        "qr_base_label": "Live / Public Base URL (optional, for all phones anywhere)",
        "qr_base_ph": "e.g., https://your-app.onrender.com or https://xxxx.ngrok-free.app",
        "qr_btn_gen": "Generate Store QR",
        "qr_btn_png": "Download PNG", "qr_btn_svg": "Download SVG",
        "qr_btn_print": "Print Poster", "qr_btn_copy": "Copy Link", "qr_copied": "Copied!",
        "qr_scan_label": "Opens:",
        "qr_hint_store": "Scan to view live stock, New Updates & Trending items. Tap 'Visit other stores as well' anytime inside.",
        "qr_scope_local": "Localhost (127.0.0.1) only — phones cannot scan this. Use Wi-Fi IP or public HTTPS URL.",
        "qr_scope_lan": "Same Wi-Fi only (works while PC & Flask server are running; not mobile data).",
        "qr_scope_ngrok": "Temporary public link (ngrok) — works on any phone while PC stays ON.",
        "qr_scope_https": "Public HTTPS link — ready to scan from any phone anywhere!",
        "qr_scope_http": "Public HTTP link — opens on phones; GPS/Install App usually require HTTPS.",
        "qr_png_err": "PNG export failed in this browser; use Download SVG instead.",
    },
    "hi": {
        "nav_qr": "QR कोड", "title_qr": "शॉप QR कोड",
        "qr_heading": "हर दुकान का अलग QR कोड बनाएं",
        "qr_subtitle": "दुकान चुनें और उसका QR पोस्टर बनाएं। स्कैन करते ही वही दुकान सीधे खुलेगी और ऊपर 'अन्य दुकानें भी देखें' का बटन मिलेगा।",
        "qr_missing": "पहले (.venv) में qrcode इंस्टॉल करें: python -m pip install qrcode, फिर ऐप चलाएं।",
        "qr_target_label": "दुकान / पेज चुनें",
        "qr_all_shops_opt": "सभी दुकानें (/shops)",
        "qr_welcome_opt": "वेलकम स्क्रीन (/)",
        "qr_base_label": "लाइव / पब्लिक बेस URL (वैकल्पिक — हर फ़ोन के लिए)",
        "qr_base_ph": "https://your-app.onrender.com या https://xxxx.ngrok-free.app",
        "qr_btn_gen": "QR कोड बनाएं",
        "qr_btn_png": "PNG डाउनलोड", "qr_btn_svg": "SVG डाउनलोड",
        "qr_btn_print": "प्रिंट पोस्टर", "qr_btn_copy": "लिंक कॉपी", "qr_copied": "कॉपी हो गया!",
        "qr_scan_label": "स्कैन करने पर खुलेगा:",
        "qr_hint_store": "लाइव स्टॉक, New Updates और Trending कपड़े देखने के लिए स्कैन करें। अंदर ऊपर 'अन्य दुकानें भी देखें' भी मिलेगा।",
        "qr_scope_local": "सिर्फ़ PC (127.0.0.1) — फ़ोन से स्कैन नहीं होगा। Wi-Fi IP या HTTPS लिंक यूज़ करें।",
        "qr_scope_lan": "सिर्फ़ एक ही Wi-Fi पर (PC और सर्वर चालू रहने तक)।",
        "qr_scope_ngrok": "अस्थायी पब्लिक लिंक (ngrok) — PC चालू रहने पर किसी भी फ़ोन से खुलेगा।",
        "qr_scope_https": "पब्लिक HTTPS लिंक — किसी भी फ़ोन से कहीं से भी स्कैन करें!",
        "qr_scope_http": "पब्लिक HTTP लिंक — खुल जाएगा, पर GPS/Install के लिए HTTPS चाहिए।",
        "qr_png_err": "PNG डाउनलोड नहीं हुआ; SVG डाउनलोड करें।",
    },
    "pa": {
        "nav_qr": "QR ਕੋਡ", "title_qr": "ਸ਼ਾਪ QR ਕੋਡ",
        "qr_heading": "ਹਰ ਦੁਕਾਨ ਦਾ ਵੱਖਰਾ QR ਕੋਡ",
        "qr_subtitle": "ਦੁਕਾਨ ਚੁਣੋ। ਸਕੈਨ ਕਰਦੇ ਹੀ ਉਹੀ ਦੁਕਾਨ ਖੁੱਲ੍ਹੇਗੀ ਤੇ ਉੱਪਰ 'ਹੋਰ ਦੁਕਾਨਾਂ ਵੀ ਦੇਖੋ' ਬਟਨ ਮਿਲੇਗਾ।",
        "qr_missing": "ਪਹਿਲਾਂ (.venv) ਵਿੱਚ इंस्टॉल ਕਰੋ: python -m pip install qrcode",
        "qr_target_label": "ਦੁਕਾਨ / ਪੇਜ ਚੁਣੋ",
        "qr_all_shops_opt": "ਸਾਰੀਆਂ ਦੁਕਾਨਾਂ (/shops)",
        "qr_welcome_opt": "ਵੈਲਕਮ ਸਕ੍ਰੀਨ (/)",
        "qr_base_label": "ਲਾਈਵ / ਪਬਲਿਕ URL (ਵਿਕਲਪਿਕ)",
        "qr_base_ph": "https://your-app.onrender.com",
        "qr_btn_gen": "QR ਕੋਡ ਬਣਾਓ",
        "qr_btn_png": "PNG ਡਾਊਨਲੋਡ", "qr_btn_svg": "SVG ਡਾਊਨਲੋਡ",
        "qr_btn_print": "ਪ੍ਰਿੰਟ ਪੋਸਟਰ", "qr_btn_copy": "ਲਿੰਕ ਕਾਪੀ", "qr_copied": "ਕਾਪੀ ਹੋ ਗਿਆ!",
        "qr_scan_label": "ਖੁੱਲ੍ਹੇਗਾ:",
        "qr_hint_store": "ਲਾਈਵ ਸਟਾਕ, New Updates ਤੇ Trending ਦੇਖਣ ਲਈ ਸਕੈਨ ਕਰੋ।",
        "qr_scope_local": "ਸਿਰਫ਼ PC (127.0.0.1) — ਫ਼ੋਨ ਤੋਂ ਨਹੀਂ ਖੁੱਲ੍ਹੇਗਾ।",
        "qr_scope_lan": "ਸਿਰਫ਼ ਇੱਕੋ Wi-Fi 'ਤੇ।",
        "qr_scope_ngrok": "ਅਸਥਾਈ ਪਬਲਿਕ ਲਿੰਕ (ngrok)।",
        "qr_scope_https": "ਪਬਲਿਕ HTTPS ਲਿੰਕ — ਕਿਤੇ ਵੀ ਸਕੈਨ ਕਰੋ!",
        "qr_scope_http": "ਪਬਲਿਕ HTTP ਲਿੰਕ।",
        "qr_png_err": "PNG ਫ਼ੇਲ੍ਹ; SVG ਵਰਤੋ।",
    },
})

register_nav_item("nav_qr", "qr_code.page", role="all", order=35)


def _lan_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


def _default_base():
    p = urllib.parse.urlparse(request.url_root)
    scheme = request.headers.get("X-Forwarded-Proto", p.scheme).split(",")[0].strip().lower()
    scheme = scheme if scheme in ("http", "https") else p.scheme
    host = p.hostname or "127.0.0.1"
    if host in ("127.0.0.1", "localhost"):
        lip = _lan_ip()
        if lip != "127.0.0.1":
            return f"{scheme}://{lip}{(':' + str(p.port)) if p.port else ''}"
    return f"{scheme}://{p.netloc}"


def _safe_rel(path):
    text = (path or "/").strip()
    if text.startswith("/") and not text.startswith("//"):
        return text
    return "/"


def _build_url(target_rel, custom_base):
    rel = _safe_rel(target_rel)
    raw = (custom_base or "").strip()
    if not raw:
        return _default_base() + rel
    if not raw.lower().startswith(("http://", "https://")) and "." in raw and " " not in raw and not raw.lower().startswith(("javascript:", "data:")):
        raw = "https://" + raw
    p = urllib.parse.urlparse(raw)
    if p.scheme in ("http", "https") and p.netloc:
        # Combine bare base URL with the selected shop path (e.g. /shop/2?src=qr)
        if not p.path or p.path == "/":
            return f"{p.scheme}://{p.netloc}{rel}"
        return raw
    return _default_base() + rel


def _scope(url):
    p = urllib.parse.urlparse(url)
    host = (p.hostname or "").lower()
    if host in ("127.0.0.1", "localhost", "0.0.0.0"):
        return "local"
    try:
        ip = ipaddress.ip_address(host)
        if ip.is_private or ip.is_loopback:
            return "lan"
    except ValueError:
        pass
    if "ngrok" in host:
        return "ngrok"
    return "https" if p.scheme == "https" else "http"


def _make_svg(url):
    qr = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M, box_size=10, border=4)
    qr.add_data(url)
    qr.make(fit=True)
    buf = io.BytesIO()
    qr.make_image(image_factory=qrcode.image.svg.SvgPathImage).save(buf)
    svg = buf.getvalue().decode("utf-8")
    if "<rect" not in svg:
        svg = re.sub(r"(<svg[^>]*>)", r'\1<rect width="100%" height="100%" fill="#ffffff"/>', svg, count=1)
    return svg


QR_HTML = """
<style>
  .qr-poster { max-width:440px; margin:0 auto; background:#fff; border:2px solid #e5e7eb; border-radius:16px; padding:22px 18px; text-align:center; }
  .qr-img { width:260px; max-width:100%; height:auto; display:block; margin:12px auto; border-radius:8px; }
  @media print {
    header, footer, .no-print { display:none !important; }
    body { background:#fff !important; padding:0 !important; }
    .qr-poster { border:none !important; margin-top:20px; }
  }
</style>
<div class="card no-print">
  <h2 style="margin-bottom:4px;">📱 {{ t['qr_heading'] }}</h2>
  <p class="muted" style="margin-bottom:12px;">{{ t['qr_subtitle'] }}</p>
  {% if not has_qr %}
    <div class="flash warning">{{ t['qr_missing'] }}</div>
  {% else %}
    <form method="get" action="{{ url_for('qr_code.page') }}">
      <div class="form-grid">
        <div>
          <label>{{ t['qr_target_label'] }}</label>
          <select name="target">
            <option value="/shops" {% if selected == '/shops' %}selected{% endif %}>{{ t['qr_all_shops_opt'] }}</option>
            <option value="/" {% if selected == '/' %}selected{% endif %}>{{ t['qr_welcome_opt'] }}</option>
            {% for s in shops %}
              {% set sp = '/shop/' ~ s['id'] ~ '?src=qr' %}
              <option value="{{ sp }}" {% if selected == sp %}selected{% endif %}>🏪 {{ s['shop_name'] }}{% if s['city_area'] %} ({{ s['city_area'] }}){% endif %}</option>
            {% endfor %}
          </select>
        </div>
        <div>
          <label>{{ t['qr_base_label'] }}</label>
          <input type="text" name="custom_url" value="{{ custom_url }}" placeholder="{{ t['qr_base_ph'] }}">
        </div>
      </div>
      <button type="submit" class="btn btn-primary btn-sm">{{ t['qr_btn_gen'] }}</button>
    </form>
  {% endif %}
</div>

{% if has_qr %}
  <div class="qr-poster">
    <div style="font-size:0.86rem; font-weight:700; color:#1e3a8a;">👕 {{ t['app_name'] }}</div>
    <h2 style="margin:4px 0;">{{ poster_title }}</h2>
    <p class="muted" style="font-size:0.82rem;">{{ t['qr_hint_store'] }}</p>
    <img class="qr-img" src="{{ svg_url }}" alt="QR for {{ target_url }}">
    <div class="meta" style="word-break:break-all; margin-bottom:10px;">{{ t['qr_scan_label'] }} <strong>{{ target_url }}</strong></div>
    <div class="no-print" style="margin-bottom:10px;">
      {% if scope == 'https' %}<span class="badge badge-ok" style="white-space:normal;">✅ {{ t['qr_scope_https'] }}</span>
      {% elif scope == 'ngrok' %}<span class="badge badge-info" style="white-space:normal;">🌐 {{ t['qr_scope_ngrok'] }}</span>
      {% elif scope == 'lan' %}<span class="badge badge-warn" style="white-space:normal;">📶 {{ t['qr_scope_lan'] }}</span>
      {% elif scope == 'local' %}<span class="badge badge-no" style="white-space:normal;">⚠️ {{ t['qr_scope_local'] }}</span>
      {% else %}<span class="badge badge-warn" style="white-space:normal;">⚠️ {{ t['qr_scope_http'] }}</span>{% endif %}
    </div>
    <div class="row-actions no-print" style="justify-content:center;">
      <button type="button" class="btn btn-primary btn-sm" id="btnPng" data-svg="{{ svg_url }}" data-name="{{ dl_slug }}_qr.png">⬇️ {{ t['qr_btn_png'] }}</button>
      <a href="{{ svg_url }}" download="{{ dl_slug }}_qr.svg" class="btn btn-secondary btn-sm">⬇️ {{ t['qr_btn_svg'] }}</a>
      <button type="button" class="btn btn-secondary btn-sm" onclick="window.print()">🖨️ {{ t['qr_btn_print'] }}</button>
      <button type="button" class="btn btn-success btn-sm" id="btnCopy" data-url="{{ target_url }}">📋 {{ t['qr_btn_copy'] }}</button>
    </div>
    <div id="qrStatus" class="meta no-print" style="margin-top:6px;"></div>
  </div>
  <script>
  document.getElementById("btnCopy").addEventListener("click", async (e) => {
    const u = e.currentTarget.dataset.url;
    try { await navigator.clipboard.writeText(u); document.getElementById("qrStatus").textContent = {{ t['qr_copied'] | tojson }}; }
    catch { document.getElementById("qrStatus").textContent = u; }
  });
  document.getElementById("btnPng").addEventListener("click", (e) => {
    const svg = e.currentTarget.dataset.svg, fn = e.currentTarget.dataset.name;
    const img = new Image();
    img.onload = () => {
      try {
        const c = document.createElement("canvas"); c.width = 600; c.height = 600;
        const ctx = c.getContext("2d"); ctx.fillStyle = "#fff"; ctx.fillRect(0, 0, 600, 600); ctx.drawImage(img, 0, 0, 600, 600);
        const a = document.createElement("a"); a.download = fn; a.href = c.toDataURL("image/png"); a.click();
      } catch { document.getElementById("qrStatus").textContent = {{ t['qr_png_err'] | tojson }}; }
    };
    img.src = svg;
  });
  </script>
{% endif %}
"""


@bp.route("/qr")
def page():
    db = get_db()
    shops = [dict(r) for r in db.execute("SELECT id, shop_name, city_area FROM shops ORDER BY shop_name").fetchall()]
    default_target = f"/shop/{shops[0]['id']}?src=qr" if shops else "/shops"
    selected = request.args.get("target", default_target).strip() or default_target
    custom_url = request.args.get("custom_url", "").strip()
    target_url = _build_url(selected, custom_url)

    poster_title, dl_slug = "Shop House", "shop_house"
    m = re.match(r"^/shop/(\d+)", selected)
    if m:
        sid = int(m.group(1))
        hit = next((s for s in shops if s["id"] == sid), None)
        if hit:
            poster_title = hit["shop_name"]
            dl_slug = re.sub(r"[^a-z0-9]+", "_", hit["shop_name"].lower()).strip("_") or f"shop_{sid}"
    elif selected == "/shops":
        poster_title = "All Registered Shops"

    svg_url = url_for("qr_code.qr_svg", url=target_url)
    return render_page(
        QR_HTML, title=tr("title_qr"), has_qr=HAS_QRCODE, shops=shops,
        selected=selected, custom_url=custom_url, target_url=target_url,
        poster_title=poster_title, dl_slug=dl_slug, svg_url=svg_url, scope=_scope(target_url),
    )


@bp.route("/qr/image.svg")
def qr_svg():
    if not HAS_QRCODE:
        return Response("qrcode package not installed", status=503, mimetype="text/plain")
    raw_url = (request.args.get("url") or "").strip()
    p = urllib.parse.urlparse(raw_url)
    if p.scheme not in ("http", "https") or not p.netloc:
        raw_url = _default_base() + "/shops"
    return Response(_make_svg(raw_url), mimetype="image/svg+xml", headers={"Cache-Control": "no-store"})


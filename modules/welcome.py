import re
from datetime import date

from flask import Blueprint, current_app, redirect, request, session, url_for

from core.db import get_db
from core.i18n import register_translations, tr
from core.ui import render_page

bp = Blueprint("welcome", __name__)


# ---------- Translations (English default; HI/PA kept for top-right switcher) ----------

register_translations({
    "en": {
        "title_welcome": "Welcome",
        "welcome_badge": "Local Clothing Shop Network",
        "welcome_heading": "How would you like to enter?",
        "welcome_subtitle": "Choose your role below to get started. Shop owners manage their shop stock and offers; customers browse all registered shops.",
        "welcome_signed_in_as": "Currently signed in as",
        "welcome_btn_dashboard": "Open My Shop Dashboard",
        "welcome_btn_logout": "Logout",
        "welcome_owner_title": "I am a Shop Owner",
        "welcome_owner_desc": "Manage your clothing shop, add or update live stock, set prices, and post special offers.",
        "welcome_owner_btn": "Continue as Shop Owner",
        "welcome_customer_title": "I am a Customer",
        "welcome_customer_desc": "Explore all registered clothing shops, check available items, view offers, and get directions.",
        "welcome_customer_btn": "Enter as Customer",
        "welcome_stat_shops": "Shops Listed",
        "welcome_stat_items": "Items In Stock",
        "welcome_stat_offers": "Active Offers",
        "welcome_quick_label": "Quick access:",
        "welcome_quick_browse": "Browse All Clothes",
        "welcome_quick_nearby": "Nearby Shops",
        "welcome_quick_offers": "Offers",
        "welcome_quick_qr": "QR Code",
        "title_owner_choice": "Shop Owner Access",
        "owner_choice_heading": "Do you already have an account?",
        "owner_choice_subtitle": "Sign in with your existing Shop Login ID and password, or create a new shop account to list your clothes.",
        "owner_existing_title": "Existing Account",
        "owner_existing_desc": "Already registered your shop? Sign in with your Login ID and password to open your shop dashboard.",
        "owner_existing_btn": "Login to Existing Account",
        "owner_new_title": "New Account",
        "owner_new_desc": "Setting up your clothing shop for the first time? Create a new Shop ID and password right now.",
        "owner_new_btn": "Create New Account",
        "welcome_back_home": "Back to Role Selection",
    },
    "hi": {
        "title_welcome": "स्वागत है",
        "welcome_badge": "लोकल कपड़ों की दुकानों का नेटवर्क",
        "welcome_heading": "आप किस रूप में प्रवेश करना चाहते हैं?",
        "welcome_subtitle": "आगे बढ़ने के लिए अपना विकल्प चुनें। दुकानदार अपना स्टॉक व ऑफर मैनेज करते हैं; कस्टमर सभी रजिस्टर्ड दुकानें देखते हैं।",
        "welcome_signed_in_as": "आप अभी लॉगिन हैं",
        "welcome_btn_dashboard": "मेरा शॉप डैशबोर्ड खोलें",
        "welcome_btn_logout": "लॉगआउट",
        "welcome_owner_title": "मैं शॉप ओनर हूँ",
        "welcome_owner_desc": "अपनी कपड़ों की दुकान मैनेज करें, स्टॉक व कीमत अपडेट करें और स्पेशल ऑफर जोड़ें।",
        "welcome_owner_btn": "शॉप ओनर के रूप में आगे बढ़ें",
        "welcome_customer_title": "मैं कस्टमर हूँ",
        "welcome_customer_desc": "सभी रजिस्टर्ड कपड़ों की दुकानें देखें, उपलब्ध स्टॉक जांचें, ऑफर देखें और रास्ता पाएं।",
        "welcome_customer_btn": "कस्टमर के रूप में प्रवेश करें",
        "welcome_stat_shops": "दुकानें",
        "welcome_stat_items": "उपलब्ध आइटम",
        "welcome_stat_offers": "चालू ऑफर",
        "welcome_quick_label": "तुरंत खोलें:",
        "welcome_quick_browse": "सभी कपड़े देखें",
        "welcome_quick_nearby": "आस-पास की दुकानें",
        "welcome_quick_offers": "ऑफर",
        "welcome_quick_qr": "QR कोड",
        "title_owner_choice": "शॉप ओनर एक्सेस",
        "owner_choice_heading": "क्या आपका पहले से अकाउंट है?",
        "owner_choice_subtitle": "अपनी पुरानी लॉगिन ID और पासवर्ड से साइन इन करें, या नई दुकान का अकाउंट बनाएं।",
        "owner_existing_title": "पहले से अकाउंट है",
        "owner_existing_desc": "आपकी दुकान पहले से रजिस्टर है? अपनी लॉगिन ID और पासवर्ड डालकर अपना डैशबोर्ड खोलें।",
        "owner_existing_btn": "मौजूदा अकाउंट से लॉगिन करें",
        "owner_new_title": "नया अकाउंट बनाएं",
        "owner_new_desc": "पहली बार अपनी दुकान जोड़ रहे हैं? अभी नई शॉप ID और पासवर्ड बनाएं।",
        "owner_new_btn": "नया अकाउंट बनाएं",
        "welcome_back_home": "वापस मुख्य स्क्रीन पर जाएं",
    },
    "pa": {
        "title_welcome": "ਜੀ ਆਇਆਂ ਨੂੰ",
        "welcome_badge": "ਲੋਕਲ ਕੱਪੜਿਆਂ ਦੀਆਂ ਦੁਕਾਨਾਂ ਦਾ ਨੈੱਟਵਰਕ",
        "welcome_heading": "ਤੁਸੀਂ ਕਿਸ ਰੂਪ ਵਿੱਚ ਦਾਖ਼ਲ ਹੋਣਾ ਚਾਹੁੰਦੇ ਹੋ?",
        "welcome_subtitle": "ਅੱਗੇ ਵਧਣ ਲਈ ਆਪਣੀ ਚੋਣ ਕਰੋ। ਦੁਕਾਨਦਾਰ ਆਪਣਾ ਸਟਾਕ ਤੇ ਆਫ਼ਰ ਮੈਨੇਜ ਕਰਦੇ ਹਨ; ਗਾਹਕ ਸਾਰੀਆਂ ਰਜਿਸਟਰਡ ਦੁਕਾਨਾਂ ਦੇਖਦੇ ਹਨ।",
        "welcome_signed_in_as": "ਤੁਸੀਂ ਹੁਣ ਲਾਗਇਨ ਹੋ",
        "welcome_btn_dashboard": "ਮੇਰਾ ਦੁਕਾਨ ਡੈਸ਼ਬੋਰਡ ਖੋਲ੍ਹੋ",
        "welcome_btn_logout": "ਲਾਗਆਊਟ",
        "welcome_owner_title": "ਮੈਂ ਸ਼ਾਪ ਓਨਰ ਹਾਂ",
        "welcome_owner_desc": "ਆਪਣੀ ਕੱਪੜਿਆਂ ਦੀ ਦੁਕਾਨ ਮੈਨੇਜ ਕਰੋ, ਸਟਾਕ ਤੇ ਕੀਮਤਾਂ ਅੱਪਡੇਟ ਕਰੋ ਅਤੇ ਖ਼ਾਸ ਆਫ਼ਰ ਪਾਓ।",
        "welcome_owner_btn": "ਸ਼ਾਪ ਓਨਰ ਵਜੋਂ ਅੱਗੇ ਵਧੋ",
        "welcome_customer_title": "ਮੈਂ ਗਾਹਕ ਹਾਂ",
        "welcome_customer_desc": "ਸਾਰੀਆਂ ਰਜਿਸਟਰਡ ਕੱਪੜਿਆਂ ਦੀਆਂ ਦੁਕਾਨਾਂ ਦੇਖੋ, ਉਪਲਬਧ ਸਟਾਕ ਚੈੱਕ ਕਰੋ, ਆਫ਼ਰ ਦੇਖੋ ਅਤੇ ਰਸਤਾ ਲੱਭੋ।",
        "welcome_customer_btn": "ਗਾਹਕ ਵਜੋਂ ਦਾਖ਼ਲ ਹੋਵੋ",
        "welcome_stat_shops": "ਦੁਕਾਨਾਂ",
        "welcome_stat_items": "ਉਪਲਬਧ ਆਈਟਮਾਂ",
        "welcome_stat_offers": "ਚਾਲੂ ਆਫ਼ਰ",
        "welcome_quick_label": "ਤੁਰੰਤ ਖੋਲ੍ਹੋ:",
        "welcome_quick_browse": "ਸਾਰੇ ਕੱਪੜੇ ਦੇਖੋ",
        "welcome_quick_nearby": "ਨੇੜਲੀਆਂ ਦੁਕਾਨਾਂ",
        "welcome_quick_offers": "ਆਫ਼ਰ",
        "welcome_quick_qr": "QR ਕੋਡ",
        "title_owner_choice": "ਸ਼ਾਪ ਓਨਰ ਐਕਸੈਸ",
        "owner_choice_heading": "ਕੀ ਤੁਹਾਡਾ ਪਹਿਲਾਂ ਤੋਂ ਅਕਾਊਂਟ ਹੈ?",
        "owner_choice_subtitle": "ਆਪਣੀ ਪੁਰਾਣੀ ਲਾਗਇਨ ID ਅਤੇ ਪਾਸਵਰਡ ਨਾਲ ਲਾਗਇਨ ਕਰੋ, ਜਾਂ ਨਵੀਂ ਦੁਕਾਨ ਦਾ ਅਕਾਊਂਟ ਬਣਾਓ।",
        "owner_existing_title": "ਪਹਿਲਾਂ ਤੋਂ ਅਕਾਊਂਟ ਹੈ",
        "owner_existing_desc": "ਤੁਹਾਡੀ ਦੁਕਾਨ ਪਹਿਲਾਂ ਹੀ ਰਜਿਸਟਰ ਹੈ? ਆਪਣੀ ਲਾਗਇਨ ID ਅਤੇ ਪਾਸਵਰਡ ਨਾਲ ਡੈਸ਼ਬੋਰਡ ਖੋਲ੍ਹੋ।",
        "owner_existing_btn": "ਮੌਜੂਦਾ ਅਕਾਊਂਟ ਨਾਲ ਲਾਗਇਨ ਕਰੋ",
        "owner_new_title": "ਨਵਾਂ ਅਕਾਊਂਟ ਬਣਾਓ",
        "owner_new_desc": "ਪਹਿਲੀ ਵਾਰ ਆਪਣੀ ਦੁਕਾਨ ਜੋੜ ਰਹੇ ਹੋ? ਹੁਣ ਨਵੀਂ ਸ਼ਾਪ ID ਅਤੇ ਪਾਸਵਰਡ ਬਣਾਓ।",
        "owner_new_btn": "ਨਵਾਂ ਅਕਾਊਂਟ ਬਣਾਓ",
        "welcome_back_home": "ਵਾਪਸ ਮੁੱਖ ਸਕ੍ਰੀਨ 'ਤੇ ਜਾਓ",
    },
})


# ---------- Helpers ----------

def _normalize_name(text):
    return re.sub(r"[^a-z0-9]+", " ", (text or "").lower()).strip()


def _table_exists(db, table_name):
    return db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
        (table_name,),
    ).fetchone() is not None


def _table_columns(db, table_name):
    return {row[1] for row in db.execute(f"PRAGMA table_info({table_name})").fetchall()}


def _get_current_shop(db):
    shop_id = session.get("shop_id")
    if not shop_id:
        return None
    row = db.execute("SELECT id, shop_name FROM shops WHERE id = ?", (shop_id,)).fetchone()
    if not row:
        session.pop("shop_id", None)
        session.pop("shop_name", None)
        return None
    return dict(row)


def _get_portal_stats(db):
    unique_names = set()
    reg_count = 0
    if _table_exists(db, "shops"):
        rows = db.execute("SELECT shop_name FROM shops").fetchall()
        reg_count = len(rows)
        for r in rows:
            norm = _normalize_name(r["shop_name"])
            if norm:
                unique_names.add(norm)

    extra_dir = 0
    if _table_exists(db, "directory_shops"):
        for r in db.execute("SELECT shop_name FROM directory_shops").fetchall():
            norm = _normalize_name(r["shop_name"])
            if norm and norm not in unique_names:
                unique_names.add(norm)
                extra_dir += 1

    live_items = 0
    if _table_exists(db, "items"):
        live_items = db.execute(
            "SELECT COUNT(*) FROM items WHERE in_stock = 1 AND quantity > 0"
        ).fetchone()[0]

    active_offers = 0
    if _table_exists(db, "offers"):
        cols = _table_columns(db, "offers")
        today_str = date.today().isoformat()
        where_parts = []
        params = []
        if "is_active" in cols:
            where_parts.append("(is_active = 1 OR is_active IS NULL)")
        if "valid_from" in cols:
            where_parts.append("(valid_from IS NULL OR valid_from = '' OR valid_from <= ?)")
            params.append(today_str)
        if "valid_until" in cols:
            where_parts.append("(valid_until IS NULL OR valid_until = '' OR valid_until >= ?)")
            params.append(today_str)
        sql = "SELECT COUNT(*) FROM offers"
        if where_parts:
            sql += " WHERE " + " AND ".join(where_parts)
        active_offers = db.execute(sql, params).fetchone()[0]

    return {
        "shops": reg_count + extra_dir,
        "items": live_items,
        "offers": active_offers,
    }


# ---------- Shared Portal CSS & Templates ----------

PORTAL_CSS = """
<style>
  /* Clean splash view: keep brand + language switcher, hide inner menu links */
  header .nav-links { display: none !important; }

  .portal-wrap {
    max-width: 860px;
    margin: 22px auto 12px;
  }
  .portal-hero {
    background: linear-gradient(135deg, #1e3a8a 0%, #1d4ed8 100%);
    color: #ffffff;
    border-radius: 18px;
    padding: 32px 24px 28px;
    text-align: center;
    box-shadow: 0 10px 28px rgba(30, 58, 138, 0.22);
    margin-bottom: 20px;
  }
  .portal-pill {
    display: inline-block;
    background: rgba(255, 255, 255, 0.16);
    color: #e0e7ff;
    font-size: 0.78rem;
    font-weight: 700;
    letter-spacing: 0.04em;
    text-transform: uppercase;
    padding: 4px 12px;
    border-radius: 999px;
    margin-bottom: 12px;
  }
  .portal-hero h1 {
    font-size: clamp(1.55rem, 3.6vw, 2.2rem);
    font-weight: 800;
    line-height: 1.22;
    margin-bottom: 10px;
  }
  .portal-hero p {
    color: #dbeafe;
    max-width: 580px;
    margin: 0 auto;
    font-size: 0.98rem;
  }
  .portal-stats {
    display: flex;
    justify-content: center;
    gap: 12px;
    flex-wrap: wrap;
    margin-top: 20px;
  }
  .portal-stat {
    background: rgba(255, 255, 255, 0.14);
    border: 1px solid rgba(255, 255, 255, 0.2);
    border-radius: 12px;
    padding: 8px 18px;
    min-width: 112px;
  }
  .portal-stat-num {
    font-size: 1.35rem;
    font-weight: 800;
    color: #ffffff;
    line-height: 1.2;
  }
  .portal-stat-label {
    font-size: 0.76rem;
    color: #dbeafe;
  }
  .portal-signed-bar {
    background: #ecfdf5;
    border: 1px solid #a7f3d0;
    color: #065f46;
    border-radius: 12px;
    padding: 12px 16px;
    margin-bottom: 18px;
    display: flex;
    justify-content: space-between;
    align-items: center;
    flex-wrap: wrap;
    gap: 10px;
    font-size: 0.92rem;
  }
  .role-grid {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(260px, 1fr));
    gap: 18px;
    margin-bottom: 18px;
  }
  .role-card {
    background: #ffffff;
    border: 2px solid #e5e7eb;
    border-radius: 16px;
    padding: 26px 22px;
    display: flex;
    flex-direction: column;
    gap: 12px;
    text-decoration: none;
    color: inherit;
    box-shadow: 0 3px 10px rgba(0, 0, 0, 0.04);
    transition: transform 0.15s ease, border-color 0.15s ease, box-shadow 0.15s ease;
  }
  .role-card:hover {
    transform: translateY(-3px);
    border-color: #1e3a8a;
    box-shadow: 0 10px 24px rgba(30, 58, 138, 0.12);
  }
  .role-card.accent-green:hover {
    border-color: #15803d;
    box-shadow: 0 10px 24px rgba(21, 128, 61, 0.12);
  }
  .role-card.accent-amber:hover {
    border-color: #b45309;
    box-shadow: 0 10px 24px rgba(180, 83, 9, 0.12);
  }
  .role-icon {
    width: 58px;
    height: 58px;
    border-radius: 14px;
    display: flex;
    align-items: center;
    justify-content: center;
    font-size: 1.9rem;
    background: #eff6ff;
  }
  .role-icon.green { background: #dcfce7; }
  .role-icon.amber { background: #fef3c7; }
  .role-card h2 {
    font-size: 1.25rem;
    font-weight: 800;
    color: #111827;
  }
  .role-card p {
    font-size: 0.93rem;
    color: #4b5563;
    flex: 1;
  }
  .role-cta {
    display: inline-block;
    text-align: center;
    padding: 11px 16px;
    border-radius: 10px;
    font-weight: 700;
    font-size: 0.95rem;
    background: #1e3a8a;
    color: #ffffff;
    margin-top: 6px;
  }
  .role-cta.green { background: #15803d; }
  .role-cta.amber { background: #b45309; }
  .quick-bar {
    background: #ffffff;
    border: 1px solid #e5e7eb;
    border-radius: 12px;
    padding: 12px 16px;
    display: flex;
    align-items: center;
    justify-content: center;
    gap: 10px;
    flex-wrap: wrap;
    font-size: 0.88rem;
  }
  .quick-bar a {
    color: #1e3a8a;
    text-decoration: none;
    font-weight: 600;
    padding: 4px 10px;
    border-radius: 999px;
    background: #eff6ff;
  }
  .quick-bar a:hover { background: #dbeafe; }
  .back-row {
    text-align: center;
    margin-top: 6px;
  }
</style>
"""

WELCOME_HTML = PORTAL_CSS + """
<div class="portal-wrap">
  {% if current_shop %}
    <div class="portal-signed-bar">
      <div>
        ✅ {{ t['welcome_signed_in_as'] }} <strong>{{ current_shop['shop_name'] }}</strong>
      </div>
      <div style="display:flex; gap:8px; flex-wrap:wrap;">
        <a href="{{ dashboard_url }}" class="btn btn-success btn-sm">{{ t['welcome_btn_dashboard'] }}</a>
        <a href="{{ logout_url }}" class="btn btn-secondary btn-sm">{{ t['welcome_btn_logout'] }}</a>
      </div>
    </div>
  {% endif %}

  <div class="portal-hero">
    <div class="portal-pill">👕 {{ t['app_name'] }} • {{ t['welcome_badge'] }}</div>
    <h1>{{ t['welcome_heading'] }}</h1>
    <p>{{ t['welcome_subtitle'] }}</p>

    <div class="portal-stats">
      <div class="portal-stat">
        <div class="portal-stat-num">{{ stats['shops'] }}</div>
        <div class="portal-stat-label">{{ t['welcome_stat_shops'] }}</div>
      </div>
      <div class="portal-stat">
        <div class="portal-stat-num">{{ stats['items'] }}</div>
        <div class="portal-stat-label">{{ t['welcome_stat_items'] }}</div>
      </div>
      {% if offers_url %}
        <div class="portal-stat">
          <div class="portal-stat-num">{{ stats['offers'] }}</div>
          <div class="portal-stat-label">{{ t['welcome_stat_offers'] }}</div>
        </div>
      {% endif %}
    </div>
  </div>

  <div class="role-grid">
    {% if owner_enabled %}
      <a href="{{ url_for('welcome.owner_choice') }}" class="role-card">
        <div class="role-icon">🏪</div>
        <h2>{{ t['welcome_owner_title'] }}</h2>
        <p>{{ t['welcome_owner_desc'] }}</p>
        <span class="role-cta">{{ t['welcome_owner_btn'] }} →</span>
      </a>
    {% endif %}

    {% if customer_shops_url %}
      <a href="{{ customer_shops_url }}" class="role-card accent-green">
        <div class="role-icon green">🛍️</div>
        <h2>{{ t['welcome_customer_title'] }}</h2>
        <p>{{ t['welcome_customer_desc'] }}</p>
        <span class="role-cta green">{{ t['welcome_customer_btn'] }} →</span>
      </a>
    {% endif %}
  </div>

  {% if browse_url or nearby_url or offers_url or qr_url %}
    <div class="quick-bar">
      <span class="muted">{{ t['welcome_quick_label'] }}</span>
      {% if browse_url %}<a href="{{ browse_url }}">👕 {{ t['welcome_quick_browse'] }}</a>{% endif %}
      {% if nearby_url %}<a href="{{ nearby_url }}">📍 {{ t['welcome_quick_nearby'] }}</a>{% endif %}
      {% if offers_url %}<a href="{{ offers_url }}">🏷️ {{ t['welcome_quick_offers'] }}</a>{% endif %}
      {% if qr_url %}<a href="{{ qr_url }}">📱 {{ t['welcome_quick_qr'] }}</a>{% endif %}
    </div>
  {% endif %}
</div>
"""

OWNER_CHOICE_HTML = PORTAL_CSS + """
<div class="portal-wrap">
  <div class="portal-hero">
    <div class="portal-pill">🏪 {{ t['app_name'] }} • {{ t['title_owner_choice'] }}</div>
    <h1>{{ t['owner_choice_heading'] }}</h1>
    <p>{{ t['owner_choice_subtitle'] }}</p>
  </div>

  <div class="role-grid">
    <a href="{{ login_url }}" class="role-card">
      <div class="role-icon">🔑</div>
      <h2>{{ t['owner_existing_title'] }}</h2>
      <p>{{ t['owner_existing_desc'] }}</p>
      <span class="role-cta">{{ t['owner_existing_btn'] }} →</span>
    </a>

    <a href="{{ register_url }}" class="role-card accent-amber">
      <div class="role-icon amber">➕</div>
      <h2>{{ t['owner_new_title'] }}</h2>
      <p>{{ t['owner_new_desc'] }}</p>
      <span class="role-cta amber">{{ t['owner_new_btn'] }} →</span>
    </a>
  </div>

  <div class="back-row">
    <a href="{{ url_for('welcome.landing') }}" class="btn btn-secondary">← {{ t['welcome_back_home'] }}</a>
  </div>
</div>
"""


# ---------- Routes ----------

@bp.route("/")
def landing():
    db = get_db()
    current_shop = _get_current_shop(db)
    stats = _get_portal_stats(db)
    views = current_app.view_functions

    owner_enabled = "owner.login" in views and "owner.register" in views
    dashboard_url = url_for("owner.dashboard") if "owner.dashboard" in views else "/dashboard"
    logout_url = url_for("owner.logout") if "owner.logout" in views else "/logout"

    customer_shops_url = ""
    if "customer.shops_list" in views:
        customer_shops_url = url_for("customer.shops_list")
    elif "customer.home" in views:
        customer_shops_url = url_for("customer.home")

    browse_url = url_for("customer.home") if "customer.home" in views else ""
    nearby_url = url_for("nearby.page") if "nearby.page" in views else ""
    offers_url = url_for("offers.list_offers") if "offers.list_offers" in views else ""
    qr_url = url_for("qr_code.page") if "qr_code.page" in views else ""

    return render_page(
        WELCOME_HTML,
        title=tr("title_welcome"),
        current_shop=current_shop,
        stats=stats,
        owner_enabled=owner_enabled,
        dashboard_url=dashboard_url,
        logout_url=logout_url,
        customer_shops_url=customer_shops_url,
        browse_url=browse_url,
        nearby_url=nearby_url,
        offers_url=offers_url,
        qr_url=qr_url,
    )


@bp.route("/welcome/owner")
def owner_choice():
    db = get_db()
    views = current_app.view_functions
    current_shop = _get_current_shop(db)

    if current_shop and request.args.get("choose") != "1":
        if "owner.dashboard" in views:
            return redirect(url_for("owner.dashboard"))

    login_url = url_for("owner.login") if "owner.login" in views else "/login"
    register_url = url_for("owner.register") if "owner.register" in views else "/register"

    return render_page(
        OWNER_CHOICE_HTML,
        title=tr("title_owner_choice"),
        login_url=login_url,
        register_url=register_url,
    )

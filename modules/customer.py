import json
import math
import re
import urllib.parse
import uuid
from datetime import datetime, timedelta, timezone

from flask import (
    Blueprint, current_app, flash, jsonify, make_response,
    redirect, request, send_from_directory, session, url_for,
)

import config
from core.db import add_column_if_missing, get_db, register_schema_init
from core.i18n import CATEGORIES, register_translations, tr
from core.ui import register_nav_item, render_page

bp = Blueprint("customer", __name__)

VISITOR_COOKIE = "sh_vid"
RECENT_ITEMS_COOKIE = "sh_ritems"
HALF_LIFE_DAYS = 7.0
DEDUP_SECONDS = 4.0
PER_PAGE = 24
EVENT_WEIGHTS = {"filter_select": 2.0, "shop_visit": 3.0, "action_click": 5.0}


def _init_customer_schema(conn):
    conn.execute("""
        CREATE TABLE IF NOT EXISTS shop_views (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            visitor_id TEXT NOT NULL, shop_key TEXT NOT NULL,
            event_type TEXT NOT NULL, weight REAL NOT NULL DEFAULT 1.0,
            created_at TEXT NOT NULL
        )
    """)
    conn.execute("CREATE INDEX IF NOT EXISTS idx_sv_visitor ON shop_views (visitor_id)")
    add_column_if_missing(conn, "items", "mrp", "REAL")
    add_column_if_missing(conn, "items", "description", "TEXT DEFAULT ''")
    add_column_if_missing(conn, "items", "is_trending", "INTEGER NOT NULL DEFAULT 0")
    add_column_if_missing(conn, "items", "is_new", "INTEGER NOT NULL DEFAULT 0")
    add_column_if_missing(conn, "items", "views_count", "INTEGER NOT NULL DEFAULT 0")
    conn.execute("""
        CREATE TABLE IF NOT EXISTS item_images (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            item_id INTEGER NOT NULL, shop_id INTEGER NOT NULL,
            filename TEXT NOT NULL, created_at TEXT NOT NULL,
            FOREIGN KEY (item_id) REFERENCES items (id) ON DELETE CASCADE,
            FOREIGN KEY (shop_id) REFERENCES shops (id) ON DELETE CASCADE
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS item_reviews (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            item_id INTEGER NOT NULL, shop_id INTEGER NOT NULL,
            reviewer_name TEXT NOT NULL, rating INTEGER NOT NULL,
            comment TEXT DEFAULT '', created_at TEXT NOT NULL,
            FOREIGN KEY (item_id) REFERENCES items (id) ON DELETE CASCADE,
            FOREIGN KEY (shop_id) REFERENCES shops (id) ON DELETE CASCADE
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS shop_reviews (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            shop_id INTEGER NOT NULL, reviewer_name TEXT NOT NULL,
            rating INTEGER NOT NULL, comment TEXT DEFAULT '', created_at TEXT NOT NULL,
            FOREIGN KEY (shop_id) REFERENCES shops (id) ON DELETE CASCADE
        )
    """)
    conn.execute("CREATE INDEX IF NOT EXISTS idx_items_shop ON items (shop_id, id DESC)")


register_schema_init(_init_customer_schema)

register_translations({
    "en": {
        "nav_browse": "Browse Clothes", "nav_shops": "All Shops",
        "title_home": "Browse Clothes", "home_heading": "Explore Clothing Across Shops",
        "home_subtitle": "Scroll down like Flipkart — 6 articles fit per phone screen.",
        "visit_other_stores": "Visit other stores as well",
        "qr_opened_note": "Store QR opened",
        "search_label": "Search", "search_placeholder": "Shirt, jeans, color, shop...",
        "shop_select_label": "Select Shop (Ranked For You)", "all_shops_option": "All Shops (Recommended)",
        "only_in_stock": "In stock only", "btn_search": "Search", "btn_reset": "Reset",
        "btn_shop_offers": "Offers", "btn_shop_qr": "Shop QR", "btn_call": "Call",
        "btn_whatsapp": "WhatsApp", "btn_website": "Website", "btn_directions": "Directions",
        "btn_open_map": "Map", "btn_claim_shop": "Owner? Add Stock",
        "no_items_found": "No clothes matched your filter.",
        "title_shops": "All Shops", "shops_heading": "All Registered Shops",
        "shops_subtitle": "Tap any shop to view its New Updates, Trending Articles, Recent items, and reviews.",
        "total_items_label": "Items", "available_label": "In Stock",
        "btn_view_clothes": "Open Shop", "btn_view_details": "View Details",
        "no_shops_yet": "No shops registered yet.", "flash_shop_not_found": "Shop not found.",
        "flash_item_not_found": "Article not found.",
        "rec_heading": "Recommended Shops", "rec_filter_ph": "Search shop name or area...",
        "rec_reset_btn": "Reset My Picks", "rec_reset_done": "Personal ranking reset.",
        "rec_empty": "No shops match.", "tag_top_pick": "Top Pick", "tag_recent": "Recent",
        "tag_trending": "Popular", "tag_live": "Live", "tag_directory": "Directory",
        "opt_live": "Live", "opt_dir": "Dir", "views_label": "views", "your_visits_label": "visits",
        "dir_card_note": "Saved in your directory database. Live stock not uploaded yet.",
        "tab_all": "All", "tab_new": "New Updates", "tab_trending": "Trending",
        "tab_recent": "Recent", "tab_reviews": "Reviews",
        "sec_new": "New Updates & Arrivals", "sec_trending": "Trending Articles",
        "sec_recent": "Recently Viewed", "sec_catalog": "All Articles",
        "sort_label": "Sort", "sort_recommended": "Recommended", "sort_trending": "Trending",
        "sort_newest": "Newest", "sort_price_asc": "Price: Low-High", "sort_price_desc": "Price: High-Low",
        "sort_rating": "Top Rated", "load_more": "Load More", "loading_more": "Loading...",
        "all_loaded": "All {n} articles shown", "off_label": "off",
        "rev_write_heading": "Write a Review", "rev_name_label": "Your Name (optional)",
        "rev_name_ph": "e.g., Aman", "rev_rating_label": "Rating *", "rev_comment_label": "Comment",
        "rev_comment_ph": "Fabric, pricing, fitting...", "rev_submit_btn": "Submit Review",
        "rev_empty": "No reviews yet.", "rev_del": "Delete", "rev_saved": "Review posted!",
        "rev_deleted": "Review deleted.", "rev_invalid": "Pick 1 to 5 stars.",
        "rev_owner_only": "Only this shop owner can delete reviews.",
        "item_back_shop": "Back to {shop_name}", "item_more_shop": "More from {shop_name}",
        "item_edit_owner": "Edit Article", "item_qty_left": "{n} in stock",
    },
    "hi": {
        "nav_browse": "कपड़े देखें", "nav_shops": "सभी दुकानें",
        "title_home": "कपड़े देखें", "home_heading": "सभी दुकानों के कपड़े",
        "home_subtitle": "फ़ोन स्क्रीन पर एक साथ 6 आर्टिकल्स देखें।",
        "visit_other_stores": "अन्य दुकानें भी देखें",
        "qr_opened_note": "स्टोर QR से खुला",
        "search_label": "सर्च", "search_placeholder": "शर्ट, जींस, रंग, दुकान...",
        "shop_select_label": "दुकान चुनें", "all_shops_option": "सभी दुकानें",
        "only_in_stock": "सिर्फ उपलब्ध", "btn_search": "खोजें", "btn_reset": "रीसेट",
        "btn_shop_offers": "ऑफर", "btn_shop_qr": "शॉप QR", "btn_call": "कॉल",
        "btn_whatsapp": "WhatsApp", "btn_website": "वेबसाइट", "btn_directions": "रास्ता",
        "btn_open_map": "मैप", "btn_claim_shop": "दुकानदार हैं? जोड़ें",
        "no_items_found": "कोई कपड़ा नहीं मिला।",
        "title_shops": "सभी दुकानें", "shops_heading": "सभी रजिस्टर्ड दुकानें",
        "shops_subtitle": "किसी भी दुकान पर क्लिक करके New Updates, Trending और रिव्यू देखें।",
        "total_items_label": "आइटम", "available_label": "उपलब्ध",
        "btn_view_clothes": "दुकान खोलें", "btn_view_details": "देखें",
        "no_shops_yet": "अभी कोई दुकान नहीं है।", "flash_shop_not_found": "दुकान नहीं मिली।",
        "flash_item_not_found": "आर्टिकल नहीं मिला।",
        "rec_heading": "रेकमेंडेड दुकानें", "rec_filter_ph": "दुकान खोजें...",
        "rec_reset_btn": "पसंद रीसेट", "rec_reset_done": "रैंकिंग रीसेट हुई।",
        "rec_empty": "कोई दुकान नहीं मिली।", "tag_top_pick": "पसंदीदा", "tag_recent": "हाल में",
        "tag_trending": "लोकप्रिय", "tag_live": "लाइव", "tag_directory": "डायरेक्टरी",
        "opt_live": "लाइव", "opt_dir": "डायरेक्टरी", "views_label": "व्यूज़", "your_visits_label": "विज़िट",
        "dir_card_note": "डायरेक्टरी में सेव है। लाइव स्टॉक अभी अपलोड नहीं है।",
        "tab_all": "सभी", "tab_new": "New Updates", "tab_trending": "Trending",
        "tab_recent": "Recent", "tab_reviews": "रिव्यू",
        "sec_new": "New Updates & Arrivals", "sec_trending": "Trending Articles",
        "sec_recent": "हाल ही में देखे", "sec_catalog": "सारे आर्टिकल्स",
        "sort_label": "क्रम", "sort_recommended": "रेकमेंडेड", "sort_trending": "Trending",
        "sort_newest": "सबसे नए", "sort_price_asc": "कीमत: कम-ज़्यादा", "sort_price_desc": "कीमत: ज़्यादा-कम",
        "sort_rating": "टॉप रेटेड", "load_more": "और लोड करें", "loading_more": "लोड हो रहा है...",
        "all_loaded": "सभी {n} आर्टिकल्स दिखे", "off_label": "छूट",
        "rev_write_heading": "रिव्यू लिखें", "rev_name_label": "नाम (वैकल्पिक)",
        "rev_name_ph": "Aman", "rev_rating_label": "रेटिंग *", "rev_comment_label": "कमेंट",
        "rev_comment_ph": "क्वालिटी, रेट, फिटिंग...", "rev_submit_btn": "सबमिट करें",
        "rev_empty": "अभी कोई रिव्यू नहीं।", "rev_del": "डिलीट", "rev_saved": "रिव्यू सेव हुआ!",
        "rev_deleted": "रिव्यू हटाया गया।", "rev_invalid": "1 से 5 स्टार चुनें।",
        "rev_owner_only": "सिर्फ़ दुकानदार रिव्यू हटा सकता है।",
        "item_back_shop": "{shop_name} पर वापस", "item_more_shop": "{shop_name} से और",
        "item_edit_owner": "एडिट करें", "item_qty_left": "{n} उपलब्ध",
    },
    "pa": {
        "nav_browse": "ਕੱਪੜੇ ਦੇਖੋ", "nav_shops": "ਸਾਰੀਆਂ ਦੁਕਾਨਾਂ",
        "title_home": "ਕੱਪੜੇ ਦੇਖੋ", "home_heading": "ਸਾਰੀਆਂ ਦੁਕਾਨਾਂ ਦੇ ਕੱਪੜੇ",
        "home_subtitle": "ਫ਼ੋਨ ਸਕ੍ਰੀਨ 'ਤੇ ਇੱਕੋ ਵਾਰ 6 ਆਰਟੀਕਲ ਦੇਖੋ।",
        "visit_other_stores": "ਹੋਰ ਦੁਕਾਨਾਂ ਵੀ ਦੇਖੋ",
        "qr_opened_note": "ਸਟੋਰ QR ਤੋਂ ਖੁੱਲ੍ਹਿਆ",
        "search_label": "ਖੋਜੋ", "search_placeholder": "ਸ਼ਰਟ, ਜੀਨਸ, ਦੁਕਾਨ...",
        "shop_select_label": "ਦੁਕਾਨ ਚੁਣੋ", "all_shops_option": "ਸਾਰੀਆਂ ਦੁਕਾਨਾਂ",
        "only_in_stock": "ਸਿਰਫ਼ ਉਪਲਬਧ", "btn_search": "ਖੋਜੋ", "btn_reset": "ਰੀਸੈੱਟ",
        "btn_shop_offers": "ਆਫ਼ਰ", "btn_shop_qr": "ਸ਼ਾਪ QR", "btn_call": "ਕਾਲ",
        "btn_whatsapp": "WhatsApp", "btn_website": "ਵੈੱਬਸਾਈਟ", "btn_directions": "ਰਸਤਾ",
        "btn_open_map": "ਮੈਪ", "btn_claim_shop": "ਦੁਕਾਨਦਾਰ ਹੋ? ਜੋੜੋ",
        "no_items_found": "ਕੋਈ ਕੱਪੜਾ ਨਹੀਂ ਮਿਲਿਆ।",
        "title_shops": "ਸਾਰੀਆਂ ਦੁਕਾਨਾਂ", "shops_heading": "ਸਾਰੀਆਂ ਰਜਿਸਟਰਡ ਦੁਕਾਨਾਂ",
        "shops_subtitle": "ਕਿਸੇ ਵੀ ਦੁਕਾਨ 'ਤੇ ਕਲਿੱਕ ਕਰਕੇ New Updates, Trending ਤੇ ਰੀਵਿਊ ਦੇਖੋ।",
        "total_items_label": "ਆਈਟਮਾਂ", "available_label": "ਉਪਲਬਧ",
        "btn_view_clothes": "ਦੁਕਾਨ ਖੋਲ੍ਹੋ", "btn_view_details": "ਦੇਖੋ",
        "no_shops_yet": "ਹਾਲੇ ਕੋਈ ਦੁਕਾਨ ਨਹੀਂ।", "flash_shop_not_found": "ਦੁਕਾਨ ਨਹੀਂ ਮਿਲੀ।",
        "flash_item_not_found": "ਆਰਟੀਕਲ ਨਹੀਂ ਮਿਲਿਆ।",
        "rec_heading": "ਸਿਫ਼ਾਰਸ਼ੀ ਦੁਕਾਨਾਂ", "rec_filter_ph": "ਦੁਕਾਨ ਖੋਜੋ...",
        "rec_reset_btn": "ਪਸੰਦ ਰੀਸੈੱਟ", "rec_reset_done": "ਰੈਂਕਿੰਗ ਰੀਸੈੱਟ ਹੋਈ।",
        "rec_empty": "ਕੋਈ ਦੁਕਾਨ ਨਹੀਂ ਮਿਲੀ।", "tag_top_pick": "ਪਸੰਦੀਦਾ", "tag_recent": "ਹਾਲ ਹੀ",
        "tag_trending": "ਮਸ਼ਹੂਰ", "tag_live": "ਲਾਈਵ", "tag_directory": "ਡਾਇਰੈਕਟਰੀ",
        "opt_live": "ਲਾਈਵ", "opt_dir": "ਡਾਇਰੈਕਟਰੀ", "views_label": "ਵਿਊਜ਼", "your_visits_label": "ਵਿਜ਼ਿਟ",
        "dir_card_note": "ਡਾਇਰੈਕਟਰੀ ਵਿੱਚ ਸੇਵ ਹੈ। ਲਾਈਵ ਸਟਾਕ ਹਾਲੇ ਅਪਲੋਡ ਨਹੀਂ।",
        "tab_all": "ਸਾਰੇ", "tab_new": "New Updates", "tab_trending": "Trending",
        "tab_recent": "Recent", "tab_reviews": "ਰੀਵਿਊ",
        "sec_new": "New Updates & Arrivals", "sec_trending": "Trending Articles",
        "sec_recent": "ਹਾਲ ਹੀ ਵਿੱਚ ਦੇਖੇ", "sec_catalog": "ਸਾਰੇ ਆਰਟੀਕਲ",
        "sort_label": "ਕ੍ਰਮ", "sort_recommended": "ਸਿਫ਼ਾਰਸ਼ੀ", "sort_trending": "Trending",
        "sort_newest": "ਸਭ ਤੋਂ ਨਵੇਂ", "sort_price_asc": "ਕੀਮਤ: ਘੱਟ-ਵੱਧ", "sort_price_desc": "ਕੀਮਤ: ਵੱਧ-ਘੱਟ",
        "sort_rating": "ਟੌਪ ਰੇਟਡ", "load_more": "ਹੋਰ ਲੋਡ ਕਰੋ", "loading_more": "ਲੋਡ ਹੋ ਰਿਹਾ...",
        "all_loaded": "ਸਾਰੇ {n} ਆਰਟੀਕਲ ਦਿਖਾਏ ਗਏ", "off_label": "ਛੋਟ",
        "rev_write_heading": "ਰੀਵਿਊ ਲਿਖੋ", "rev_name_label": "ਨਾਮ (ਵਿਕਲਪਿਕ)",
        "rev_name_ph": "Aman", "rev_rating_label": "ਰੇਟਿੰਗ *", "rev_comment_label": "ਟਿੱਪਣੀ",
        "rev_comment_ph": "ਕੁਆਲਿਟੀ, ਰੇਟ...", "rev_submit_btn": "ਭੇਜੋ",
        "rev_empty": "ਹਾਲੇ ਕੋਈ ਰੀਵਿਊ ਨਹੀਂ।", "rev_del": "ਮਿਟਾਓ", "rev_saved": "ਰੀਵਿਊ ਸੇਵ ਹੋਇਆ!",
        "rev_deleted": "ਰੀਵਿਊ ਮਿਟਾਇਆ ਗਿਆ।", "rev_invalid": "1 ਤੋਂ 5 ਸਟਾਰ ਚੁਣੋ।",
        "rev_owner_only": "ਸਿਰਫ਼ ਦੁਕਾਨਦਾਰ ਮਿਟਾ ਸਕਦਾ ਹੈ।",
        "item_back_shop": "{shop_name} 'ਤੇ ਵਾਪਸ", "item_more_shop": "{shop_name} ਤੋਂ ਹੋਰ",
        "item_edit_owner": "ਐਡਿਟ ਕਰੋ", "item_qty_left": "{n} ਉਪਲਬਧ",
    },
})

register_nav_item("nav_browse", "customer.home", role="all", order=10)
register_nav_item("nav_shops", "customer.shops_list", role="all", order=20)


# ---------- Helpers ----------

def _norm(t): return re.sub(r"[^a-z0-9]+", " ", (t or "").lower()).strip()
def _tel(p): return re.sub(r"[^0-9+]", "", p or "")
def _wa(num):
    d = re.sub(r"\D", "", num or "")
    if len(d) == 10: d = "91" + d
    elif len(d) == 11 and d.startswith("0"): d = "91" + d[1:]
    return f"https://wa.me/{d}" if 11 <= len(d) <= 15 else ""
def _web(raw):
    u = (raw or "").strip()
    if not u: return ""
    if not u.lower().startswith(("http://", "https://")):
        if "." in u and " " not in u and not u.lower().startswith(("javascript:", "data:")): u = "https://" + u
        else: return ""
    p = urllib.parse.urlparse(u)
    return u if p.scheme in ("http", "https") and p.netloc else ""
def _maps(raw, name="", addr=""):
    u = (raw or "").strip()
    if u:
        if not u.lower().startswith(("http://", "https://")) and any(h in u.lower() for h in ("maps.app.goo.gl/", "goo.gl/maps", "google.com/maps")): u = "https://" + u
        p = urllib.parse.urlparse(u)
        if p.scheme in ("http", "https") and p.netloc: return u
    q = f"{name} {addr}".strip()
    return f"https://www.google.com/maps/search/?api=1&query={urllib.parse.quote_plus(q)}" if q else ""
def _dirs(name, addr="", area="", lat=None, lng=None):
    dest = f"{lat},{lng}" if (lat is not None and lng is not None) else ", ".join(x.strip() for x in (name, addr, area) if x and x.strip())
    return "https://www.google.com/maps/dir/?" + urllib.parse.urlencode({"api": "1", "destination": dest, "travelmode": "driving"}) if dest else ""
def _table_exists(db, n): return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (n,)).fetchone() is not None
def _utc_now(): return datetime.now(timezone.utc)
def _parse_utc(s):
    try: return datetime.strptime(s, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
    except (TypeError, ValueError): return None

def _vid():
    raw = (request.cookies.get(VISITOR_COOKIE) or "").strip()
    return (raw, False) if re.fullmatch(r"[a-f0-9]{32}", raw) else (uuid.uuid4().hex, True)

def _ritems():
    raw = (request.cookies.get(RECENT_ITEMS_COOKIE) or "").strip()
    out = []
    for p in raw.split(","):
        if p.isdigit() and int(p) not in out: out.append(int(p))
    return out[:15]

def _cookies(resp_body, vid, is_new, rids=None):
    r = make_response(resp_body)
    if is_new: r.set_cookie(VISITOR_COOKIE, vid, max_age=365*86400, httponly=True, samesite="Lax")
    if rids is not None: r.set_cookie(RECENT_ITEMS_COOKIE, ",".join(str(x) for x in rids[:15]), max_age=90*86400, httponly=True, samesite="Lax")
    return r

def _record_event(db, vid, key, ev):
    if ev not in EVENT_WEIGHTS or not vid or not key: return False
    now = _utc_now()
    last = db.execute("SELECT created_at FROM shop_views WHERE visitor_id=? AND shop_key=? AND event_type=? ORDER BY id DESC LIMIT 1", (vid, key, ev)).fetchone()
    if last:
        ldt = _parse_utc(last["created_at"])
        if ldt and (now - ldt).total_seconds() < DEDUP_SECONDS: return False
    db.execute("INSERT INTO shop_views (visitor_id, shop_key, event_type, weight, created_at) VALUES (?,?,?,?,?)",
               (vid, key, ev, EVENT_WEIGHTS[ev], now.strftime("%Y-%m-%d %H:%M:%S")))
    db.commit()
    return True

def _valid_key(db, key):
    m = re.fullmatch(r"(reg|dir):(\d+)", (key or "").strip())
    if not m: return False
    if m.group(1) == "reg": return db.execute("SELECT 1 FROM shops WHERE id=?", (int(m.group(2)),)).fetchone() is not None
    return _table_exists(db, "directory_shops") and db.execute("SELECT 1 FROM directory_shops WHERE id=?", (int(m.group(2)),)).fetchone() is not None

def _item_ratings(db, ids):
    if not ids or not _table_exists(db, "item_reviews"): return {}
    ph = ",".join("?" for _ in ids)
    return {r["item_id"]: (round(float(r["a"]), 1), int(r["c"])) for r in db.execute(f"SELECT item_id, AVG(rating) a, COUNT(*) c FROM item_reviews WHERE item_id IN ({ph}) GROUP BY item_id", ids).fetchall()}

def _photo_counts(db, ids):
    if not ids or not _table_exists(db, "item_images"): return {}
    ph = ",".join("?" for _ in ids)
    return {r["item_id"]: int(r["c"]) for r in db.execute(f"SELECT item_id, COUNT(*) c FROM item_images WHERE item_id IN ({ph}) GROUP BY item_id", ids).fetchall()}

def _fmt_item(row, rmap, pmap, cutoff):
    d = dict(row)
    price = float(d.get("price") or 0)
    mrp = float(d["mrp"]) if d.get("mrp") not in (None, "") else None
    disc = int(round(((mrp - price) / mrp) * 100)) if (mrp and mrp > price and mrp > 0) else 0
    avg_r, r_cnt = rmap.get(d["id"], (0.0, 0))
    return {
        "id": d["id"], "shop_id": d["shop_id"], "shop_name": d.get("shop_name", ""),
        "city_area": d.get("city_area", ""), "name": d.get("name", ""),
        "category": d.get("category", "Other"), "size": d.get("size", ""), "color": d.get("color", ""),
        "price": price, "price_fmt": f"{int(price):,}" if price == int(price) else f"{price:,.2f}",
        "mrp": mrp, "mrp_fmt": (f"{int(mrp):,}" if mrp == int(mrp) else f"{mrp:,.2f}") if mrp else "",
        "discount_pct": disc, "quantity": int(d.get("quantity") or 0),
        "in_stock": int(d.get("in_stock") or 0) == 1 and int(d.get("quantity") or 0) > 0,
        "image_filename": ("/uploads/" + d["image_filename"]) if d.get("image_filename") else "",
        "photo_count": (1 if d.get("image_filename") else 0) + pmap.get(d["id"], 0),
        "is_trending": int(d.get("is_trending") or 0) == 1,
        "is_new": int(d.get("is_new") or 0) == 1 or (d.get("updated_at") or "") >= cutoff,
        "views_count": int(d.get("views_count") or 0), "avg_rating": avg_r, "review_count": r_cnt,
        "item_url": f"/item/{d['id']}", "shop_url": f"/shop/{d['shop_id']}",
    }

def _query_items(db, scores, search="", reg_shop_id="", cat="", only_stock="", tab="all", sort_by="recommended", page=1):
    sql = "SELECT items.*, shops.shop_name, shops.city_area FROM items JOIN shops ON items.shop_id=shops.id WHERE items.in_stock=1 AND items.quantity>0"
    params = []
    if search:
        lk = f"%{search}%"
        sql += " AND (items.name LIKE ? OR items.color LIKE ? OR items.size LIKE ? OR items.category LIKE ? OR shops.shop_name LIKE ?)"
        params.extend([lk, lk, lk, lk, lk])
    if reg_shop_id: sql += " AND items.shop_id=?"; params.append(reg_shop_id)
    if cat: sql += " AND items.category=?"; params.append(cat)
    if only_stock == "1": sql += " AND items.in_stock=1 AND items.quantity>0"
    rows = db.execute(sql, params).fetchall()
    if not rows: return [], 0, False
    cutoff = (datetime.now() - timedelta(days=7)).strftime("%Y-%m-%d %H:%M")
    rmap = _item_ratings(db, [r["id"] for r in rows])
    items = []
    for r in rows:
        d = dict(r)
        ar, rc = rmap.get(d["id"], (0.0, 0))
        d["_ar"], d["_rc"] = ar, rc
        d["_ts"] = int(d.get("is_trending") or 0) * 100 + int(d.get("views_count") or 0) * 2 + ar * 5
        d["_nw"] = 1 if (int(d.get("is_new") or 0) == 1 or (d.get("updated_at") or "") >= cutoff) else 0
        items.append(d)
    if tab == "new":
        items = [x for x in items if x["_nw"] == 1] or items
        items.sort(key=lambda x: (x.get("updated_at") or "", x["id"]), reverse=True)
    elif tab == "trending":
        items.sort(key=lambda x: (-x["_ts"], -x["id"]))
    elif tab == "recent":
        items.sort(key=lambda x: -x["id"])
    elif sort_by == "trending":
        items.sort(key=lambda x: (-x["_ts"], -x["id"]))
    elif sort_by == "newest":
        items.sort(key=lambda x: (x.get("updated_at") or "", x["id"]), reverse=True)
    elif sort_by == "price_asc":
        items.sort(key=lambda x: (float(x.get("price") or 0), -x["id"]))
    elif sort_by == "price_desc":
        items.sort(key=lambda x: (-float(x.get("price") or 0), -x["id"]))
    elif sort_by == "rating":
        items.sort(key=lambda x: (-x["_ar"], -x["_rc"], -x["id"]))
    elif reg_shop_id:
        items.sort(key=lambda x: (-(int(x.get("is_trending") or 0)*50 + int(x.get("is_new") or 0)*20 + int(x.get("views_count") or 0)), -x["id"]))
    else:
        items.sort(key=lambda x: (-scores.get(x["shop_id"], 0.0), -x["_ts"]*0.2, -x["id"]))
    total = len(items)
    sliced = items[(page - 1) * PER_PAGE : page * PER_PAGE]
    pmap = _photo_counts(db, [x["id"] for x in sliced])
    return [_fmt_item(x, rmap, pmap, cutoff) for x in sliced], total, (page * PER_PAGE < total)

def _shop_highlights(db, shop_id, rids):
    cutoff = (datetime.now() - timedelta(days=7)).strftime("%Y-%m-%d %H:%M")
    rows = db.execute("SELECT items.*, shops.shop_name, shops.city_area FROM items JOIN shops ON items.shop_id=shops.id WHERE items.shop_id=? AND items.in_stock=1 AND items.quantity>0", (shop_id,)).fetchall()
    if not rows: return [], [], []
    ids = [r["id"] for r in rows]
    rmap, pmap = _item_ratings(db, ids), _photo_counts(db, ids)
    all_it = [_fmt_item(r, rmap, pmap, cutoff) for r in rows]
    by_id = {x["id"]: x for x in all_it}
    # Up to 6 articles per highlight section so a single phone screen shows 6 boxes cleanly
    new_u = sorted([x for x in all_it if x["is_new"]] or all_it, key=lambda x: (x["id"]), reverse=True)[:6]
    trend = sorted(all_it, key=lambda x: (-(100 if x["is_trending"] else 0) - x["views_count"]*2 - x["avg_rating"]*5, -x["id"]))[:6]
    rec = [by_id[i] for i in rids if i in by_id][:6]
    return new_u, trend, rec

def _load_ranked_shops(db, vid):
    can_reg = "owner.register" in current_app.view_functions
    s_ratings = {r["shop_id"]: (round(float(r["a"]), 1), int(r["c"])) for r in db.execute("SELECT shop_id, AVG(rating) a, COUNT(*) c FROM shop_reviews GROUP BY shop_id").fetchall()} if _table_exists(db, "shop_reviews") else {}
    cnts = {r["shop_id"]: (r["t"] or 0, r["a"] or 0) for r in db.execute("SELECT shop_id, COUNT(*) t, SUM(CASE WHEN in_stock=1 AND quantity>0 THEN 1 ELSE 0 END) a FROM items GROUP BY shop_id").fetchall()}
    dir_rows = [dict(r) for r in db.execute("SELECT * FROM directory_shops ORDER BY shop_name").fetchall()] if _table_exists(db, "directory_shops") else []
    dir_norm = {}
    for d in dir_rows:
        n = _norm(d.get("shop_name", ""))
        if n and n not in dir_norm: dir_norm[n] = d
    matched, d2c, out = set(), {}, []
    for s in [dict(r) for r in db.execute("SELECT * FROM shops ORDER BY shop_name").fetchall()]:
        dm = dir_norm.get(_norm(s["shop_name"]))
        if dm: matched.add(dm["id"]); d2c[f"dir:{dm['id']}"] = f"reg:{s['id']}"
        tot, av = cnts.get(s["id"], (0, 0))
        ar, rc = s_ratings.get(s["id"], (0.0, 0))
        area = (s.get("city_area") or "").strip() or ((dm.get("area_city") or "").strip() if dm else "")
        addr = (s.get("address") or "").strip() or ((dm.get("address") or "").strip() if dm else "")
        ph = (s.get("phone") or "").strip() or ((dm.get("phone") or "").strip() if dm else "")
        lat = s.get("latitude") if s.get("latitude") is not None else (dm.get("latitude") if dm else None)
        lng = s.get("longitude") if s.get("longitude") is not None else (dm.get("longitude") if dm else None)
        out.append({
            "shop_key": f"reg:{s['id']}", "select_value": str(s["id"]), "id": s["id"], "is_registered": True,
            "shop_name": s["shop_name"], "owner_name": (s.get("owner_name") or "").strip(),
            "city_area": area, "address": addr, "phone": ph, "phone_tel": _tel(ph),
            "whatsapp_url": _wa(((dm.get("whatsapp") or "").strip() if dm else "") or ph),
            "website_url": _web(dm.get("website_url", "") if dm else ""),
            "maps_url": _maps(dm.get("google_maps_url", "") if dm else "", s["shop_name"], addr or area),
            "directions_url": _dirs(s["shop_name"], addr, area, lat, lng),
            "category_tags": (dm.get("category_tags") or "").strip() if dm else "",
            "timings": (dm.get("timings") or "").strip() if dm else "",
            "notes": (dm.get("notes") or "").strip() if dm else "",
            "avg_rating": ar, "review_count": rc, "total_items": tot, "available_items": av,
            "target_url": url_for("customer.shop_view", shop_id=s["id"]), "register_url": "",
            "search_blob": " ".join([s["shop_name"], s.get("owner_name", ""), area, addr, ph]).lower(),
        })
    for d in dir_rows:
        if d["id"] in matched: continue
        area, addr, ph = (d.get("area_city") or "").strip(), (d.get("address") or "").strip(), (d.get("phone") or "").strip()
        lat, lng = d.get("latitude"), d.get("longitude")
        rp = {"shop_name": d["shop_name"], "city_area": area[:80], "phone": ph, "address": addr, "map_source": "directory"}
        if lat is not None and lng is not None: rp["lat"], rp["lng"] = lat, lng
        out.append({
            "shop_key": f"dir:{d['id']}", "select_value": f"dir_{d['id']}", "id": d["id"], "is_registered": False,
            "shop_name": d["shop_name"], "owner_name": (d.get("owner_name") or "").strip(),
            "city_area": area, "address": addr, "phone": ph, "phone_tel": _tel(ph),
            "whatsapp_url": _wa((d.get("whatsapp") or "").strip() or ph),
            "website_url": _web(d.get("website_url", "")),
            "maps_url": _maps(d.get("google_maps_url", ""), d["shop_name"], addr or area),
            "directions_url": _dirs(d["shop_name"], addr, area, lat, lng),
            "category_tags": (d.get("category_tags") or "").strip(),
            "timings": (d.get("timings") or "").strip(), "notes": (d.get("notes") or "").strip(),
            "avg_rating": 0.0, "review_count": 0, "total_items": 0, "available_items": 0,
            "target_url": url_for("customer.directory_shop_view", dir_id=d["id"]),
            "register_url": f"/register?{urllib.parse.urlencode(rp)}" if can_reg else "",
            "search_blob": " ".join([d["shop_name"], d.get("owner_name", ""), area, addr, ph]).lower(),
        })
    now, pscore, pcnt, gscore, gcnt = _utc_now(), {}, {}, {}, {}
    for vr in db.execute("SELECT visitor_id, shop_key, weight, created_at FROM shop_views ORDER BY id DESC LIMIT 5000").fetchall():
        ck = d2c.get(vr["shop_key"], vr["shop_key"])
        dt = _parse_utc(vr["created_at"])
        w = float(vr["weight"]) * (0.5 ** (max(0.0, (now - dt).total_seconds() / 86400.0) / HALF_LIFE_DAYS)) if dt else 0.0
        gscore[ck] = gscore.get(ck, 0.0) + w; gcnt[ck] = gcnt.get(ck, 0) + 1
        if vid and vr["visitor_id"] == vid: pscore[ck] = pscore.get(ck, 0.0) + w; pcnt[ck] = pcnt.get(ck, 0) + 1
    has_hist = False
    for s in out:
        k = s["shop_key"]
        pc, gc = pcnt.get(k, 0), gcnt.get(k, 0)
        if pc > 0: has_hist = True
        sb = 1.5 if s["available_items"] > 0 else (0.5 if s["is_registered"] else 0.0)
        s["score"] = round(3.0 * pscore.get(k, 0.0) + 0.6 * math.log1p(pc) + 0.8 * math.log1p(gc) + sb, 3)
        s["personal_views"], s["global_views"] = pc, gc
        s["rec_tag"] = "top_pick" if pc >= 2 else ("recent" if pc == 1 else ("trending" if gc >= 2 else ("live" if s["available_items"] > 0 else "directory")))
    out.sort(key=lambda x: (-x["score"], -x["personal_views"], -x["global_views"], x["shop_name"].lower()))
    for i, s in enumerate(out, 1): s["rank"] = i
    return out, d2c, has_hist


# ---------- Shared CSS (Flipkart 6-box mobile grid + Visit Other Stores banner) ----------

SHOP_CSS = """
<style>
  .other-stores-bar {
    display: flex;
    justify-content: space-between;
    align-items: center;
    gap: 8px;
    background: #eff6ff;
    border: 1.5px solid #93c5fd;
    border-radius: 10px;
    padding: 8px 12px;
    margin-bottom: 12px;
    flex-wrap: wrap;
  }
  .other-stores-btn {
    background: #1e3a8a;
    color: #fff;
    text-decoration: none;
    font-weight: 700;
    font-size: 0.84rem;
    padding: 6px 12px;
    border-radius: 999px;
    white-space: nowrap;
  }
  .other-stores-btn:hover { background: #172554; }
  /* Flipkart-style compact 6-box grid on one phone screen (2 cols x 3 rows) */
  .fk-grid { display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:8px; }
  @media (min-width:640px){ .fk-grid{ grid-template-columns:repeat(3,minmax(0,1fr)); gap:10px; } }
  @media (min-width:960px){ .fk-grid{ grid-template-columns:repeat(4,minmax(0,1fr)); gap:12px; } }
  .fk-card {
    background:#fff; border:1px solid #e5e7eb; border-radius:10px;
    overflow:hidden; text-decoration:none; color:inherit;
    display:flex; flex-direction:column; transition:border-color .12s;
  }
  .fk-card:hover { border-color:#2563eb; }
  .fk-img-box { position:relative; width:100%; height:118px; background:#f1f5f9; overflow:hidden; }
  @media (min-width:640px){ .fk-img-box{ height:152px; } }
  .fk-img-box img { width:100%; height:100%; object-fit:cover; display:block; }
  .fk-img-ph { width:100%; height:100%; display:flex; align-items:center; justify-content:center; font-size:2.1rem; background:linear-gradient(135deg,#e0e7ff,#f8fafc); }
  .fk-tl { position:absolute; top:5px; left:5px; display:flex; gap:3px; flex-wrap:wrap; }
  .fk-tag { font-size:0.62rem; font-weight:800; padding:2px 5px; border-radius:4px; color:#fff; }
  .fk-hot { background:#ea580c; } .fk-new { background:#2563eb; } .fk-out { background:#dc2626; }
  .fk-rt { position:absolute; top:5px; right:5px; background:rgba(21,128,61,.92); color:#fff; font-size:0.64rem; font-weight:700; padding:1px 5px; border-radius:4px; }
  .fk-pc { position:absolute; bottom:4px; right:4px; background:rgba(17,24,39,.72); color:#fff; font-size:0.62rem; padding:1px 5px; border-radius:4px; }
  .fk-body { padding:6px 7px 7px; display:flex; flex-direction:column; gap:2px; flex:1; }
  .fk-title { font-size:0.78rem; font-weight:700; color:#111827; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
  .fk-price-row { display:flex; align-items:baseline; gap:4px; overflow:hidden; white-space:nowrap; }
  .fk-price { font-size:0.88rem; font-weight:800; color:#111827; }
  .fk-mrp { font-size:0.69rem; color:#6b7280; text-decoration:line-through; }
  .fk-off { font-size:0.68rem; font-weight:700; color:#15803d; }
  .fk-meta { font-size:0.68rem; color:#6b7280; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
  .tab-bar { display:flex; gap:6px; overflow-x:auto; padding-bottom:4px; margin-bottom:12px; }
  .tab-pill { padding:7px 12px; border-radius:999px; background:#e5e7eb; color:#111827; font-size:0.84rem; font-weight:700; text-decoration:none; white-space:nowrap; }
  .tab-pill.active { background:#1e3a8a; color:#fff; }
  .sec-head { display:flex; justify-content:space-between; align-items:center; margin:14px 2px 8px; }
  .sec-head h3 { font-size:1rem; }
  .hero-acts { display:flex; gap:6px; flex-wrap:wrap; margin-top:8px; }
  .rev-card { border-bottom:1px solid #e5e7eb; padding:10px 0; }
  .rec-strip { display:grid; grid-template-columns:repeat(auto-fill,minmax(170px,1fr)); gap:8px; max-height:220px; overflow-y:auto; }
  .rec-chip { display:flex; flex-direction:column; gap:2px; text-decoration:none; color:inherit; background:#f8fafc; border:1px solid #e2e8f0; border-radius:10px; padding:8px 10px; font-size:0.82rem; }
  .rec-chip.active { background:#dbeafe; border-color:#1e3a8a; }
  .load-wrap { text-align:center; margin-top:14px; }
</style>
"""

ITEM_CARD_MACRO = """
{% macro render_fk_card(it, show_shop=False) -%}
<a class="fk-card" href="{{ it['item_url'] }}">
  <div class="fk-img-box">
    {% if it['image_filename'] %}<img src="{{ it['image_filename'] }}" alt="{{ it['name'] }}" loading="lazy">{% else %}<div class="fk-img-ph">👕</div>{% endif %}
    <div class="fk-tl">
      {% if not it['in_stock'] %}<span class="fk-tag fk-out">OUT</span>{% endif %}
      {% if it['is_trending'] %}<span class="fk-tag fk-hot">HOT</span>{% elif it['is_new'] %}<span class="fk-tag fk-new">NEW</span>{% endif %}
    </div>
    {% if it['review_count'] > 0 %}<span class="fk-rt">{{ it['avg_rating'] }}★</span>{% endif %}
    {% if it['photo_count'] > 1 %}<span class="fk-pc">📸 {{ it['photo_count'] }}</span>{% endif %}
  </div>
  <div class="fk-body">
    <div class="fk-title">{{ it['name'] }}</div>
    <div class="fk-price-row">
      <span class="fk-price">₹{{ it['price_fmt'] }}</span>
      {% if it['mrp_fmt'] and it['discount_pct'] > 0 %}<span class="fk-mrp">₹{{ it['mrp_fmt'] }}</span><span class="fk-off">{{ it['discount_pct'] }}% {{ t['off_label'] }}</span>{% endif %}
    </div>
    <div class="fk-meta">{% if show_shop %}🏪 {{ it['shop_name'] }}{% else %}{{ cat_labels.get(it['category'], it['category']) }}{% if it['size'] %} • {{ it['size'] }}{% endif %}{% endif %}</div>
  </div>
</a>
{%- endmacro %}
"""

TRACK_JS = """
<script>
document.addEventListener("click", (e) => {
  const el = e.target.closest("[data-track-shop]");
  if (!el) return;
  const payload = JSON.stringify({ shop_key: el.dataset.trackShop, event_type: el.dataset.trackEvent || "action_click" });
  try {
    if (navigator.sendBeacon) navigator.sendBeacon("/api/track_shop", new Blob([payload], { type: "application/json" }));
    else fetch("/api/track_shop", { method: "POST", headers: { "Content-Type": "application/json" }, body: payload, keepalive: true }).catch(() => {});
  } catch (err) {}
});
</script>
"""

INFINITE_JS = """
<script>
(function () {
  const grid = document.getElementById("infiniteGrid");
  const btn = document.getElementById("btnLoadMore");
  const status = document.getElementById("loadStatus");
  if (!grid || !btn) return;
  let page = Number(grid.dataset.page || 1);
  let hasMore = grid.dataset.hasMore === "1";
  let loading = false;
  const offLabel = grid.dataset.offLabel || "off";
  const allLoadedTpl = grid.dataset.allLoaded || "All {n} articles shown";

  function makeCard(it, showShop) {
    const a = document.createElement("a"); a.className = "fk-card"; a.href = it.item_url;
    const ib = document.createElement("div"); ib.className = "fk-img-box";
    if (it.image_filename) {
      const img = document.createElement("img"); img.src =  it.image_filename; img.alt = it.name; img.loading = "lazy"; ib.appendChild(img);
    } else {
      const ph = document.createElement("div"); ph.className = "fk-img-ph"; ph.textContent = "👕"; ib.appendChild(ph);
    }
    const tl = document.createElement("div"); tl.className = "fk-tl";
    if (!it.in_stock) { const b = document.createElement("span"); b.className = "fk-tag fk-out"; b.textContent = "OUT"; tl.appendChild(b); }
    if (it.is_trending) { const b = document.createElement("span"); b.className = "fk-tag fk-hot"; b.textContent = "HOT"; tl.appendChild(b); }
    else if (it.is_new) { const b = document.createElement("span"); b.className = "fk-tag fk-new"; b.textContent = "NEW"; tl.appendChild(b); }
    ib.appendChild(tl);
    if (it.review_count > 0) { const rt = document.createElement("span"); rt.className = "fk-rt"; rt.textContent = it.avg_rating + "★"; ib.appendChild(rt); }
    if (it.photo_count > 1) { const pc = document.createElement("span"); pc.className = "fk-pc"; pc.textContent = "📸 " + it.photo_count; ib.appendChild(pc); }

    const bd = document.createElement("div"); bd.className = "fk-body";
    const tt = document.createElement("div"); tt.className = "fk-title"; tt.textContent = it.name; bd.appendChild(tt);
    const pr = document.createElement("div"); pr.className = "fk-price-row";
    const p1 = document.createElement("span"); p1.className = "fk-price"; p1.textContent = "₹" + it.price_fmt; pr.appendChild(p1);
    if (it.mrp_fmt && it.discount_pct > 0) {
      const m = document.createElement("span"); m.className = "fk-mrp"; m.textContent = "₹" + it.mrp_fmt; pr.appendChild(m);
      const o = document.createElement("span"); o.className = "fk-off"; o.textContent = it.discount_pct + "% " + offLabel; pr.appendChild(o);
    }
    bd.appendChild(pr);
    const mt = document.createElement("div"); mt.className = "fk-meta";
    mt.textContent = showShop ? ("🏪 " + it.shop_name) : (it.category + (it.size ? " • " + it.size : ""));
    bd.appendChild(mt);
    a.appendChild(ib); a.appendChild(bd);
    return a;
  }

  async function loadNext() {
    if (loading || !hasMore) return;
    loading = true; btn.disabled = true; btn.textContent = grid.dataset.loadingText || "Loading...";
    const params = new URLSearchParams({
      page: String(page + 1),
      shop_id: grid.dataset.shopId || "",
      q: grid.dataset.q || "",
      category: grid.dataset.cat || "",
      only_stock: grid.dataset.stock || "",
      tab: grid.dataset.tab || "all",
      sort: grid.dataset.sort || "recommended"
    });
    try {
      const r = await fetch("/api/items?" + params.toString());
      const d = await r.json();
      const showShop = grid.dataset.showShop === "1";
      (d.items || []).forEach((it) => grid.appendChild(makeCard(it, showShop)));
      page = d.page; hasMore = !!d.has_more;
      if (hasMore) { btn.disabled = false; btn.textContent = grid.dataset.moreText || "Load More"; }
      else { btn.style.display = "none"; status.textContent = allLoadedTpl.replace("{n}", d.total); }
    } catch (e) { btn.disabled = false; btn.textContent = grid.dataset.moreText || "Load More"; }
    loading = false;
  }
  btn.addEventListener("click", loadNext);
  if ("IntersectionObserver" in window) {
    new IntersectionObserver((es) => { if (es.some((e) => e.isIntersecting)) loadNext(); }, { rootMargin: "280px" }).observe(btn);
  }
})();
</script>
"""

BROWSE_HTML = SHOP_CSS + ITEM_CARD_MACRO + """
<div class="card">
  <h2 style="margin-bottom:4px;">{{ t['home_heading'] }}</h2>
  <p class="muted" style="margin-bottom:10px; font-size:0.88rem;">{{ t['home_subtitle'] }}</p>
  <form method="get" action="{{ url_for('customer.home') }}">
    <div class="form-grid">
      <div><label>{{ t['search_label'] }}</label><input type="text" name="q" value="{{ search }}" placeholder="{{ t['search_placeholder'] }}"></div>
      <div>
        <label>{{ t['shop_select_label'] }}</label>
        <select name="shop_id" onchange="this.form.submit()">
          <option value="">{{ t['all_shops_option'] }}</option>
          {% for s in ranked_shops %}<option value="{{ s['select_value'] }}" {% if s['select_value']==selected_shop_val %}selected{% endif %}>{{ s['shop_name'] }}{% if s['city_area'] %} ({{ s['city_area'] }}){% endif %}</option>{% endfor %}
        </select>
      </div>
      <div>
        <label>{{ t['category_label'] }}</label>
        <select name="category"><option value="">{{ t['all_categories_option'] }}</option>{% for c in categories %}<option value="{{ c }}" {% if c==selected_category %}selected{% endif %}>{{ cat_labels.get(c, c) }}</option>{% endfor %}</select>
      </div>
      <div>
        <label>{{ t['sort_label'] }}</label>
        <select name="sort">
          <option value="recommended" {% if sort_by=='recommended' %}selected{% endif %}>{{ t['sort_recommended'] }}</option>
          <option value="trending" {% if sort_by=='trending' %}selected{% endif %}>{{ t['sort_trending'] }}</option>
          <option value="newest" {% if sort_by=='newest' %}selected{% endif %}>{{ t['sort_newest'] }}</option>
          <option value="price_asc" {% if sort_by=='price_asc' %}selected{% endif %}>{{ t['sort_price_asc'] }}</option>
          <option value="price_desc" {% if sort_by=='price_desc' %}selected{% endif %}>{{ t['sort_price_desc'] }}</option>
          <option value="rating" {% if sort_by=='rating' %}selected{% endif %}>{{ t['sort_rating'] }}</option>
        </select>
      </div>
    </div>
    <div style="display:flex; gap:10px; align-items:center; flex-wrap:wrap;">
      <label style="display:flex; align-items:center; gap:5px; margin:0; cursor:pointer;"><input type="checkbox" name="only_stock" value="1" style="width:auto;" {% if only_stock=='1' %}checked{% endif %}> {{ t['only_in_stock'] }}</label>
      <button type="submit" class="btn btn-primary btn-sm">{{ t['btn_search'] }}</button>
      <a href="{{ url_for('customer.home') }}" class="btn btn-secondary btn-sm">{{ t['btn_reset'] }}</a>
    </div>
  </form>
</div>

{% if ranked_shops %}
  <div class="card">
    <div style="display:flex; justify-content:space-between; align-items:center; gap:8px; flex-wrap:wrap; margin-bottom:8px;">
      <h3 style="font-size:0.98rem;">✨ {{ t['rec_heading'] }} ({{ ranked_shops|length }})</h3>
      {% if has_hist %}<form method="post" action="{{ url_for('customer.reset_my_recs') }}"><input type="hidden" name="next" value="{{ url_for('customer.home') }}"><button type="submit" class="btn btn-secondary btn-sm">{{ t['rec_reset_btn'] }}</button></form>{% endif %}
    </div>
    <div class="rec-strip">
      {% for s in ranked_shops[:12] %}
        <a href="{{ s['target_url'] }}" class="rec-chip" data-track-shop="{{ s['shop_key'] }}" data-track-event="filter_select">
          <strong>#{{ s['rank'] }} {{ s['shop_name'] }}</strong>
          <span class="meta">{% if s['city_area'] %}{{ s['city_area'] }} • {% endif %}{% if s['is_registered'] %}{{ s['available_items'] }} {{ t['available_label'] }}{% else %}{{ t['tag_directory'] }}{% endif %}</span>
        </a>
      {% endfor %}
    </div>
  </div>
{% endif %}

{% if items %}
  <div class="fk-grid" id="infiniteGrid" data-page="1" data-has-more="{{ '1' if has_more else '0' }}" data-shop-id="" data-q="{{ search }}" data-cat="{{ selected_category }}" data-stock="{{ only_stock }}" data-tab="all" data-sort="{{ sort_by }}" data-show-shop="1" data-off-label="{{ t['off_label'] }}" data-more-text="{{ t['load_more'] }}" data-loading-text="{{ t['loading_more'] }}" data-all-loaded="{{ t['all_loaded'] }}">
    {% for it in items %}{{ render_fk_card(it, show_shop=True) }}{% endfor %}
  </div>
  <div class="load-wrap">
    {% if has_more %}<button type="button" id="btnLoadMore" class="btn btn-primary btn-sm">{{ t['load_more'] }}</button>{% endif %}
    <div id="loadStatus" class="meta" style="margin-top:6px;">{% if not has_more %}{{ t['all_loaded'].format(n=total_items) }}{% endif %}</div>
  </div>
{% else %}
  <div class="card" style="text-align:center; padding:24px;"><p class="muted">{{ t['no_items_found'] }}</p></div>
{% endif %}
""" + INFINITE_JS + TRACK_JS

SHOP_VIEW_HTML = SHOP_CSS + ITEM_CARD_MACRO + """
<div class="other-stores-bar">
  <span class="meta" style="color:#1e3a8a; font-weight:700;">
    {% if from_qr %}📱 {{ t['qr_opened_note'] }} • {% endif %}🏪 {{ shop['shop_name'] }}
  </span>
  <a href="{{ url_for('customer.shops_list') }}" class="other-stores-btn">← {{ t['visit_other_stores'] }}</a>
</div>

<div class="card" style="padding:12px 14px; margin-bottom:12px;">
  <div style="display:flex; justify-content:space-between; align-items:flex-start; gap:8px; flex-wrap:wrap;">
    <div>
      <h2 style="font-size:1.25rem; margin-bottom:2px;">🏪 {{ shop['shop_name'] }}</h2>
      <div class="meta">
        {% if shop['owner_name'] %}{{ shop['owner_name'] }}{% endif %}
        {% if shop['city_area'] %} • 📍 {{ shop['city_area'] }}{% endif %}
        {% if shop['avg_rating'] > 0 %} • <strong style="color:#15803d;">{{ shop['avg_rating'] }}★ ({{ shop['review_count'] }})</strong>{% endif %}
        • {{ shop['total_items'] }} {{ t['total_items_label'] }}
      </div>
    </div>
  </div>
  <div class="hero-acts">
    {% if offers_enabled %}<a href="/shop/{{ shop['id'] }}/offers" class="btn btn-primary btn-sm" data-track-shop="{{ shop['shop_key'] }}">🏷️ {{ t['btn_shop_offers'] }}</a>{% endif %}
    {% if qr_enabled %}<a href="{{ shop_qr_url }}" class="btn btn-secondary btn-sm">📱 {{ t['btn_shop_qr'] }}</a>{% endif %}
    {% if shop['phone_tel'] %}<a href="tel:{{ shop['phone_tel'] }}" class="btn btn-success btn-sm" data-track-shop="{{ shop['shop_key'] }}">📞 {{ t['btn_call'] }}</a>{% endif %}
    {% if shop['whatsapp_url'] %}<a href="{{ shop['whatsapp_url'] }}" target="_blank" rel="noopener noreferrer" class="btn btn-success btn-sm" data-track-shop="{{ shop['shop_key'] }}">💬 {{ t['btn_whatsapp'] }}</a>{% endif %}
    {% if shop['directions_url'] %}<a href="{{ shop['directions_url'] }}" target="_blank" rel="noopener noreferrer" class="btn btn-secondary btn-sm" data-track-shop="{{ shop['shop_key'] }}">🧭 {{ t['btn_directions'] }}</a>{% endif %}
    {% if shop['website_url'] %}<a href="{{ shop['website_url'] }}" target="_blank" rel="noopener noreferrer" class="btn btn-secondary btn-sm" data-track-shop="{{ shop['shop_key'] }}">🌐 {{ t['btn_website'] }}</a>{% endif %}
  </div>
</div>

<div class="tab-bar">
  <a href="{{ url_for('customer.shop_view', shop_id=shop['id'], tab='all') }}" class="tab-pill{% if tab=='all' %} active{% endif %}">🛍️ {{ t['tab_all'] }}</a>
  <a href="{{ url_for('customer.shop_view', shop_id=shop['id'], tab='new') }}" class="tab-pill{% if tab=='new' %} active{% endif %}">🆕 {{ t['tab_new'] }}</a>
  <a href="{{ url_for('customer.shop_view', shop_id=shop['id'], tab='trending') }}" class="tab-pill{% if tab=='trending' %} active{% endif %}">🔥 {{ t['tab_trending'] }}</a>
  <a href="{{ url_for('customer.shop_view', shop_id=shop['id'], tab='recent') }}" class="tab-pill{% if tab=='recent' %} active{% endif %}">🕒 {{ t['tab_recent'] }}</a>
  <a href="{{ url_for('customer.shop_view', shop_id=shop['id'], tab='reviews') }}" class="tab-pill{% if tab=='reviews' %} active{% endif %}">⭐ {{ t['tab_reviews'] }} ({{ shop['review_count'] }})</a>
</div>

{% if tab == 'reviews' %}
  <div class="card">
    <h3 style="margin-bottom:8px;">{{ t['rev_write_heading'] }}</h3>
    <form method="post" action="{{ url_for('customer.post_shop_review', shop_id=shop['id']) }}">
      <div class="form-grid">
        <div><label>{{ t['rev_name_label'] }}</label><input type="text" name="reviewer_name" placeholder="{{ t['rev_name_ph'] }}"></div>
        <div><label>{{ t['rev_rating_label'] }}</label><select name="rating" required><option value="5">★★★★★ (5)</option><option value="4">★★★★ (4)</option><option value="3">★★★ (3)</option><option value="2">★★ (2)</option><option value="1">★ (1)</option></select></div>
      </div>
      <div style="margin-bottom:8px;"><label>{{ t['rev_comment_label'] }}</label><textarea name="comment" rows="2" placeholder="{{ t['rev_comment_ph'] }}"></textarea></div>
      <button type="submit" class="btn btn-primary btn-sm">{{ t['rev_submit_btn'] }}</button>
    </form>
  </div>
  <div class="card">
    {% if reviews %}
      {% for r in reviews %}
        <div class="rev-card">
          <div style="display:flex; justify-content:space-between; align-items:center; gap:6px;">
            <strong>{{ r['reviewer_name'] }} — <span style="color:#d97706;">{{ '★' * r['rating'] }}</span></strong>
            {% if session.get('shop_id') == shop['id'] %}
              <form method="post" action="{{ url_for('customer.delete_shop_review', review_id=r['id']) }}"><button type="submit" class="btn btn-danger btn-sm">{{ t['rev_del'] }}</button></form>
            {% endif %}
          </div>
          {% if r['comment'] %}<div class="meta" style="color:#1f2937; margin-top:2px;">{{ r['comment'] }}</div>{% endif %}
          <div class="meta" style="font-size:0.74rem;">{{ r['created_at'] }}</div>
        </div>
      {% endfor %}
    {% else %}
      <p class="muted">{{ t['rev_empty'] }}</p>
    {% endif %}
  </div>
{% else %}
  {% if tab == 'all' and not search and not selected_category %}
    {% if new_updates %}
      <div class="sec-head"><h3>🆕 {{ t['sec_new'] }}</h3><a class="meta" href="{{ url_for('customer.shop_view', shop_id=shop['id'], tab='new') }}">See all →</a></div>
      <div class="fk-grid">{% for it in new_updates %}{{ render_fk_card(it) }}{% endfor %}</div>
    {% endif %}
    {% if trending_items %}
      <div class="sec-head"><h3>🔥 {{ t['sec_trending'] }}</h3><a class="meta" href="{{ url_for('customer.shop_view', shop_id=shop['id'], tab='trending') }}">See all →</a></div>
      <div class="fk-grid">{% for it in trending_items %}{{ render_fk_card(it) }}{% endfor %}</div>
    {% endif %}
    {% if recent_viewed %}
      <div class="sec-head"><h3>🕒 {{ t['sec_recent'] }}</h3></div>
      <div class="fk-grid">{% for it in recent_viewed %}{{ render_fk_card(it) }}{% endfor %}</div>
    {% endif %}
  {% endif %}

  <details class="card" style="padding:8px 12px; margin:10px 0 8px;" {% if search or selected_category or (sort_by and sort_by != 'recommended') %}open{% endif %}><summary style="cursor:pointer; font-weight:700; font-size:0.86rem; color:#1e3a8a; display:flex; justify-content:space-between; align-items:center; list-style:none;"><span>🔍 Search / Category / Sort</span><span class="meta"><strong>{{ total_items }}</strong> {{ t['total_items_label'] }} ▾</span></summary><div style="margin-top:8px;"><form method="get" action="{{ url_for('customer.shop_view', shop_id=shop['id']) }}">
      <input type="hidden" name="tab" value="{{ tab }}">
      <div class="form-grid" style="margin-bottom:8px;">
        <div><input type="text" name="q" value="{{ search }}" placeholder="{{ t['search_placeholder'] }}"></div>
        <div><select name="category"><option value="">{{ t['all_categories_option'] }}</option>{% for c in categories %}<option value="{{ c }}" {% if c==selected_category %}selected{% endif %}>{{ cat_labels.get(c, c) }}</option>{% endfor %}</select></div>
        <div>
          <select name="sort">
            <option value="recommended" {% if sort_by=='recommended' %}selected{% endif %}>{{ t['sort_recommended'] }}</option>
            <option value="trending" {% if sort_by=='trending' %}selected{% endif %}>{{ t['sort_trending'] }}</option>
            <option value="newest" {% if sort_by=='newest' %}selected{% endif %}>{{ t['sort_newest'] }}</option>
            <option value="price_asc" {% if sort_by=='price_asc' %}selected{% endif %}>{{ t['sort_price_asc'] }}</option>
            <option value="price_desc" {% if sort_by=='price_desc' %}selected{% endif %}>{{ t['sort_price_desc'] }}</option>
            <option value="rating" {% if sort_by=='rating' %}selected{% endif %}>{{ t['sort_rating'] }}</option>
          </select>
        </div>
      </div>
      <div style="display:flex; gap:8px; align-items:center; flex-wrap:wrap;">
        <button type="submit" class="btn btn-primary btn-sm">{{ t['btn_search'] }}</button>
        <a href="{{ url_for('customer.shop_view', shop_id=shop['id'], tab=tab) }}" class="btn btn-secondary btn-sm">{{ t['btn_reset'] }}</a>
        <span class="meta" style="margin-left:auto;"><strong>{{ total_items }}</strong> {{ t['total_items_label'] }}</span>
      </div>
    </form></div></details>

  {% if items %}
    <div class="fk-grid" id="infiniteGrid" data-page="1" data-has-more="{{ '1' if has_more else '0' }}" data-shop-id="{{ shop['id'] }}" data-q="{{ search }}" data-cat="{{ selected_category }}" data-stock="{{ only_stock }}" data-tab="{{ tab }}" data-sort="{{ sort_by }}" data-show-shop="0" data-off-label="{{ t['off_label'] }}" data-more-text="{{ t['load_more'] }}" data-loading-text="{{ t['loading_more'] }}" data-all-loaded="{{ t['all_loaded'] }}">
      {% for it in items %}{{ render_fk_card(it) }}{% endfor %}
    </div>
    <div class="load-wrap">
      {% if has_more %}<button type="button" id="btnLoadMore" class="btn btn-primary btn-sm">{{ t['load_more'] }}</button>{% endif %}
      <div id="loadStatus" class="meta" style="margin-top:6px;">{% if not has_more %}{{ t['all_loaded'].format(n=total_items) }}{% endif %}</div>
    </div>
  {% else %}
    <div class="card" style="text-align:center; padding:24px;"><p class="muted">{{ t['no_items_found'] }}</p></div>
  {% endif %}
{% endif %}
""" + INFINITE_JS + TRACK_JS

DIR_SHOP_HTML = SHOP_CSS + """
<div class="other-stores-bar">
  <span class="meta" style="color:#1e3a8a; font-weight:700;">🏪 {{ shop['shop_name'] }}</span>
  <a href="{{ url_for('customer.shops_list') }}" class="other-stores-btn">← {{ t['visit_other_stores'] }}</a>
</div>
<div class="card">
  <h2 style="margin-bottom:6px;">🏪 {{ shop['shop_name'] }}</h2>
  <p class="muted" style="margin-bottom:10px;">{{ t['dir_card_note'] }}</p>
  {% if shop['owner_name'] %}<div class="meta">👤 {{ shop['owner_name'] }}</div>{% endif %}
  {% if shop['city_area'] %}<div class="meta">📍 {{ shop['city_area'] }}</div>{% endif %}
  {% if shop['address'] %}<div class="meta">{{ shop['address'] }}</div>{% endif %}
  {% if shop['phone'] %}<div class="meta">📞 <strong>{{ shop['phone'] }}</strong></div>{% endif %}
  <div class="hero-acts">
    {% if shop['register_url'] %}<a href="{{ shop['register_url'] }}" class="btn btn-success btn-sm">{{ t['btn_claim_shop'] }}</a>{% endif %}
    {% if shop['phone_tel'] %}<a href="tel:{{ shop['phone_tel'] }}" class="btn btn-primary btn-sm">📞 {{ t['btn_call'] }}</a>{% endif %}
    {% if shop['whatsapp_url'] %}<a href="{{ shop['whatsapp_url'] }}" target="_blank" rel="noopener noreferrer" class="btn btn-success btn-sm">💬 {{ t['btn_whatsapp'] }}</a>{% endif %}
    {% if shop['website_url'] %}<a href="{{ shop['website_url'] }}" target="_blank" rel="noopener noreferrer" class="btn btn-primary btn-sm">🌐 {{ t['btn_website'] }}</a>{% endif %}
    {% if shop['directions_url'] %}<a href="{{ shop['directions_url'] }}" target="_blank" rel="noopener noreferrer" class="btn btn-secondary btn-sm">🧭 {{ t['btn_directions'] }}</a>{% endif %}
  </div>
</div>
"""

ITEM_VIEW_HTML = SHOP_CSS + ITEM_CARD_MACRO + """
<div class="other-stores-bar">
  <a href="/shop/{{ item['shop_id'] }}" class="btn btn-secondary btn-sm">← {{ t['item_back_shop'].format(shop_name=shop['shop_name']) }}</a>
  <a href="{{ url_for('customer.shops_list') }}" class="other-stores-btn">{{ t['visit_other_stores'] }}</a>
</div>

<div class="card">
  {% if gallery %}
    <img id="mainGalImg" src="{{ gallery[0] }}" alt="{{ item['name'] }}" style="width:100%; max-height:360px; object-fit:cover; border-radius:10px; background:#f1f5f9;">
    {% if gallery|length > 1 %}
      <div style="display:flex; gap:6px; overflow-x:auto; margin-top:8px;">
        {% for fn in gallery %}<img src="{{ fn }}" alt="thumb" onclick="document.getElementById('mainGalImg').src=this.src;" style="width:62px; height:62px; object-fit:cover; border-radius:7px; border:2px solid #cbd5e1; cursor:pointer; flex-shrink:0;">{% endfor %}
      </div>
    {% endif %}
  {% else %}
    <div style="height:220px; border-radius:10px; background:#e0e7ff; display:flex; align-items:center; justify-content:center; font-size:4rem;">👕</div>
  {% endif %}

  <div style="margin-top:12px;">
    <div style="display:flex; gap:6px; flex-wrap:wrap; margin-bottom:4px;">
      {% if item['in_stock'] %}<span class="badge badge-ok">{{ t['item_qty_left'].format(n=item['quantity']) }}</span>{% else %}<span class="badge badge-no">OUT</span>{% endif %}
      {% if item['is_trending'] %}<span class="badge badge-warn">🔥 HOT</span>{% endif %}
      {% if item['is_new'] %}<span class="badge badge-info">🆕 NEW</span>{% endif %}
      {% if item['review_count'] > 0 %}<span class="badge badge-ok">{{ item['avg_rating'] }}★ ({{ item['review_count'] }})</span>{% endif %}
    </div>
    <h2 style="margin-bottom:4px;">{{ item['name'] }}</h2>
    <div class="fk-price-row" style="margin-bottom:6px;">
      <span style="font-size:1.4rem; font-weight:800;">₹{{ item['price_fmt'] }}</span>
      {% if item['mrp_fmt'] and item['discount_pct'] > 0 %}<span style="text-decoration:line-through; color:#6b7280;">₹{{ item['mrp_fmt'] }}</span><span style="color:#15803d; font-weight:700;">{{ item['discount_pct'] }}% {{ t['off_label'] }}</span>{% endif %}
    </div>
    <div class="meta">{{ cat_labels.get(item['category'], item['category']) }}{% if item['size'] %} • {{ t['size_label'] }}: {{ item['size'] }}{% endif %}{% if item['color'] %} • {{ t['color_label'] }}: {{ item['color'] }}{% endif %}</div>
    {% if item['description'] %}<p style="margin-top:8px; font-size:0.92rem; color:#374151;">{{ item['description'] }}</p>{% endif %}
    <div class="hero-acts" style="margin-top:12px;">
      {% if shop['phone_tel'] %}<a href="tel:{{ shop['phone_tel'] }}" class="btn btn-primary btn-sm">📞 {{ t['btn_call'] }}</a>{% endif %}
      {% if shop['whatsapp_url'] %}<a href="{{ shop['whatsapp_url'] }}" target="_blank" rel="noopener noreferrer" class="btn btn-success btn-sm">💬 {{ t['btn_whatsapp'] }}</a>{% endif %}
      {% if shop['directions_url'] %}<a href="{{ shop['directions_url'] }}" target="_blank" rel="noopener noreferrer" class="btn btn-secondary btn-sm">🧭 {{ t['btn_directions'] }}</a>{% endif %}
      {% if session.get('shop_id') == shop['id'] %}<a href="/edit_item/{{ item['id'] }}" class="btn btn-secondary btn-sm">✏️ {{ t['item_edit_owner'] }}</a>{% endif %}
    </div>
  </div>
</div>

<div class="card">
  <h3 style="margin-bottom:8px;">⭐ {{ t['rev_write_heading'] }}</h3>
  <form method="post" action="{{ url_for('customer.post_item_review', item_id=item['id']) }}">
    <div class="form-grid">
      <div><label>{{ t['rev_name_label'] }}</label><input type="text" name="reviewer_name" placeholder="{{ t['rev_name_ph'] }}"></div>
      <div><label>{{ t['rev_rating_label'] }}</label><select name="rating" required><option value="5">★★★★★ (5)</option><option value="4">★★★★ (4)</option><option value="3">★★★ (3)</option><option value="2">★★ (2)</option><option value="1">★ (1)</option></select></div>
    </div>
    <div style="margin-bottom:8px;"><label>{{ t['rev_comment_label'] }}</label><textarea name="comment" rows="2" placeholder="{{ t['rev_comment_ph'] }}"></textarea></div>
    <button type="submit" class="btn btn-primary btn-sm">{{ t['rev_submit_btn'] }}</button>
  </form>
  <div style="margin-top:12px;">
    {% if reviews %}
      {% for r in reviews %}
        <div class="rev-card">
          <div style="display:flex; justify-content:space-between; align-items:center;">
            <strong>{{ r['reviewer_name'] }} — <span style="color:#d97706;">{{ '★' * r['rating'] }}</span></strong>
            {% if session.get('shop_id') == shop['id'] %}<form method="post" action="{{ url_for('customer.delete_item_review', review_id=r['id']) }}"><button type="submit" class="btn btn-danger btn-sm">{{ t['rev_del'] }}</button></form>{% endif %}
          </div>
          {% if r['comment'] %}<div class="meta" style="color:#1f2937;">{{ r['comment'] }}</div>{% endif %}
          <div class="meta" style="font-size:0.74rem;">{{ r['created_at'] }}</div>
        </div>
      {% endfor %}
    {% else %}<p class="muted">{{ t['rev_empty'] }}</p>{% endif %}
  </div>
</div>

{% if more_items %}
  <div class="sec-head"><h3>{{ t['item_more_shop'].format(shop_name=shop['shop_name']) }}</h3></div>
  <div class="fk-grid">{% for it in more_items %}{{ render_fk_card(it) }}{% endfor %}</div>
{% endif %}
"""

SHOPS_HTML = SHOP_CSS + """
<div class="card">
  <div style="display:flex; justify-content:space-between; align-items:flex-start; gap:8px; flex-wrap:wrap;">
    <div><h2 style="margin-bottom:4px;">{{ t['shops_heading'] }}</h2><p class="muted">{{ t['shops_subtitle'] }}</p></div>
    {% if has_hist %}<form method="post" action="{{ url_for('customer.reset_my_recs') }}"><input type="hidden" name="next" value="{{ url_for('customer.shops_list') }}"><button type="submit" class="btn btn-secondary btn-sm">{{ t['rec_reset_btn'] }}</button></form>{% endif %}
  </div>
  <input type="text" id="allShopsSearch" placeholder="{{ t['rec_filter_ph'] }}" style="margin-top:10px;">
</div>
{% if ranked_shops %}
  <div class="items-grid" id="allShopsGrid">
    {% for s in ranked_shops %}
      <div class="card" style="margin:0; display:flex; flex-direction:column; gap:5px;" data-shop-tile="1" data-search="{{ s['search_blob'] }}">
        <div style="display:flex; justify-content:space-between; align-items:center; gap:6px;">
          <span class="badge badge-info">#{{ s['rank'] }}</span>
          {% if s['is_registered'] %}<span class="badge badge-ok">✅ {{ t['tag_live'] }} ({{ s['available_items'] }})</span>{% else %}<span class="badge badge-warn">📋 {{ t['tag_directory'] }}</span>{% endif %}
        </div>
        <h3>🏪 {{ s['shop_name'] }}</h3>
        {% if s['city_area'] %}<div class="meta">📍 {{ s['city_area'] }}</div>{% endif %}
        {% if s['phone'] %}<div class="meta">📞 {{ s['phone'] }}</div>{% endif %}
        {% if s['avg_rating'] > 0 %}<div class="meta" style="color:#15803d; font-weight:700;">{{ s['avg_rating'] }}★ ({{ s['review_count'] }})</div>{% endif %}
        <div class="hero-acts" style="margin-top:auto;">
          <a href="{{ s['target_url'] }}" class="btn btn-primary btn-sm" data-track-shop="{{ s['shop_key'] }}">{% if s['is_registered'] %}{{ t['btn_view_clothes'] }}{% else %}{{ t['btn_view_details'] }}{% endif %}</a>
          {% if s['is_registered'] and qr_enabled %}<a href="{{ url_for('qr_code.page', target='/shop/' ~ s['id'] ~ '?src=qr') }}" class="btn btn-secondary btn-sm">📱 QR</a>{% endif %}
          {% if s['directions_url'] %}<a href="{{ s['directions_url'] }}" target="_blank" rel="noopener noreferrer" class="btn btn-secondary btn-sm" data-track-shop="{{ s['shop_key'] }}">🧭</a>{% endif %}
        </div>
      </div>
    {% endfor %}
  </div>
{% else %}
  <div class="card" style="text-align:center; padding:24px;"><p class="muted">{{ t['no_shops_yet'] }}</p></div>
{% endif %}
<script>
const sf = document.getElementById("allShopsSearch");
if (sf) sf.addEventListener("input", () => {
  const q = sf.value.trim().toLowerCase();
  document.querySelectorAll("#allShopsGrid [data-shop-tile]").forEach((t) => { t.style.display = (!q || (t.dataset.search || "").includes(q)) ? "" : "none"; });
});
</script>
""" + TRACK_JS


# ---------- Routes ----------

@bp.route("/browse")
def home():
    db = get_db()
    vid, is_new = _vid()
    raw_sid = request.args.get("shop_id", "").strip()
    if raw_sid.startswith("dir_") and raw_sid[4:].isdigit():
        return redirect(url_for("customer.directory_shop_view", dir_id=int(raw_sid[4:])))
    if raw_sid.isdigit():
        return redirect(url_for("customer.shop_view", shop_id=int(raw_sid)))
    ranked, _, has_hist = _load_ranked_shops(db, vid)
    scores = {s["id"]: s["score"] for s in ranked if s["is_registered"]}
    search = request.args.get("q", "").strip()
    cat = request.args.get("category", "").strip()
    only_stock = request.args.get("only_stock", "").strip()
    sort_by = request.args.get("sort", "recommended").strip()
    items, total, has_more = _query_items(db, scores, search=search, cat=cat, only_stock=only_stock, sort_by=sort_by, page=1)
    html = render_page(BROWSE_HTML, title=tr("title_home"), ranked_shops=ranked, has_hist=has_hist, categories=CATEGORIES,
                       items=items, total_items=total, has_more=has_more, search=search, selected_shop_val="",
                       selected_category=cat, only_stock=only_stock, sort_by=sort_by)
    return _cookies(html, vid, is_new)


@bp.route("/shops")
def shops_list():
    db = get_db()
    vid, is_new = _vid()
    ranked, _, has_hist = _load_ranked_shops(db, vid)
    html = render_page(SHOPS_HTML, title=tr("title_shops"), ranked_shops=ranked, has_hist=has_hist, qr_enabled=("qr_code.page" in current_app.view_functions))
    return _cookies(html, vid, is_new)


@bp.route("/shop/<int:shop_id>")
def shop_view(shop_id):
    db = get_db()
    vid, is_new = _vid()
    _record_event(db, vid, f"reg:{shop_id}", "shop_visit")
    ranked, _, _ = _load_ranked_shops(db, vid)
    shop = next((s for s in ranked if s["is_registered"] and s["id"] == shop_id), None)
    if not shop:
        flash(tr("flash_shop_not_found"), "danger")
        return redirect(url_for("customer.shops_list"))
    tab = request.args.get("tab", "all").strip()
    if tab not in ("all", "new", "trending", "recent", "reviews"): tab = "all"
    search = request.args.get("q", "").strip()
    cat = request.args.get("category", "").strip()
    only_stock = request.args.get("only_stock", "").strip()
    sort_by = request.args.get("sort", "recommended").strip()
    from_qr = request.args.get("src", "").strip().lower() == "qr"
    new_u, trend, rec = _shop_highlights(db, shop_id, _ritems()) if tab == "all" else ([], [], [])
    items, total, has_more = ([], 0, False) if tab == "reviews" else _query_items(db, {}, search=search, reg_shop_id=str(shop_id), cat=cat, only_stock=only_stock, tab=tab, sort_by=sort_by, page=1)
    reviews = [dict(r) for r in db.execute("SELECT * FROM shop_reviews WHERE shop_id=? ORDER BY id DESC", (shop_id,)).fetchall()] if tab == "reviews" else []
    qr_enabled = "qr_code.page" in current_app.view_functions
    html = render_page(
        SHOP_VIEW_HTML, title=shop["shop_name"], shop=shop, tab=tab, from_qr=from_qr,
        categories=CATEGORIES, search=search, selected_category=cat, only_stock=only_stock, sort_by=sort_by,
        new_updates=new_u, trending_items=trend, recent_viewed=rec, items=items, total_items=total, has_more=has_more,
        reviews=reviews, offers_enabled=("offers.shop_offers" in current_app.view_functions),
        qr_enabled=qr_enabled, shop_qr_url=(url_for("qr_code.page", target=f"/shop/{shop_id}?src=qr") if qr_enabled else ""),
    )
    return _cookies(html, vid, is_new)


@bp.route("/directory-shop/<int:dir_id>")
def directory_shop_view(dir_id):
    db = get_db()
    vid, is_new = _vid()
    ranked, d2c, _ = _load_ranked_shops(db, vid)
    ck = d2c.get(f"dir:{dir_id}", f"dir:{dir_id}")
    shop = next((s for s in ranked if s["shop_key"] == ck), None)
    if not shop:
        flash(tr("flash_shop_not_found"), "danger")
        return redirect(url_for("customer.shops_list"))
    if shop["is_registered"]:
        return redirect(url_for("customer.shop_view", shop_id=shop["id"]))
    _record_event(db, vid, shop["shop_key"], "shop_visit")
    return _cookies(render_page(DIR_SHOP_HTML, title=shop["shop_name"], shop=shop), vid, is_new)


@bp.route("/item/<int:item_id>")
def item_view(item_id):
    db = get_db()
    vid, is_new = _vid()
    row = db.execute("SELECT items.*, shops.shop_name, shops.city_area FROM items JOIN shops ON items.shop_id=shops.id WHERE items.id=?", (item_id,)).fetchone()
    if not row:
        flash(tr("flash_item_not_found"), "danger")
        return redirect(url_for("customer.shops_list"))
    db.execute("UPDATE items SET views_count = COALESCE(views_count, 0) + 1 WHERE id = ?", (item_id,))
    db.commit()
    rids = [item_id] + [x for x in _ritems() if x != item_id]
    ranked, _, _ = _load_ranked_shops(db, vid)
    shop = next((s for s in ranked if s["is_registered"] and s["id"] == row["shop_id"]), None)
    cutoff = (datetime.now() - timedelta(days=7)).strftime("%Y-%m-%d %H:%M")
    rmap = _item_ratings(db, [item_id])
    pmap = _photo_counts(db, [item_id])
    item = _fmt_item(row, rmap, pmap, cutoff)
    item["description"] = row["description"] or ""
    gallery = ([row["image_filename"]] if row["image_filename"] else []) + [r["filename"] for r in db.execute("SELECT filename FROM item_images WHERE item_id=? ORDER BY id ASC", (item_id,)).fetchall()]
    reviews = [dict(r) for r in db.execute("SELECT * FROM item_reviews WHERE item_id=? ORDER BY id DESC", (item_id,)).fetchall()]
    mrows = db.execute("SELECT items.*, shops.shop_name, shops.city_area FROM items JOIN shops ON items.shop_id=shops.id WHERE items.shop_id=? AND items.id!=? ORDER BY id DESC LIMIT 6", (row["shop_id"], item_id)).fetchall()
    mids = [m["id"] for m in mrows]
    more_items = [_fmt_item(m, _item_ratings(db, mids), _photo_counts(db, mids), cutoff) for m in mrows]
    return _cookies(render_page(ITEM_VIEW_HTML, title=item["name"], item=item, shop=shop, gallery=gallery, reviews=reviews, more_items=more_items), vid, is_new, rids)


@bp.route("/api/items")
def api_items():
    db = get_db()
    vid, _ = _vid()
    try: page = max(1, int(request.args.get("page", 1)))
    except ValueError: page = 1
    ranked, _, _ = _load_ranked_shops(db, vid)
    scores = {s["id"]: s["score"] for s in ranked if s["is_registered"]}
    items, total, has_more = _query_items(
        db, scores, search=request.args.get("q", "").strip(), reg_shop_id=request.args.get("shop_id", "").strip(),
        cat=request.args.get("category", "").strip(), only_stock=request.args.get("only_stock", "").strip(),
        tab=request.args.get("tab", "all").strip(), sort_by=request.args.get("sort", "recommended").strip(), page=page,
    )
    return jsonify({"items": items, "page": page, "total": total, "has_more": has_more})


@bp.route("/shop/<int:shop_id>/review", methods=["POST"])
def post_shop_review(shop_id):
    try: rating = int(request.form.get("rating", 0))
    except ValueError: rating = 0
    if rating < 1 or rating > 5:
        flash(tr("rev_invalid"), "danger")
        return redirect(url_for("customer.shop_view", shop_id=shop_id, tab="reviews"))
    get_db().execute("INSERT INTO shop_reviews (shop_id, reviewer_name, rating, comment, created_at) VALUES (?,?,?,?,?)",
                     (shop_id, request.form.get("reviewer_name", "").strip()[:60] or "Customer", rating, request.form.get("comment", "").strip()[:500], datetime.now().strftime("%Y-%m-%d %H:%M")))
    get_db().commit()
    flash(tr("rev_saved"), "success")
    return redirect(url_for("customer.shop_view", shop_id=shop_id, tab="reviews"))


@bp.route("/shop/review/delete/<int:review_id>", methods=["POST"])
def delete_shop_review(review_id):
    db = get_db()
    row = db.execute("SELECT shop_id FROM shop_reviews WHERE id=?", (review_id,)).fetchone()
    if not row: return redirect(url_for("customer.shops_list"))
    if session.get("shop_id") != row["shop_id"]:
        flash(tr("rev_owner_only"), "danger")
        return redirect(url_for("customer.shop_view", shop_id=row["shop_id"], tab="reviews"))
    db.execute("DELETE FROM shop_reviews WHERE id=? AND shop_id=?", (review_id, session["shop_id"]))
    db.commit()
    flash(tr("rev_deleted"), "success")
    return redirect(url_for("customer.shop_view", shop_id=row["shop_id"], tab="reviews"))


@bp.route("/item/<int:item_id>/review", methods=["POST"])
def post_item_review(item_id):
    db = get_db()
    it = db.execute("SELECT shop_id FROM items WHERE id=?", (item_id,)).fetchone()
    if not it: return redirect(url_for("customer.shops_list"))
    try: rating = int(request.form.get("rating", 0))
    except ValueError: rating = 0
    if rating < 1 or rating > 5:
        flash(tr("rev_invalid"), "danger")
        return redirect(url_for("customer.item_view", item_id=item_id))
    db.execute("INSERT INTO item_reviews (item_id, shop_id, reviewer_name, rating, comment, created_at) VALUES (?,?,?,?,?,?)",
               (item_id, it["shop_id"], request.form.get("reviewer_name", "").strip()[:60] or "Customer", rating, request.form.get("comment", "").strip()[:500], datetime.now().strftime("%Y-%m-%d %H:%M")))
    db.commit()
    flash(tr("rev_saved"), "success")
    return redirect(url_for("customer.item_view", item_id=item_id))


@bp.route("/item/review/delete/<int:review_id>", methods=["POST"])
def delete_item_review(review_id):
    db = get_db()
    row = db.execute("SELECT item_id, shop_id FROM item_reviews WHERE id=?", (review_id,)).fetchone()
    if not row: return redirect(url_for("customer.shops_list"))
    if session.get("shop_id") != row["shop_id"]:
        flash(tr("rev_owner_only"), "danger")
        return redirect(url_for("customer.item_view", item_id=row["item_id"]))
    db.execute("DELETE FROM item_reviews WHERE id=? AND shop_id=?", (review_id, session["shop_id"]))
    db.commit()
    flash(tr("rev_deleted"), "success")
    return redirect(url_for("customer.item_view", item_id=row["item_id"]))


@bp.route("/api/track_shop", methods=["POST"])
def track_shop():
    db = get_db()
    vid, is_new = _vid()
    data = request.get_json(silent=True) or {}
    key, ev = str(data.get("shop_key", "")).strip(), str(data.get("event_type", "action_click")).strip()
    ok = ev in EVENT_WEIGHTS and _valid_key(db, key) and _record_event(db, vid, key, ev)
    return _cookies(jsonify({"ok": True, "recorded": ok}), vid, is_new)


@bp.route("/api/recommendations")
def api_recommendations():
    db = get_db()
    vid, is_new = _vid()
    ranked, _, has_hist = _load_ranked_shops(db, vid)
    return _cookies(jsonify({"has_personal_history": has_hist, "count": len(ranked), "shops": ranked}), vid, is_new)


@bp.route("/reset_my_recs", methods=["POST"])
def reset_my_recs():
    db = get_db()
    vid, is_new = _vid()
    db.execute("DELETE FROM shop_views WHERE visitor_id=?", (vid,))
    db.commit()
    flash(tr("rec_reset_done"), "success")
    nxt = request.form.get("next", "")
    p = urllib.parse.urlparse(nxt)
    if not nxt or p.scheme or p.netloc or not nxt.startswith("/") or nxt.startswith("//"):
        nxt = url_for("customer.shops_list")
    return _cookies(redirect(nxt), vid, is_new)


@bp.route("/uploads/<path:filename>")
def uploaded_file(filename):
    return send_from_directory(config.UPLOAD_FOLDER, filename)




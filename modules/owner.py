import math
import os
import re
import sqlite3
import uuid
from datetime import datetime
from functools import wraps

from flask import Blueprint, current_app, flash, jsonify, redirect, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

import config
from core.db import add_column_if_missing, get_db, register_schema_init
from core.i18n import CATEGORIES, register_translations, tr
from core.ui import register_nav_item, render_page

bp = Blueprint("owner", __name__)

MAX_ITEMS_PER_SHOP = 1500
MAX_PHOTOS_PER_SHOP = 2000
DASH_PER_PAGE = 24


# ---------- Safe Automatic Database Migration ----------

def _table_exists(conn, table_name):
    return conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
        (table_name,),
    ).fetchone() is not None


def _table_cols(conn, table_name):
    return {
        row[1]: row
        for row in conn.execute(f"PRAGMA table_info({table_name})").fetchall()
    }


def _ensure_owner_schema(conn):
    """Safely creates/upgrades shops, items, item_images & item_reviews without deleting existing data."""
    # 1. Safe upgrades on shops table (if present)
    if _table_exists(conn, "shops"):
        add_column_if_missing(conn, "shops", "city_area", "TEXT DEFAULT ''")
        add_column_if_missing(conn, "shops", "phone", "TEXT DEFAULT ''")
        add_column_if_missing(conn, "shops", "address", "TEXT DEFAULT ''")
        add_column_if_missing(conn, "shops", "latitude", "REAL")
        add_column_if_missing(conn, "shops", "longitude", "REAL")
        add_column_if_missing(conn, "shops", "place_id", "TEXT DEFAULT ''")
        add_column_if_missing(conn, "shops", "map_source", "TEXT DEFAULT ''")

    # 2. Safe upgrades on items table (if present)
    if _table_exists(conn, "items"):
        add_column_if_missing(conn, "items", "mrp", "REAL")
        add_column_if_missing(conn, "items", "description", "TEXT DEFAULT ''")
        add_column_if_missing(conn, "items", "is_trending", "INTEGER NOT NULL DEFAULT 0")
        add_column_if_missing(conn, "items", "is_new", "INTEGER NOT NULL DEFAULT 0")
        add_column_if_missing(conn, "items", "views_count", "INTEGER NOT NULL DEFAULT 0")
        add_column_if_missing(conn, "items", "qr_token", "TEXT")
        add_column_if_missing(conn, "items", "sku_key", "TEXT DEFAULT ''")

    # 3. Create or safely migrate item_images table
    conn.execute("""
        CREATE TABLE IF NOT EXISTS item_images (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            item_id INTEGER NOT NULL,
            shop_id INTEGER NOT NULL DEFAULT 0,
            filename TEXT DEFAULT '',
            created_at TEXT DEFAULT '',
            FOREIGN KEY (item_id) REFERENCES items (id) ON DELETE CASCADE,
            FOREIGN KEY (shop_id) REFERENCES shops (id) ON DELETE CASCADE
        )
    """)

    img_cols = _table_cols(conn, "item_images")
    if "item_id" not in img_cols:
        conn.execute("ALTER TABLE item_images ADD COLUMN item_id INTEGER NOT NULL DEFAULT 0")
    if "shop_id" not in img_cols:
        conn.execute("ALTER TABLE item_images ADD COLUMN shop_id INTEGER NOT NULL DEFAULT 0")
    if "filename" not in img_cols:
        conn.execute("ALTER TABLE item_images ADD COLUMN filename TEXT DEFAULT ''")
    if "created_at" not in img_cols:
        conn.execute("ALTER TABLE item_images ADD COLUMN created_at TEXT DEFAULT ''")

    # Copy legacy photo column values into filename if present
    img_cols = _table_cols(conn, "item_images")
    for legacy_col in ("image_filename", "photo_filename", "photo_path", "image_path"):
        if legacy_col in img_cols:
            conn.execute(
                f"""UPDATE item_images
                    SET filename = COALESCE({legacy_col}, '')
                    WHERE (filename IS NULL OR filename = '')
                      AND {legacy_col} IS NOT NULL AND {legacy_col} != ''"""
            )

    # Backfill shop_id on older item_images rows from items table
    if _table_exists(conn, "items"):
        conn.execute("""
            UPDATE item_images
            SET shop_id = (SELECT items.shop_id FROM items WHERE items.id = item_images.item_id)
            WHERE (shop_id IS NULL OR shop_id = 0)
              AND EXISTS (SELECT 1 FROM items WHERE items.id = item_images.item_id)
        """)

    # If an older item_images table has extra NOT NULL columns with no default
    # (for example legacy `image_filename TEXT NOT NULL`), rebuild cleanly preserving rows
    img_cols = _table_cols(conn, "item_images")
    allowed_cols = {"id", "item_id", "shop_id", "filename", "created_at"}
    has_blocking_legacy = any(
        name not in allowed_cols and info[3] == 1 and info[4] is None
        for name, info in img_cols.items()
    )
    if has_blocking_legacy:
        conn.commit()
        conn.execute("DROP TABLE IF EXISTS item_images_new")
        conn.execute("""
            CREATE TABLE item_images_new (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                item_id INTEGER NOT NULL,
                shop_id INTEGER NOT NULL DEFAULT 0,
                filename TEXT DEFAULT '',
                created_at TEXT DEFAULT '',
                FOREIGN KEY (item_id) REFERENCES items (id) ON DELETE CASCADE,
                FOREIGN KEY (shop_id) REFERENCES shops (id) ON DELETE CASCADE
            )
        """)
        if "id" in img_cols:
            conn.execute("""
                INSERT INTO item_images_new (id, item_id, shop_id, filename, created_at)
                SELECT id, item_id, COALESCE(shop_id, 0), COALESCE(filename, ''), COALESCE(created_at, '')
                FROM item_images
            """)
        else:
            conn.execute("""
                INSERT INTO item_images_new (item_id, shop_id, filename, created_at)
                SELECT item_id, COALESCE(shop_id, 0), COALESCE(filename, ''), COALESCE(created_at, '')
                FROM item_images
            """)
        conn.execute("DROP TABLE item_images")
        conn.execute("ALTER TABLE item_images_new RENAME TO item_images")

    conn.execute("CREATE INDEX IF NOT EXISTS idx_item_images_shop ON item_images (shop_id)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_item_images_item ON item_images (item_id)")

    # 4. Safe upgrades on item_reviews table (if present)
    if _table_exists(conn, "item_reviews"):
        rev_cols = _table_cols(conn, "item_reviews")
        if "shop_id" not in rev_cols:
            conn.execute("ALTER TABLE item_reviews ADD COLUMN shop_id INTEGER NOT NULL DEFAULT 0")
        if "created_at" not in rev_cols:
            conn.execute("ALTER TABLE item_reviews ADD COLUMN created_at TEXT DEFAULT ''")
        if "item_id" in rev_cols and _table_exists(conn, "items"):
            conn.execute("""
                UPDATE item_reviews
                SET shop_id = (SELECT items.shop_id FROM items WHERE items.id = item_reviews.item_id)
                WHERE (shop_id IS NULL OR shop_id = 0)
                  AND EXISTS (SELECT 1 FROM items WHERE items.id = item_reviews.item_id)
            """)

    conn.commit()


register_schema_init(_ensure_owner_schema)


# ---------- Translations (EN default, HI, PA) ----------

register_translations({
    "en": {
        "nav_dashboard": "My Dashboard",
        "nav_logout": "Logout",
        "nav_login": "Owner Login",
        "nav_register": "Add Your Shop",
        "title_login": "Owner Login",
        "login_heading": "Shop Owner Login",
        "login_subtitle": "Enter your Shop Login ID and password to manage your store.",
        "username_label": "Login ID (Username)",
        "username_placeholder": "e.g., demo_shop",
        "password_label": "Password",
        "password_placeholder": "Enter password",
        "btn_login": "Login",
        "demo_hint": "Demo account",
        "new_shop_prompt": "New shop?",
        "register_here": "Create New Account",
        "title_register": "Register Shop",
        "register_heading": "Register New Shop",
        "register_subtitle": "Create your shop ID and password to upload clothes and generate your QR code.",
        "shop_name_label": "Shop Name *",
        "shop_name_placeholder": "e.g., Delhi Garments",
        "owner_name_label": "Owner Name *",
        "owner_name_placeholder": "Your full name",
        "city_area_label": "City / Market Area",
        "city_area_placeholder": "e.g., Main Bazar",
        "phone_input_label": "Mobile Number",
        "phone_placeholder": "e.g., 9876543210",
        "reg_username_label": "Login ID (no spaces) *",
        "reg_username_placeholder": "e.g., delhi_garments",
        "reg_password_label": "Password *",
        "reg_password_placeholder": "At least 4 characters",
        "map_linked_note": "Map location linked automatically.",
        "btn_create_account": "Create Shop Account",
        "already_have_account": "Already registered?",
        "login_here": "Login here",
        "title_dashboard": "Shop Dashboard",
        "title_edit_item": "Edit Article",
        "btn_customer_view": "Customer View",
        "btn_owner_offers": "Offers",
        "btn_my_qr": "My Shop QR",
        "share_link_label": "Your direct store link:",
        "stat_total": "Total Articles",
        "stat_available": "In Stock",
        "stat_out": "Out of Stock",
        "stat_photos": "Photos Used",
        "own_cap_label": "Capacity:",
        "own_bulk_heading": "Bulk Upload (1,000+ Photos Supported)",
        "own_bulk_sub": "Select 20, 100, 500, or 1,000 clothing photos at once. Photos are auto-compressed on your device and uploaded smoothly one by one.",
        "own_bulk_files": "Select Multiple Photos *",
        "own_bulk_cat": "Default Category",
        "own_bulk_price": "Default Price (₹)",
        "own_bulk_mrp": "Default MRP (₹, optional)",
        "own_bulk_size": "Default Size",
        "own_bulk_color": "Default Color",
        "own_bulk_qty": "Default Qty",
        "own_mark_new": "New Update",
        "own_mark_trending": "Trending",
        "own_bulk_start": "Start Bulk Upload",
        "own_bulk_stop": "Stop",
        "own_bulk_note": "Item names auto-fill from filenames (editable anytime).",
        "add_item_heading": "Add Single Article (Multi-Photo)",
        "item_name_label": "Article Name *",
        "item_name_placeholder": "e.g., Black Polo T-Shirt",
        "size_placeholder": "M, L, XL",
        "color_placeholder": "Black",
        "price_label": "Selling Price (₹) *",
        "price_placeholder": "599",
        "own_mrp_label": "MRP (₹, optional)",
        "own_mrp_ph": "999",
        "qty_label": "Stock Qty *",
        "own_desc_label": "Description (optional)",
        "own_desc_ph": "Fabric, fit, wash care...",
        "photo_label": "Photos (1 or more)",
        "btn_add_stock": "Add Article",
        "my_stock_heading": "My Shop Articles",
        "own_filter_all": "All",
        "own_filter_in": "In Stock",
        "own_filter_out": "Out of Stock",
        "own_filter_trending": "Trending",
        "own_filter_new": "New Updates",
        "own_search_ph": "Search name, color, size...",
        "own_btn_filter": "Filter",
        "own_btn_reset": "Reset",
        "btn_save": "Save",
        "btn_edit": "Edit",
        "btn_view": "View",
        "btn_delete": "Delete",
        "btn_out": "Out",
        "btn_in": "In",
        "own_prev": "Prev",
        "own_next": "Next",
        "own_page_info": "Page {page} / {pages} ({total} articles)",
        "confirm_delete": "Delete this article and its photos?",
        "empty_inventory": "No articles found. Upload photos above to build your catalog.",
        "own_edit_heading": "Edit Article & Photo Gallery",
        "own_back_dash": "Back to Dashboard",
        "own_save_changes": "Save Changes",
        "own_replace_cover": "Replace Main Photo (optional)",
        "own_gallery_heading": "Extra Photos Gallery",
        "own_add_more_photos": "Add More Photos",
        "own_upload_photos_btn": "Upload Photos",
        "own_cover_badge": "Main",
        "own_confirm_del_photo": "Delete this photo?",
        "own_no_extra_photos": "No extra photos yet.",
        "flash_login_required": "Please log in to your shop first.",
        "flash_reg_invalid": "Fill all required fields (password min 4 chars).",
        "flash_reg_success": "Shop account created!",
        "flash_username_taken": "Login ID already taken.",
        "flash_welcome": "Welcome to {shop_name}!",
        "flash_login_failed": "Invalid Login ID or password.",
        "flash_logged_out": "Logged out.",
        "flash_invalid_numbers": "Enter valid non-negative numbers.",
        "flash_name_required": "Article name is required.",
        "flash_invalid_photo": "Use PNG, JPG, JPEG, or WEBP only.",
        "flash_item_added": "Article added to your shop!",
        "flash_item_updated": "Article updated!",
        "flash_item_not_found": "Article not found.",
        "flash_status_updated": "Status updated.",
        "flash_item_deleted": "Article deleted.",
        "flash_item_limit": "Shop article limit ({max_items}) reached.",
        "flash_photo_limit": "Shop photo limit ({max_photos}) reached.",
        "flash_photos_added": "Added {count} extra photo(s).",
        "flash_photo_deleted": "Photo removed.",
    },
    "hi": {
        "nav_dashboard": "मेरा डैशबोर्ड",
        "nav_logout": "लॉगआउट",
        "nav_login": "दुकानदार लॉगिन",
        "nav_register": "नई दुकान जोड़ें",
        "title_login": "दुकानदार लॉगिन",
        "login_heading": "दुकानदार लॉगिन",
        "login_subtitle": "अपनी दुकान मैनेज करने के लिए ID और पासवर्ड डालें।",
        "username_label": "लॉगिन ID",
        "username_placeholder": "demo_shop",
        "password_label": "पासवर्ड",
        "password_placeholder": "पासवर्ड डालें",
        "btn_login": "लॉगिन करें",
        "demo_hint": "डेमो अकाउंट",
        "new_shop_prompt": "नई दुकान है?",
        "register_here": "नया अकाउंट बनाएं",
        "title_register": "नई दुकान रजिस्टर",
        "register_heading": "नई दुकान रजिस्टर करें",
        "register_subtitle": "कपड़े डालने और QR बनाने के लिए नई ID व पासवर्ड बनाएं।",
        "shop_name_label": "दुकान का नाम *",
        "shop_name_placeholder": "Delhi Garments",
        "owner_name_label": "मालिक का नाम *",
        "owner_name_placeholder": "पूरा नाम",
        "city_area_label": "शहर / मार्केट",
        "city_area_placeholder": "Main Bazar",
        "phone_input_label": "मोबाइल नंबर",
        "phone_placeholder": "9876543210",
        "reg_username_label": "लॉगिन ID *",
        "reg_username_placeholder": "delhi_garments",
        "reg_password_label": "पासवर्ड *",
        "reg_password_placeholder": "कम से कम 4 अक्षर",
        "map_linked_note": "मैप लोकेशन जुड़ गई है।",
        "btn_create_account": "दुकान अकाउंट बनाएं",
        "already_have_account": "पहले से अकाउंट है?",
        "login_here": "लॉगिन करें",
        "title_dashboard": "शॉप डैशबोर्ड",
        "title_edit_item": "आर्टिकल एडिट",
        "btn_customer_view": "कस्टमर व्यू",
        "btn_owner_offers": "ऑफर",
        "btn_my_qr": "मेरा शॉप QR",
        "share_link_label": "आपकी दुकान का लिंक:",
        "stat_total": "कुल आर्टिकल",
        "stat_available": "उपलब्ध",
        "stat_out": "खत्म",
        "stat_photos": "कुल फ़ोटो",
        "own_cap_label": "क्षमता:",
        "own_bulk_heading": "बल्क अपलोड (1,000+ फ़ोटो सपोर्ट)",
        "own_bulk_sub": "एक साथ 20, 100, 500 या 1,000 फ़ोटो चुनें। ब्राउज़र खुद कंप्रेस करके तेज़ी से अपलोड कर देगा।",
        "own_bulk_files": "कई फ़ोटो चुनें *",
        "own_bulk_cat": "कैटेगरी",
        "own_bulk_price": "कीमत (₹)",
        "own_bulk_mrp": "MRP (₹)",
        "own_bulk_size": "साइज़",
        "own_bulk_color": "रंग",
        "own_bulk_qty": "पीस",
        "own_mark_new": "New Update",
        "own_mark_trending": "Trending",
        "own_bulk_start": "बल्क अपलोड शुरू करें",
        "own_bulk_stop": "रोकें",
        "own_bulk_note": "नाम फ़ाइल से अपने-आप आएगा (बाद में बदल सकते हैं)।",
        "add_item_heading": "एक नया आर्टिकल जोड़ें",
        "item_name_label": "आर्टिकल का नाम *",
        "item_name_placeholder": "Black Polo T-Shirt",
        "size_placeholder": "M, L, XL",
        "color_placeholder": "Black",
        "price_label": "कीमत (₹) *",
        "price_placeholder": "599",
        "own_mrp_label": "MRP (₹)",
        "own_mrp_ph": "999",
        "qty_label": "संख्या *",
        "own_desc_label": "विवरण",
        "own_desc_ph": "कपड़ा, फिटिंग...",
        "photo_label": "फ़ोटो (1 या ज़्यादा)",
        "btn_add_stock": "जोड़ें",
        "my_stock_heading": "मेरी दुकान के आर्टिकल्स",
        "own_filter_all": "सभी",
        "own_filter_in": "उपलब्ध",
        "own_filter_out": "खत्म",
        "own_filter_trending": "Trending",
        "own_filter_new": "New",
        "own_search_ph": "नाम, रंग, साइज़ खोजें...",
        "own_btn_filter": "फ़िल्टर",
        "own_btn_reset": "रीसेट",
        "btn_save": "सेव",
        "btn_edit": "एडिट",
        "btn_view": "देखें",
        "btn_delete": "डिलीट",
        "btn_out": "Out",
        "btn_in": "In",
        "own_prev": "पिछला",
        "own_next": "अगला",
        "own_page_info": "पेज {page} / {pages} ({total} आर्टिकल)",
        "confirm_delete": "यह आर्टिकल और फ़ोटो डिलीट करें?",
        "empty_inventory": "अभी कोई आर्टिकल नहीं है। ऊपर से अपलोड करें।",
        "own_edit_heading": "आर्टिकल व गैलरी एडिट करें",
        "own_back_dash": "डैशबोर्ड पर वापस",
        "own_save_changes": "बदलाव सेव करें",
        "own_replace_cover": "मेन फ़ोटो बदलें",
        "own_gallery_heading": "फ़ोटो गैलरी",
        "own_add_more_photos": "और फ़ोटो जोड़ें",
        "own_upload_photos_btn": "अपलोड करें",
        "own_cover_badge": "मेन",
        "own_confirm_del_photo": "यह फ़ोटो हटाएं?",
        "own_no_extra_photos": "कोई एक्स्ट्रा फ़ोटो नहीं।",
        "flash_login_required": "कृपया पहले लॉगिन करें।",
        "flash_reg_invalid": "सभी ज़रूरी फ़ील्ड सही भरें।",
        "flash_reg_success": "दुकान रजिस्टर हो गई!",
        "flash_username_taken": "यह ID पहले से ली गई है।",
        "flash_welcome": "{shop_name} में स्वागत है!",
        "flash_login_failed": "ID या पासवर्ड गलत है।",
        "flash_logged_out": "लॉगआउट हो गए।",
        "flash_invalid_numbers": "सही नंबर डालें।",
        "flash_name_required": "नाम ज़रूरी है।",
        "flash_invalid_photo": "सिर्फ़ PNG, JPG, JPEG, WEBP अपलोड करें।",
        "flash_item_added": "आर्टिकल जुड़ गया!",
        "flash_item_updated": "आर्टिकल अपडेट हो गया!",
        "flash_item_not_found": "आर्टिकल नहीं मिला।",
        "flash_status_updated": "स्टेटस अपडेट हो गया।",
        "flash_item_deleted": "आर्टिकल डिलीट हो गया।",
        "flash_item_limit": "सीमा ({max_items}) पूरी हो गई।",
        "flash_photo_limit": "फ़ोटो सीमा ({max_photos}) पूरी हो गई।",
        "flash_photos_added": "{count} फ़ोटो जुड़ गईं।",
        "flash_photo_deleted": "फ़ोटो हट गई।",
    },
    "pa": {
        "nav_dashboard": "ਮੇਰਾ ਡੈਸ਼ਬੋਰਡ",
        "nav_logout": "ਲਾਗਆਊਟ",
        "nav_login": "ਦੁਕਾਨਦਾਰ ਲਾਗਇਨ",
        "nav_register": "ਨਵੀਂ ਦੁਕਾਨ ਜੋੜੋ",
        "title_login": "ਦੁਕਾਨਦਾਰ ਲਾਗਇਨ",
        "login_heading": "ਦੁਕਾਨਦਾਰ ਲਾਗਇਨ",
        "login_subtitle": "ਆਪਣੀ ਦੁਕਾਨ ਸੰਭਾਲਣ ਲਈ ID ਅਤੇ ਪਾਸਵਰਡ ਪਾਓ।",
        "username_label": "ਲਾਗਇਨ ID",
        "username_placeholder": "demo_shop",
        "password_label": "ਪਾਸਵਰਡ",
        "password_placeholder": "ਪਾਸਵਰਡ ਪਾਓ",
        "btn_login": "ਲਾਗਇਨ ਕਰੋ",
        "demo_hint": "ਡੈਮੋ ਅਕਾਊਂਟ",
        "new_shop_prompt": "ਨਵੀਂ ਦੁਕਾਨ ਹੈ?",
        "register_here": "ਨਵਾਂ ਅਕਾਊਂਟ ਬਣਾਓ",
        "title_register": "ਨਵੀਂ ਦੁਕਾਨ ਰਜਿਸਟਰ",
        "register_heading": "ਨਵੀਂ ਦੁਕਾਨ ਰਜਿਸਟਰ ਕਰੋ",
        "register_subtitle": "ਕੱਪੜੇ ਪਾਉਣ ਤੇ QR ਬਣਾਉਣ ਲਈ ID ਤੇ ਪਾਸਵਰਡ ਬਣਾਓ।",
        "shop_name_label": "ਦੁਕਾਨ ਦਾ ਨਾਮ *",
        "shop_name_placeholder": "Delhi Garments",
        "owner_name_label": "ਮਾਲਕ ਦਾ ਨਾਮ *",
        "owner_name_placeholder": "ਪੂਰਾ ਨਾਮ",
        "city_area_label": "ਸ਼ਹਿਰ / ਮਾਰਕੀਟ",
        "city_area_placeholder": "Main Bazar",
        "phone_input_label": "ਮੋਬਾਈਲ ਨੰਬਰ",
        "phone_placeholder": "9876543210",
        "reg_username_label": "ਲਾਗਇਨ ID *",
        "reg_username_placeholder": "delhi_garments",
        "reg_password_label": "ਪਾਸਵਰਡ *",
        "reg_password_placeholder": "ਘੱਟੋ-ਘੱਟ 4 ਅੱਖਰ",
        "map_linked_note": "ਮੈਪ ਲੋਕੇਸ਼ਨ ਜੁੜ ਗਈ।",
        "btn_create_account": "ਦੁਕਾਨ ਅਕਾਊਂਟ ਬਣਾਓ",
        "already_have_account": "ਪਹਿਲਾਂ ਹੀ ਅਕਾਊਂਟ ਹੈ?",
        "login_here": "ਲਾਗਇਨ ਕਰੋ",
        "title_dashboard": "ਸ਼ਾਪ ਡੈਸ਼ਬੋਰਡ",
        "title_edit_item": "ਆਰਟੀਕਲ ਐਡਿਟ",
        "btn_customer_view": "ਗਾਹਕ ਵਿਊ",
        "btn_owner_offers": "ਆਫ਼ਰ",
        "btn_my_qr": "ਮੇਰਾ ਸ਼ਾਪ QR",
        "share_link_label": "ਤੁਹਾਡੀ ਦੁਕਾਨ ਦਾ ਲਿੰਕ:",
        "stat_total": "ਕੁੱਲ ਆਰਟੀਕਲ",
        "stat_available": "ਉਪਲਬਧ",
        "stat_out": "ਖ਼ਤਮ",
        "stat_photos": "ਕੁੱਲ ਫੋਟੋਆਂ",
        "own_cap_label": "ਸਮਰੱਥਾ:",
        "own_bulk_heading": "ਬਲਕ ਅਪਲੋਡ (1,000+ ਫੋਟੋਆਂ)",
        "own_bulk_sub": "ਇੱਕੋ ਵਾਰ 20, 100, 500 ਜਾਂ 1,000 ਫੋਟੋਆਂ ਚੁਣੋ।",
        "own_bulk_files": "ਕਈ ਫੋਟੋਆਂ ਚੁਣੋ *",
        "own_bulk_cat": "ਸ਼੍ਰੇਣੀ",
        "own_bulk_price": "ਕੀਮਤ (₹)",
        "own_bulk_mrp": "MRP (₹)",
        "own_bulk_size": "ਸਾਈਜ਼",
        "own_bulk_color": "ਰੰਗ",
        "own_bulk_qty": "ਪੀਸ",
        "own_mark_new": "New Update",
        "own_mark_trending": "Trending",
        "own_bulk_start": "ਅਪਲੋਡ ਸ਼ੁਰੂ ਕਰੋ",
        "own_bulk_stop": "ਰੋਕੋ",
        "own_bulk_note": "ਨਾਮ ਫ਼ਾਈਲ ਤੋਂ ਆਵੇਗਾ।",
        "add_item_heading": "ਇੱਕ ਨਵਾਂ ਆਰਟੀਕਲ ਜੋੜੋ",
        "item_name_label": "ਆਰਟੀਕਲ ਨਾਮ *",
        "item_name_placeholder": "Black Polo T-Shirt",
        "size_placeholder": "M, L, XL",
        "color_placeholder": "Black",
        "price_label": "ਕੀਮਤ (₹) *",
        "price_placeholder": "599",
        "own_mrp_label": "MRP (₹)",
        "own_mrp_ph": "999",
        "qty_label": "ਗਿਣਤੀ *",
        "own_desc_label": "ਵੇਰਵਾ",
        "own_desc_ph": "ਕੱਪੜਾ, ਫਿਟਿੰਗ...",
        "photo_label": "ਫੋਟੋਆਂ",
        "btn_add_stock": "ਜੋੜੋ",
        "my_stock_heading": "ਮੇਰੀ ਦੁਕਾਨ ਦੇ ਆਰਟੀਕਲ",
        "own_filter_all": "ਸਾਰੇ",
        "own_filter_in": "ਉਪਲਬਧ",
        "own_filter_out": "ਖ਼ਤਮ",
        "own_filter_trending": "Trending",
        "own_filter_new": "New",
        "own_search_ph": "ਨਾਮ, ਰੰਗ, ਸਾਈਜ਼ ਖੋਜੋ...",
        "own_btn_filter": "ਫ਼ਿਲਟਰ",
        "own_btn_reset": "ਰੀਸੈੱਟ",
        "btn_save": "ਸੇਵ",
        "btn_edit": "ਐਡਿਟ",
        "btn_view": "ਦੇਖੋ",
        "btn_delete": "ਮਿਟਾਓ",
        "btn_out": "Out",
        "btn_in": "In",
        "own_prev": "ਪਿਛਲਾ",
        "own_next": "ਅਗਲਾ",
        "own_page_info": "ਪੰਨਾ {page} / {pages} ({total})",
        "confirm_delete": "ਇਹ ਆਰਟੀਕਲ ਮਿਟਾਉਣਾ ਹੈ?",
        "empty_inventory": "ਹਾਲੇ ਕੋਈ ਆਰਟੀਕਲ ਨਹੀਂ।",
        "own_edit_heading": "ਆਰਟੀਕਲ ਤੇ ਗੈਲਰੀ ਐਡਿਟ ਕਰੋ",
        "own_back_dash": "ਡੈਸ਼ਬੋਰਡ 'ਤੇ ਵਾਪਸ",
        "own_save_changes": "ਬਦਲਾਅ ਸੇਵ ਕਰੋ",
        "own_replace_cover": "ਮੁੱਖ ਫੋਟੋ ਬਦਲੋ",
        "own_gallery_heading": "ਫੋਟੋ ਗੈਲਰੀ",
        "own_add_more_photos": "ਹੋਰ ਫੋਟੋਆਂ ਜੋੜੋ",
        "own_upload_photos_btn": "ਅਪਲੋਡ ਕਰੋ",
        "own_cover_badge": "ਮੁੱਖ",
        "own_confirm_del_photo": "ਇਹ ਫੋਟੋ ਹਟਾਉਣੀ ਹੈ?",
        "own_no_extra_photos": "ਕੋਈ ਵਾਧੂ ਫੋਟੋ ਨਹੀਂ।",
        "flash_login_required": "ਪਹਿਲਾਂ ਲਾਗਇਨ ਕਰੋ।",
        "flash_reg_invalid": "ਸਾਰੀ ਜਾਣਕਾਰੀ ਭਰੋ।",
        "flash_reg_success": "ਦੁਕਾਨ ਰਜਿਸਟਰ ਹੋ ਗਈ!",
        "flash_username_taken": "ਇਹ ID ਪਹਿਲਾਂ ਵਰਤੀ ਜਾ ਚੁੱਕੀ ਹੈ।",
        "flash_welcome": "{shop_name} ਵਿੱਚ ਸੁਆਗਤ ਹੈ!",
        "flash_login_failed": "ID ਜਾਂ ਪਾਸਵਰਡ ਗਲਤ ਹੈ।",
        "flash_logged_out": "ਲਾਗਆਊਟ ਹੋ ਗਏ।",
        "flash_invalid_numbers": "ਸਹੀ ਨੰਬਰ ਪਾਓ।",
        "flash_name_required": "ਨਾਮ ਜ਼ਰੂਰੀ ਹੈ।",
        "flash_invalid_photo": "ਸਿਰਫ਼ PNG, JPG, JPEG, WEBP ਵਰਤੋ।",
        "flash_item_added": "ਆਰਟੀਕਲ ਜੁੜ ਗਿਆ!",
        "flash_item_updated": "ਆਰਟੀਕਲ ਅੱਪਡੇਟ ਹੋ ਗਿਆ!",
        "flash_item_not_found": "ਆਰਟੀਕਲ ਨਹੀਂ ਮਿਲਿਆ।",
        "flash_status_updated": "ਸਟੇਟਸ ਅੱਪਡੇਟ ਹੋ ਗਿਆ।",
        "flash_item_deleted": "ਆਰਟੀਕਲ ਮਿਟਾ ਦਿੱਤਾ ਗਿਆ।",
        "flash_item_limit": "ਸੀਮਾ ({max_items}) ਪੂਰੀ ਹੋ ਗਈ।",
        "flash_photo_limit": "ਫੋਟੋ ਸੀਮਾ ({max_photos}) ਪੂਰੀ ਹੋ ਗਈ।",
        "flash_photos_added": "{count} ਫੋਟੋਆਂ ਜੁੜੀਆਂ।",
        "flash_photo_deleted": "ਫੋਟੋ ਹਟਾਈ ਗਈ।",
    },
})

register_nav_item("nav_dashboard", "owner.dashboard", role="owner", order=80)
register_nav_item("nav_logout", "owner.logout", role="owner", order=90)
register_nav_item("nav_login", "owner.login", role="guest", order=80)
register_nav_item("nav_register", "owner.register", role="guest", order=90)


# ---------- Helper Utilities ----------

def _allowed_file(filename):
    return "." in filename and filename.rsplit(".", 1)[1].lower() in config.ALLOWED_EXTENSIONS


def _safe_float(val):
    try:
        v = float(val) if val not in (None, "") else None
        return v if (v is None or math.isfinite(v)) else None
    except (TypeError, ValueError):
        return None


def _parse_optional_mrp(raw_val):
    text = (raw_val or "").strip().replace(",", "")
    if not text:
        return None, True
    val = _safe_float(text)
    if val is None or val < 0:
        return None, False
    return round(val, 2), True


def _clean_title(filename):
    base = os.path.splitext(os.path.basename(filename or "Article"))[0]
    cleaned = re.sub(r"[_\-\.]+", " ", base)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return (cleaned or "Clothing Article")[:80].title()


def _save_photo(fs):
    if not fs or not fs.filename:
        return "", True
    if not _allowed_file(fs.filename):
        return "", False
    ext = fs.filename.rsplit(".", 1)[1].lower()
    fname = f"{uuid.uuid4().hex}.{ext}"
    os.makedirs(config.UPLOAD_FOLDER, exist_ok=True)
    fs.save(os.path.join(config.UPLOAD_FOLDER, fname))
    return fname, True


def _remove_photo(filename):
    if not filename:
        return
    path = os.path.join(config.UPLOAD_FOLDER, os.path.basename(filename))
    try:
        if os.path.exists(path):
            os.remove(path)
    except OSError:
        pass


def _shop_usage(db, shop_id):
    def _count(conn):
        total_items = conn.execute("SELECT COUNT(*) FROM items WHERE shop_id = ?", (shop_id,)).fetchone()[0]
        covers = conn.execute(
            "SELECT COUNT(*) FROM items WHERE shop_id = ? AND image_filename IS NOT NULL AND image_filename != ''",
            (shop_id,),
        ).fetchone()[0]
        extras = conn.execute("SELECT COUNT(*) FROM item_images WHERE shop_id = ?", (shop_id,)).fetchone()[0]
        return total_items, (covers + extras)

    try:
        return _count(db)
    except sqlite3.OperationalError:
        _ensure_owner_schema(db)
        return _count(db)


def _safe_dash_next(raw_next):
    text = (raw_next or "").strip()
    if text.startswith("/dashboard") or text.startswith("/edit_item/"):
        return text
    return url_for("owner.dashboard")


def login_required(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        if "shop_id" not in session:
            flash(tr("flash_login_required"), "warning")
            return redirect(url_for("owner.login"))
        return f(*args, **kwargs)
    return wrapper


# ---------- HTML Templates ----------

LOGIN_HTML = """
<div class="card" style="max-width:440px; margin:20px auto;">
  <h2 style="margin-bottom:6px;">{{ t['login_heading'] }}</h2>
  <p class="muted" style="margin-bottom:14px;">{{ t['login_subtitle'] }}</p>
  <form method="post">
    <div style="margin-bottom:12px;">
      <label>{{ t['username_label'] }}</label>
      <input type="text" name="username" required placeholder="{{ t['username_placeholder'] }}">
    </div>
    <div style="margin-bottom:14px;">
      <label>{{ t['password_label'] }}</label>
      <input type="password" name="password" required placeholder="{{ t['password_placeholder'] }}">
    </div>
    <button type="submit" class="btn btn-primary" style="width:100%;">{{ t['btn_login'] }}</button>
  </form>
  <p class="muted" style="margin-top:14px;">{{ t['demo_hint'] }}: ID <strong>demo_shop</strong> | {{ t['password_label'] }} <strong>1234</strong></p>
  <p class="muted" style="margin-top:6px;">{{ t['new_shop_prompt'] }} <a href="{{ url_for('owner.register') }}">{{ t['register_here'] }}</a></p>
</div>
"""

REGISTER_HTML = """
<div class="card" style="max-width:520px; margin:20px auto;">
  <h2 style="margin-bottom:6px;">{{ t['register_heading'] }}</h2>
  <p class="muted" style="margin-bottom:14px;">{{ t['register_subtitle'] }}</p>
  {% if prefill['lat'] and prefill['lng'] %}
    <div class="flash success" style="font-size:0.86rem;">📍 {{ t['map_linked_note'] }}</div>
  {% endif %}
  <form method="post">
    <input type="hidden" name="latitude" value="{{ prefill['lat'] }}">
    <input type="hidden" name="longitude" value="{{ prefill['lng'] }}">
    <input type="hidden" name="place_id" value="{{ prefill['place_id'] }}">
    <input type="hidden" name="address" value="{{ prefill['address'] }}">
    <input type="hidden" name="map_source" value="{{ prefill['map_source'] }}">
    <div class="form-grid">
      <div><label>{{ t['shop_name_label'] }}</label><input type="text" name="shop_name" required value="{{ prefill['shop_name'] }}" placeholder="{{ t['shop_name_placeholder'] }}"></div>
      <div><label>{{ t['owner_name_label'] }}</label><input type="text" name="owner_name" required placeholder="{{ t['owner_name_placeholder'] }}"></div>
      <div><label>{{ t['city_area_label'] }}</label><input type="text" name="city_area" value="{{ prefill['city_area'] }}" placeholder="{{ t['city_area_placeholder'] }}"></div>
      <div><label>{{ t['phone_input_label'] }}</label><input type="text" name="phone" value="{{ prefill['phone'] }}" placeholder="{{ t['phone_placeholder'] }}"></div>
      <div><label>{{ t['reg_username_label'] }}</label><input type="text" name="username" required placeholder="{{ t['reg_username_placeholder'] }}"></div>
      <div><label>{{ t['reg_password_label'] }}</label><input type="password" name="password" required minlength="4" placeholder="{{ t['reg_password_placeholder'] }}"></div>
    </div>
    <button type="submit" class="btn btn-primary" style="width:100%;">{{ t['btn_create_account'] }}</button>
  </form>
  <p class="muted" style="margin-top:12px;">{{ t['already_have_account'] }} <a href="{{ url_for('owner.login') }}">{{ t['login_here'] }}</a></p>
</div>
"""

DASHBOARD_HTML = """
<style>
  .dash-stats { display:grid; grid-template-columns:repeat(4,1fr); gap:8px; margin-bottom:14px; }
  @media (max-width:560px){ .dash-stats{ grid-template-columns:repeat(2,1fr); } }
  .cap-bar { width:100%; height:8px; background:#e5e7eb; border-radius:999px; overflow:hidden; margin-top:6px; }
  .cap-fill { height:100%; background:linear-gradient(90deg,#16a34a,#2563eb); transition:width .25s; }
  .bulk-card { border:2px dashed #2563eb; background:#f8fbff; }
  .bulk-prog { margin-top:10px; display:none; }
  .bulk-track { width:100%; height:11px; background:#dbeafe; border-radius:999px; overflow:hidden; margin:6px 0; }
  .bulk-fill { height:100%; width:0%; background:#2563eb; transition:width .2s; }
  .chk-row { display:flex; gap:14px; flex-wrap:wrap; margin-bottom:10px; }
  .chk-inline { display:inline-flex; align-items:center; gap:5px; margin:0; cursor:pointer; font-size:0.86rem; font-weight:600; }
  .chk-inline input { width:auto; }
  .own-grid { display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:8px; }
  @media (min-width:680px){ .own-grid{ grid-template-columns:repeat(3,minmax(0,1fr)); gap:10px; } }
  @media (min-width:1020px){ .own-grid{ grid-template-columns:repeat(4,minmax(0,1fr)); gap:12px; } }
  .own-card { background:#fff; border:1px solid #e5e7eb; border-radius:10px; overflow:hidden; display:flex; flex-direction:column; }
  .own-img-wrap { position:relative; width:100%; height:118px; background:#f1f5f9; }
  .own-img-wrap img { width:100%; height:100%; object-fit:cover; display:block; }
  .own-img-ph { width:100%; height:100%; display:flex; align-items:center; justify-content:center; font-size:2rem; background:#e0e7ff; }
  .own-pill-tl { position:absolute; top:5px; left:5px; display:flex; gap:3px; flex-wrap:wrap; }
  .own-pill-br { position:absolute; bottom:4px; right:4px; background:rgba(17,24,39,.74); color:#fff; font-size:0.65rem; padding:1px 5px; border-radius:5px; }
  .mini-b { font-size:0.62rem; font-weight:800; padding:2px 5px; border-radius:4px; color:#fff; }
  .b-hot { background:#ea580c; } .b-new { background:#2563eb; } .b-out { background:#dc2626; }
  .own-body { padding:6px 7px; display:flex; flex-direction:column; gap:4px; flex:1; }
  .own-name { font-size:0.78rem; font-weight:700; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
  .own-meta { font-size:0.68rem; color:#6b7280; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
  .own-mini-form { display:flex; gap:3px; align-items:center; }
  .own-mini-form input { padding:3px 4px; font-size:0.72rem; border-radius:5px; min-width:0; }
  .own-mini-form button, .own-acts .btn-xs { padding:3px 6px; font-size:0.68rem; border-radius:5px; border:none; cursor:pointer; font-weight:700; text-decoration:none; display:inline-block; }
  .own-acts { display:flex; gap:3px; flex-wrap:wrap; margin-top:auto; }
  .pager { display:flex; justify-content:center; align-items:center; gap:8px; margin-top:14px; flex-wrap:wrap; }
</style>

<div class="card">
  <div style="display:flex; justify-content:space-between; align-items:flex-start; flex-wrap:wrap; gap:10px;">
    <div>
      <h2>🏪 {{ shop['shop_name'] }}</h2>
      <div class="meta">{{ t['owner_label'] }}: {{ shop['owner_name'] }} | ID: <strong>{{ shop['username'] }}</strong>{% if shop['city_area'] %} | 📍 {{ shop['city_area'] }}{% endif %}</div>
    </div>
    <div style="display:flex; gap:6px; flex-wrap:wrap;">
      {% if qr_enabled %}<a href="{{ my_qr_url }}" class="btn btn-success btn-sm">📱 {{ t['btn_my_qr'] }}</a>
  <a href="/qr/print-labels" class="btn btn-primary">🖨 Print QR Labels</a>
  <a href="/qr/scan" class="btn btn-primary" style="background:#0284c7;">📷 Scan &amp; Sell</a>{% endif %}
      {% if offers_enabled %}<a href="/offers/my" class="btn btn-primary btn-sm">🏷️ {{ t['btn_owner_offers'] }}</a>{% endif %}
      <a href="/shop/{{ shop['id'] }}" class="btn btn-secondary btn-sm">🛍️ {{ t['btn_customer_view'] }}</a>
    </div>
  </div>
  <div style="margin-top:10px; font-size:0.84rem; background:#f3f4f6; padding:7px 10px; border-radius:8px; word-break:break-all;">
    {{ t['share_link_label'] }} <strong>{{ share_url }}</strong>
  </div>
  <div class="meta" style="margin-top:8px;">
    {{ t['own_cap_label'] }} <strong id="capItemsText">{{ total_count }}</strong> / {{ max_items }} items &bull;
    <strong id="capPhotosText">{{ total_photos }}</strong> / {{ max_photos }} photos
  </div>
  <div class="cap-bar"><div class="cap-fill" id="capBarFill" style="width:{{ photo_pct }}%;"></div></div>
</div>

<div class="dash-stats">
  <div class="stat-box"><div class="stat-num" id="statTotalItems">{{ total_count }}</div><div class="meta">{{ t['stat_total'] }}</div></div>
  <div class="stat-box"><div class="stat-num" style="color:#16a34a;">{{ available_count }}</div><div class="meta">{{ t['stat_available'] }}</div></div>
  <div class="stat-box"><div class="stat-num" style="color:#dc2626;">{{ out_count }}</div><div class="meta">{{ t['stat_out'] }}</div></div>
  <div class="stat-box"><div class="stat-num" style="color:#2563eb;" id="statTotalPhotos">{{ total_photos }}</div><div class="meta">{{ t['stat_photos'] }}</div></div>
</div>

<div class="card bulk-card">
  <h3 style="margin-bottom:4px;">📸 {{ t['own_bulk_heading'] }}</h3>
  <p class="muted" style="margin-bottom:10px; font-size:0.86rem;">{{ t['own_bulk_sub'] }}</p>
  <div class="form-grid">
    <div><label>{{ t['own_bulk_files'] }}</label><input type="file" id="bulkFiles" accept="image/*" multiple></div>
    <div><label>{{ t['own_bulk_cat'] }}</label><select id="bulkCategory">{% for c in categories %}<option value="{{ c }}">{{ cat_labels.get(c, c) }}</option>{% endfor %}</select></div>
    <div><label>{{ t['own_bulk_price'] }}</label><input type="number" id="bulkPrice" step="0.01" min="0" value="499"></div>
    <div><label>{{ t['own_bulk_mrp'] }}</label><input type="number" id="bulkMrp" step="0.01" min="0" placeholder="Optional"></div>
    <div><label>{{ t['own_bulk_size'] }}</label><input type="text" id="bulkSize" placeholder="M, L, XL"></div>
    <div><label>{{ t['own_bulk_color'] }}</label><input type="text" id="bulkColor" placeholder="Assorted"></div>
    <div><label>{{ t['own_bulk_qty'] }}</label><input type="number" id="bulkQty" min="0" value="5"></div>
  </div>
  <div class="chk-row">
    <label class="chk-inline"><input type="checkbox" id="bulkNew" checked> 🆕 {{ t['own_mark_new'] }}</label>
    <label class="chk-inline"><input type="checkbox" id="bulkTrending"> 🔥 {{ t['own_mark_trending'] }}</label>
  </div>
  <div style="display:flex; gap:8px; flex-wrap:wrap; align-items:center;">
    <button type="button" class="btn btn-primary btn-sm" id="btnStartBulk">🚀 {{ t['own_bulk_start'] }}</button>
    <button type="button" class="btn btn-danger btn-sm" id="btnStopBulk" style="display:none;">⏹️ {{ t['own_bulk_stop'] }}</button>
    <span class="meta">{{ t['own_bulk_note'] }}</span>
  </div>
  <div class="bulk-prog" id="bulkProgressWrap">
    <div id="bulkStatusText" class="meta" style="font-weight:700; color:#1e3a8a;"></div>
    <div class="bulk-track"><div class="bulk-fill" id="bulkProgressFill"></div></div>
    <div id="bulkSummary" class="meta"></div>
  </div>
</div>

<div class="card">
  <h3 style="margin-bottom:10px;">➕ {{ t['add_item_heading'] }}</h3>
  <form method="post" action="{{ url_for('owner.add_item') }}" enctype="multipart/form-data">
    <div class="form-grid">
      <div><label>{{ t['item_name_label'] }}</label><input type="text" name="name" required placeholder="{{ t['item_name_placeholder'] }}"></div>
      <div><label>{{ t['category_label'] }} *</label><select name="category" required>{% for c in categories %}<option value="{{ c }}">{{ cat_labels.get(c, c) }}</option>{% endfor %}</select></div>
      <div><label>{{ t['size_label'] }}</label><input type="text" name="size" placeholder="{{ t['size_placeholder'] }}"></div>
      <div><label>{{ t['color_label'] }}</label><input type="text" name="color" placeholder="{{ t['color_placeholder'] }}"></div>
      <div><label>{{ t['price_label'] }}</label><input type="number" name="price" step="0.01" min="0" required placeholder="{{ t['price_placeholder'] }}"></div>
      <div><label>{{ t['own_mrp_label'] }}</label><input type="number" name="mrp" step="0.01" min="0" placeholder="{{ t['own_mrp_ph'] }}"></div>
      <div><label>{{ t['qty_label'] }}</label><input type="number" name="quantity" min="0" value="1" required></div>
      <div><label>{{ t['photo_label'] }}</label><input type="file" name="images" accept=".png,.jpg,.jpeg,.webp" multiple></div>
    </div>
    <div style="margin-bottom:8px;"><label>{{ t['own_desc_label'] }}</label><textarea name="description" rows="2" placeholder="{{ t['own_desc_ph'] }}"></textarea></div>
    <div class="chk-row">
      <label class="chk-inline"><input type="checkbox" name="is_new" value="1" checked> 🆕 {{ t['own_mark_new'] }}</label>
      <label class="chk-inline"><input type="checkbox" name="is_trending" value="1"> 🔥 {{ t['own_mark_trending'] }}</label>
    </div>
    <button type="submit" class="btn btn-primary btn-sm">{{ t['btn_add_stock'] }}</button>
  </form>
</div>

<div class="card">
  <h3 style="margin-bottom:10px;">📦 {{ t['my_stock_heading'] }} ({{ filtered_total }})</h3>
  <form method="get" action="{{ url_for('owner.dashboard') }}" style="margin-bottom:12px;">
    <div class="form-grid">
      <div><input type="text" name="q" value="{{ search }}" placeholder="{{ t['own_search_ph'] }}"></div>
      <div>
        <select name="category">
          <option value="">{{ t['all_categories_option'] }}</option>
          {% for c in categories %}<option value="{{ c }}" {% if c == selected_category %}selected{% endif %}>{{ cat_labels.get(c, c) }}</option>{% endfor %}
        </select>
      </div>
      <div>
        <select name="filter">
          <option value="all" {% if status_filter == 'all' %}selected{% endif %}>{{ t['own_filter_all'] }}</option>
          <option value="in_stock" {% if status_filter == 'in_stock' %}selected{% endif %}>{{ t['own_filter_in'] }}</option>
          <option value="out" {% if status_filter == 'out' %}selected{% endif %}>{{ t['own_filter_out'] }}</option>
          <option value="trending" {% if status_filter == 'trending' %}selected{% endif %}>{{ t['own_filter_trending'] }}</option>
          <option value="new" {% if status_filter == 'new' %}selected{% endif %}>{{ t['own_filter_new'] }}</option>
        </select>
      </div>
      <div style="display:flex; gap:6px; align-items:center;">
        <button type="submit" class="btn btn-primary btn-sm">{{ t['own_btn_filter'] }}</button>
        <a href="{{ url_for('owner.dashboard') }}" class="btn btn-secondary btn-sm">{{ t['own_btn_reset'] }}</a>
      </div>
    </div>
  </form>

  {% if items %}
    <div class="own-grid">
      {% for item in items %}
        <div class="own-card">
          <div class="own-img-wrap">
            {% if item['image_filename'] %}
              <img src="/uploads/{{ item['image_filename'] }}" alt="{{ item['name'] }}" loading="lazy">
            {% else %}
              <div class="own-img-ph">👕</div>
            {% endif %}
            <div class="own-pill-tl">
              {% if item['in_stock'] != 1 or item['quantity'] <= 0 %}<span class="mini-b b-out">OUT</span>{% endif %}
              {% if item['is_trending'] == 1 %}<span class="mini-b b-hot">HOT</span>{% endif %}
              {% if item['is_new'] == 1 %}<span class="mini-b b-new">NEW</span>{% endif %}
            </div>
            <div class="own-pill-br">📸 {{ item['photo_count'] }} • 👁️ {{ item['views_count'] or 0 }}</div>
          </div>
          <div class="own-body">
            <div class="own-name" title="{{ item['name'] }}">{{ item['name'] }}</div>
            <div class="own-meta">{{ cat_labels.get(item['category'], item['category']) }}{% if item['size'] %} • {{ item['size'] }}{% endif %}</div>
            <form method="post" action="{{ url_for('owner.update_item_quick', item_id=item['id']) }}" class="own-mini-form">
              <input type="hidden" name="next" value="{{ current_url }}">
              <input type="number" name="price" step="0.01" min="0" value="{{ '%.0f'|format(item['price']) }}" title="Price" style="flex:1.2;">
              <input type="number" name="quantity" min="0" value="{{ item['quantity'] }}" title="Qty" style="flex:0.8;">
              <button type="submit" style="background:#1e3a8a; color:#fff;">{{ t['btn_save'] }}</button>
            </form>
            <div class="own-acts">
              <form method="post" action="{{ url_for('owner.toggle_flag', item_id=item['id'], flag='trending') }}" style="display:inline;">
                <input type="hidden" name="next" value="{{ current_url }}">
                <button type="submit" class="btn-xs" style="background:{% if item['is_trending']==1 %}#ea580c; color:#fff{% else %}#e5e7eb; color:#111{% endif %};">🔥</button>
              </form>
              <form method="post" action="{{ url_for('owner.toggle_flag', item_id=item['id'], flag='new') }}" style="display:inline;">
                <input type="hidden" name="next" value="{{ current_url }}">
                <button type="submit" class="btn-xs" style="background:{% if item['is_new']==1 %}#2563eb; color:#fff{% else %}#e5e7eb; color:#111{% endif %};">NEW</button>
              </form>
              <form method="post" action="{{ url_for('owner.toggle_item', item_id=item['id']) }}" style="display:inline;">
                <input type="hidden" name="next" value="{{ current_url }}">
                <button type="submit" class="btn-xs" style="background:{% if item['in_stock']==1 and item['quantity']>0 %}#fee2e2; color:#991b1b{% else %}#dcfce7; color:#166534{% endif %};">{% if item['in_stock']==1 and item['quantity']>0 %}{{ t['btn_out'] }}{% else %}{{ t['btn_in'] }}{% endif %}</button>
              </form>
              <a href="{{ url_for('owner.edit_item', item_id=item['id']) }}" class="btn-xs" style="background:#dbeafe; color:#1e3a8a;">{{ t['btn_edit'] }}</a>
              <form method="post" action="{{ url_for('owner.delete_item', item_id=item['id']) }}" style="display:inline;" data-confirm="{{ t['confirm_delete'] }}" onsubmit="return confirm(this.dataset.confirm);">
                <input type="hidden" name="next" value="{{ current_url }}">
                <button type="submit" class="btn-xs" style="background:#f3f4f6; color:#991b1b;">🗑️</button>
              </form>
            </div>
          </div>
        </div>
      {% endfor %}
    </div>

    {% if total_pages > 1 %}
      <div class="pager">
        {% if page > 1 %}<a class="btn btn-secondary btn-sm" href="{{ url_for('owner.dashboard', q=search, category=selected_category, filter=status_filter, page=page-1) }}">← {{ t['own_prev'] }}</a>{% endif %}
        <span class="meta">{{ t['own_page_info'].format(page=page, pages=total_pages, total=filtered_total) }}</span>
        {% if page < total_pages %}<a class="btn btn-secondary btn-sm" href="{{ url_for('owner.dashboard', q=search, category=selected_category, filter=status_filter, page=page+1) }}">{{ t['own_next'] }} →</a>{% endif %}
      </div>
    {% endif %}
  {% else %}
    <p class="muted">{{ t['empty_inventory'] }}</p>
  {% endif %}
</div>

<script>
(function () {
  const MAX_PHOTOS = {{ max_photos }};
  let stopFlag = false;
  const btnStart = document.getElementById("btnStartBulk");
  const btnStop = document.getElementById("btnStopBulk");
  const fileInput = document.getElementById("bulkFiles");
  const wrap = document.getElementById("bulkProgressWrap");
  const statusEl = document.getElementById("bulkStatusText");
  const fillEl = document.getElementById("bulkProgressFill");
  const sumEl = document.getElementById("bulkSummary");

  function compress(file) {
    return new Promise((resolve) => {
      const reader = new FileReader();
      reader.onerror = () => resolve(file);
      reader.onload = (ev) => {
        const img = new Image();
        img.onerror = () => resolve(file);
        img.onload = () => {
          const w = img.naturalWidth || img.width, h = img.naturalHeight || img.height;
          if (!w || !h) { resolve(file); return; }
          const scale = Math.min(1, 900 / Math.max(w, h));
          const c = document.createElement("canvas");
          c.width = Math.max(1, Math.round(w * scale));
          c.height = Math.max(1, Math.round(h * scale));
          const ctx = c.getContext("2d");
          ctx.fillStyle = "#ffffff";
          ctx.fillRect(0, 0, c.width, c.height);
          ctx.drawImage(img, 0, 0, c.width, c.height);
          c.toBlob((blob) => {
            if (!blob) { resolve(file); return; }
            const name = (file.name || "item.jpg").replace(/\\.[^.]+$/, "") + ".jpg";
            resolve(new File([blob], name, { type: "image/jpeg" }));
          }, "image/jpeg", 0.78);
        };
        img.src = ev.target.result;
      };
      reader.readAsDataURL(file);
    });
  }

  async function uploadOne(file, defs) {
    const comp = await compress(file);
    if (comp.size > 4.5 * 1024 * 1024) return { ok: false, error: "Too large: " + file.name };
    const fd = new FormData();
    fd.append("image", comp, comp.name);
    fd.append("orig_name", file.name || "item.jpg");
    fd.append("category", defs.category);
    fd.append("price", defs.price);
    fd.append("mrp", defs.mrp);
    fd.append("size", defs.size);
    fd.append("color", defs.color);
    fd.append("quantity", defs.quantity);
    fd.append("is_new", defs.isNew ? "1" : "0");
    fd.append("is_trending", defs.isTrending ? "1" : "0");
    for (let i = 0; i < 2; i++) {
      try {
        const r = await fetch("/api/bulk_upload_item", { method: "POST", body: fd });
        const d = await r.json();
        if (r.ok && d.ok) return d;
        if (r.status === 503 && i === 0) { await new Promise((x) => setTimeout(x, 500)); continue; }
        return { ok: false, error: d.error || ("HTTP " + r.status), stop: !!d.limit_reached };
      } catch (e) {
        if (i === 0) { await new Promise((x) => setTimeout(x, 500)); continue; }
        return { ok: false, error: "Network error" };
      }
    }
    return { ok: false, error: "Failed" };
  }

  var af = document.querySelector('form[action$="add_item"]');
  if (af) af.addEventListener("submit", async function (e) {
    var inp = af.querySelector('input[type="file"]');
    if (!inp || !inp.files.length || !window.DataTransfer) return;
    e.preventDefault();
    af.querySelector('button[type="submit"]').disabled = true;
    var dt = new DataTransfer();
    for (const f of Array.from(inp.files)) dt.items.add(await compress(f));
    inp.files = dt.files;
    af.submit();
  });

  if (btnStop) btnStop.addEventListener("click", () => { stopFlag = true; btnStop.disabled = true; });
  if (btnStart) btnStart.addEventListener("click", async () => {
    const files = Array.from(fileInput.files || []);
    if (!files.length) { alert("Select at least one photo first."); return; }
    const defs = {
      category: document.getElementById("bulkCategory").value,
      price: document.getElementById("bulkPrice").value || "0",
      mrp: document.getElementById("bulkMrp").value || "",
      size: document.getElementById("bulkSize").value || "",
      color: document.getElementById("bulkColor").value || "",
      quantity: document.getElementById("bulkQty").value || "1",
      isNew: document.getElementById("bulkNew").checked,
      isTrending: document.getElementById("bulkTrending").checked,
    };
    stopFlag = false; btnStart.disabled = true; btnStop.style.display = "inline-block"; btnStop.disabled = false;
    wrap.style.display = "block"; sumEl.textContent = "";
    let ok = 0, fail = 0; const errs = [];
    for (let i = 0; i < files.length; i++) {
      if (stopFlag) break;
      statusEl.textContent = "Uploading " + (i + 1) + " / " + files.length + " (" + files[i].name + ")...";
      fillEl.style.width = Math.round((i / files.length) * 100) + "%";
      const res = await uploadOne(files[i], defs);
      if (res.ok) {
        ok++;
        ["capItemsText", "statTotalItems"].forEach((id) => { const n = document.getElementById(id); if (n) n.textContent = res.total_items; });
        ["capPhotosText", "statTotalPhotos"].forEach((id) => { const n = document.getElementById(id); if (n) n.textContent = res.total_photos; });
        const b = document.getElementById("capBarFill"); if (b) b.style.width = Math.min(100, Math.round((res.total_photos / MAX_PHOTOS) * 100)) + "%";
      } else {
        fail++; if (errs.length < 5) errs.push(res.error || files[i].name); if (res.stop) break;
      }
      fillEl.style.width = Math.round(((i + 1) / files.length) * 100) + "%";
    }
    btnStart.disabled = false; btnStop.style.display = "none"; fileInput.value = "";
    statusEl.textContent = (stopFlag ? "Stopped. " : "Done! ") + "Uploaded: " + ok + " | Failed: " + fail;
    if (errs.length) sumEl.textContent = errs.join(" | ");
    else if (ok > 0) { sumEl.textContent = "Refreshing list..."; setTimeout(() => location.reload(), 800); }
  });
})();
</script>
"""

EDIT_ITEM_HTML = """
<style>
  .gal-grid { display:grid; grid-template-columns:repeat(auto-fill,minmax(110px,1fr)); gap:10px; margin-bottom:12px; }
  .gal-tile { border:1px solid #e5e7eb; border-radius:10px; overflow:hidden; background:#fff; text-align:center; padding-bottom:6px; }
  .gal-tile img { width:100%; height:105px; object-fit:cover; display:block; margin-bottom:6px; }
  .chk-inline { display:inline-flex; align-items:center; gap:5px; margin:0; cursor:pointer; font-size:0.86rem; font-weight:600; }
  .chk-inline input { width:auto; }
</style>
<div class="card" style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:8px;">
  <h2>✏️ {{ t['own_edit_heading'] }}</h2>
  <div style="display:flex; gap:6px;"><a href="/item/{{ item['id'] }}" class="btn btn-secondary btn-sm">{{ t['btn_view'] }}</a><a href="{{ url_for('owner.dashboard') }}" class="btn btn-secondary btn-sm">← {{ t['own_back_dash'] }}</a></div>
</div>
<div class="card">
  <form method="post" action="{{ url_for('owner.edit_item', item_id=item['id']) }}" enctype="multipart/form-data">
    <div class="form-grid">
      <div><label>{{ t['item_name_label'] }}</label><input type="text" name="name" required value="{{ item['name'] }}"></div>
      <div><label>{{ t['category_label'] }}</label><select name="category">{% for c in categories %}<option value="{{ c }}" {% if c == item['category'] %}selected{% endif %}>{{ cat_labels.get(c, c) }}</option>{% endfor %}</select></div>
      <div><label>{{ t['size_label'] }}</label><input type="text" name="size" value="{{ item['size'] or '' }}"></div>
      <div><label>{{ t['color_label'] }}</label><input type="text" name="color" value="{{ item['color'] or '' }}"></div>
      <div><label>{{ t['price_label'] }}</label><input type="number" name="price" step="0.01" min="0" required value="{{ item['price'] }}"></div>
      <div><label>{{ t['own_mrp_label'] }}</label><input type="number" name="mrp" step="0.01" min="0" value="{{ '' if item['mrp'] is none else item['mrp'] }}"></div>
      <div><label>{{ t['qty_label'] }}</label><input type="number" name="quantity" min="0" required value="{{ item['quantity'] }}"></div>
      <div><label>{{ t['own_replace_cover'] }}</label><input type="file" name="cover_image" accept=".png,.jpg,.jpeg,.webp"></div>
    </div>
    <div style="margin-bottom:10px;"><label>{{ t['own_desc_label'] }}</label><textarea name="description" rows="2">{{ item['description'] or '' }}</textarea></div>
    <div style="display:flex; gap:14px; flex-wrap:wrap; margin-bottom:12px;">
      <label class="chk-inline"><input type="checkbox" name="in_stock" value="1" {% if item['in_stock']==1 %}checked{% endif %}> ✅ {{ t['in_stock_badge'] }}</label>
      <label class="chk-inline"><input type="checkbox" name="is_new" value="1" {% if item['is_new']==1 %}checked{% endif %}> 🆕 {{ t['own_mark_new'] }}</label>
      <label class="chk-inline"><input type="checkbox" name="is_trending" value="1" {% if item['is_trending']==1 %}checked{% endif %}> 🔥 {{ t['own_mark_trending'] }}</label>
    </div>
    <button type="submit" class="btn btn-primary btn-sm">{{ t['own_save_changes'] }}</button>
  </form>
</div>
<div class="card">
  <h3 style="margin-bottom:10px;">🖼️ {{ t['own_gallery_heading'] }}</h3>
  <div class="gal-grid">
    {% if item['image_filename'] %}<div class="gal-tile"><img src="/uploads/{{ item['image_filename'] }}" alt="Cover"><span class="badge badge-ok">{{ t['own_cover_badge'] }}</span></div>{% endif %}
    {% for img in extra_images %}
      <div class="gal-tile">
        <img src="/uploads/{{ img['filename'] }}" alt="Extra">
        <form method="post" action="{{ url_for('owner.item_delete_photo', photo_id=img['id']) }}" data-confirm="{{ t['own_confirm_del_photo'] }}" onsubmit="return confirm(this.dataset.confirm);"><button type="submit" class="btn btn-danger btn-sm">🗑️</button></form>
      </div>
    {% endfor %}
  </div>
  {% if not extra_images %}<p class="muted" style="margin-bottom:10px;">{{ t['own_no_extra_photos'] }}</p>{% endif %}
  <form method="post" action="{{ url_for('owner.item_add_photos', item_id=item['id']) }}" enctype="multipart/form-data">
    <label>{{ t['own_add_more_photos'] }}</label>
    <div style="display:flex; gap:8px; flex-wrap:wrap; align-items:center;">
      <input type="file" name="images" accept=".png,.jpg,.jpeg,.webp" multiple required style="max-width:300px;">
      <button type="submit" class="btn btn-success btn-sm">➕ {{ t['own_upload_photos_btn'] }}</button>
    </div>
  </form>
</div>
"""


# ---------- Auth Routes ----------

@bp.route("/register", methods=["GET", "POST"])
def register():
    prefill = {k: request.args.get(k, "").strip() for k in ("shop_name", "city_area", "phone", "lat", "lng", "place_id", "address", "map_source")}
    if request.method == "POST":
        shop_name = request.form.get("shop_name", "").strip()
        owner_name = request.form.get("owner_name", "").strip()
        city_area = request.form.get("city_area", "").strip()
        phone = request.form.get("phone", "").strip()
        username = request.form.get("username", "").strip().lower().replace(" ", "_")
        password = request.form.get("password", "")
        if not shop_name or not owner_name or not username or len(password) < 4:
            flash(tr("flash_reg_invalid"), "danger")
            return render_page(REGISTER_HTML, title=tr("title_register"), prefill=prefill)
        db = get_db()
        try:
            cur = db.execute(
                """INSERT INTO shops (shop_name, owner_name, username, password_hash, city_area, phone, address, latitude, longitude, place_id, map_source, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (shop_name, owner_name, username, generate_password_hash(password), city_area, phone,
                 request.form.get("address", "").strip(), _safe_float(request.form.get("latitude")),
                 _safe_float(request.form.get("longitude")), request.form.get("place_id", "").strip(),
                 request.form.get("map_source", "").strip(), datetime.now().strftime("%Y-%m-%d %H:%M")),
            )
            db.commit()
            session["shop_id"] = cur.lastrowid
            session["shop_name"] = shop_name
            flash(tr("flash_reg_success"), "success")
            return redirect(url_for("owner.dashboard"))
        except sqlite3.IntegrityError:
            flash(tr("flash_username_taken"), "danger")
    return render_page(REGISTER_HTML, title=tr("title_register"), prefill=prefill)


@bp.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip().lower()
        password = request.form.get("password", "")
        shop = get_db().execute("SELECT * FROM shops WHERE username = ?", (username,)).fetchone()
        if shop and check_password_hash(shop["password_hash"], password):
            session["shop_id"] = shop["id"]
            session["shop_name"] = shop["shop_name"]
            flash(tr("flash_welcome", shop_name=shop["shop_name"]), "success")
            return redirect(url_for("owner.dashboard"))
        flash(tr("flash_login_failed"), "danger")
    return render_page(LOGIN_HTML, title=tr("title_login"))


@bp.route("/logout")
def logout():
    lang_saved = session.get("lang", config.DEFAULT_LANGUAGE)
    session.clear()
    session["lang"] = lang_saved
    flash(tr("flash_logged_out"), "success")
    return redirect("/")


# ---------- Dashboard & Inventory Routes ----------

@bp.route("/dashboard")
@login_required
def dashboard():
    db = get_db()
    shop_id = session["shop_id"]
    shop_row = db.execute("SELECT * FROM shops WHERE id = ?", (shop_id,)).fetchone()
    if not shop_row:
        session.clear()
        return redirect(url_for("owner.login"))

    total_count, total_photos = _shop_usage(db, shop_id)
    available_count = db.execute("SELECT COUNT(*) FROM items WHERE shop_id = ? AND in_stock = 1 AND quantity > 0", (shop_id,)).fetchone()[0]
    search = request.args.get("q", "").strip()
    selected_category = request.args.get("category", "").strip()
    status_filter = request.args.get("filter", "all").strip()
    try:
        page = max(1, int(request.args.get("page", 1)))
    except ValueError:
        page = 1

    where, params = "WHERE shop_id = ?", [shop_id]
    if search:
        like = f"%{search}%"
        where += " AND (name LIKE ? OR color LIKE ? OR size LIKE ?)"
        params.extend([like, like, like])
    if selected_category:
        where += " AND category = ?"
        params.append(selected_category)
    if status_filter == "in_stock":
        where += " AND in_stock = 1 AND quantity > 0"
    elif status_filter == "out":
        where += " AND (in_stock = 0 OR quantity <= 0)"
    elif status_filter == "trending":
        where += " AND is_trending = 1"
    elif status_filter == "new":
        where += " AND is_new = 1"

    filtered_total = db.execute(f"SELECT COUNT(*) FROM items {where}", params).fetchone()[0]
    total_pages = max(1, math.ceil(filtered_total / DASH_PER_PAGE))
    page = min(page, total_pages)
    rows = db.execute(f"SELECT * FROM items {where} ORDER BY id DESC LIMIT ? OFFSET ?", params + [DASH_PER_PAGE, (page - 1) * DASH_PER_PAGE]).fetchall()

    extra_counts = {}
    if rows:
        ids = [r["id"] for r in rows]
        ph = ",".join("?" for _ in ids)
        for er in db.execute(f"SELECT item_id, COUNT(*) AS cnt FROM item_images WHERE item_id IN ({ph}) GROUP BY item_id", ids).fetchall():
            extra_counts[er["item_id"]] = er["cnt"]

    items = [dict(r, photo_count=(1 if r["image_filename"] else 0) + extra_counts.get(r["id"], 0)) for r in rows]
    share_url = f"{request.url_root.rstrip('/')}/shop/{shop_id}?src=qr"
    qr_enabled = "qr_code.page" in current_app.view_functions
    my_qr_url = url_for("qr_code.page", target=f"/shop/{shop_id}?src=qr") if qr_enabled else ""
    photo_pct = min(100, round((total_photos / MAX_PHOTOS_PER_SHOP) * 100)) if MAX_PHOTOS_PER_SHOP else 0

    return render_page(
        DASHBOARD_HTML, title=tr("title_dashboard"), shop=dict(shop_row), items=items, categories=CATEGORIES,
        search=search, selected_category=selected_category, status_filter=status_filter, page=page,
        total_pages=total_pages, filtered_total=filtered_total, total_count=total_count,
        available_count=available_count, out_count=total_count - available_count, total_photos=total_photos,
        max_items=MAX_ITEMS_PER_SHOP, max_photos=MAX_PHOTOS_PER_SHOP,
        photo_pct=photo_pct,
        share_url=share_url, my_qr_url=my_qr_url, qr_enabled=qr_enabled,
        offers_enabled=("offers.my_offers" in current_app.view_functions),
        current_url=(request.full_path if request.query_string else request.path),
    )


@bp.route("/add_item", methods=["POST"])
@login_required
def add_item():
    db = get_db()
    shop_id = session["shop_id"]
    total_items, total_photos = _shop_usage(db, shop_id)
    if total_items >= MAX_ITEMS_PER_SHOP:
        flash(tr("flash_item_limit", max_items=MAX_ITEMS_PER_SHOP), "danger")
        return redirect(url_for("owner.dashboard"))
    name = request.form.get("name", "").strip()
    if not name:
        flash(tr("flash_name_required"), "danger")
        return redirect(url_for("owner.dashboard"))
    category = request.form.get("category", "Other").strip()
    if category not in CATEGORIES:
        category = "Other"
    try:
        price = float(request.form.get("price", 0))
        quantity = int(request.form.get("quantity", 0))
        if not math.isfinite(price) or price < 0 or quantity < 0:
            raise ValueError()
    except ValueError:
        flash(tr("flash_invalid_numbers"), "danger")
        return redirect(url_for("owner.dashboard"))
    mrp, ok_mrp = _parse_optional_mrp(request.form.get("mrp"))
    if not ok_mrp:
        flash(tr("flash_invalid_numbers"), "danger")
        return redirect(url_for("owner.dashboard"))

    files = request.files.getlist("images") or ([request.files.get("image")] if request.files.get("image") else [])
    saved = []
    for f in files:
        if not f or not f.filename:
            continue
        if total_photos + len(saved) >= MAX_PHOTOS_PER_SHOP:
            flash(tr("flash_photo_limit", max_photos=MAX_PHOTOS_PER_SHOP), "warning")
            break
        fn, ok = _save_photo(f)
        if not ok:
            for prev in saved:
                _remove_photo(prev)
            flash(tr("flash_invalid_photo"), "warning")
            return redirect(url_for("owner.dashboard"))
        if fn:
            saved.append(fn)

    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    cur = db.execute(
        """INSERT INTO items (shop_id, name, category, size, color, price, mrp, quantity, in_stock, image_filename, description, is_trending, is_new, views_count, updated_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?)""",
        (shop_id, name, category, request.form.get("size", "").strip(), request.form.get("color", "").strip(),
         round(price, 2), mrp, quantity, 1 if quantity > 0 else 0, saved[0] if saved else "",
         request.form.get("description", "").strip(), 1 if request.form.get("is_trending") == "1" else 0,
         1 if request.form.get("is_new") == "1" else 0, now),
    )
    for fn in saved[1:]:
        db.execute("INSERT INTO item_images (item_id, shop_id, filename, created_at) VALUES (?, ?, ?, ?)", (cur.lastrowid, shop_id, fn, now))
    db.commit()
    flash(tr("flash_item_added"), "success")
    return redirect(url_for("owner.dashboard"))


@bp.route("/api/bulk_upload_item", methods=["POST"])
def api_bulk_upload_item():
    shop_id = session.get("shop_id")
    if not shop_id:
        return jsonify({"ok": False, "error": "Please log in first."}), 401
    try:
        db = get_db()
        total_items, total_photos = _shop_usage(db, shop_id)
        if total_items >= MAX_ITEMS_PER_SHOP:
            return jsonify({"ok": False, "limit_reached": True, "error": f"Item limit reached ({MAX_ITEMS_PER_SHOP})."}), 400
        if total_photos >= MAX_PHOTOS_PER_SHOP:
            return jsonify({"ok": False, "limit_reached": True, "error": f"Photo limit reached ({MAX_PHOTOS_PER_SHOP})."}), 400
        photo = request.files.get("image")
        if not photo or not photo.filename:
            return jsonify({"ok": False, "error": "No image provided."}), 400
        fname, ok = _save_photo(photo)
        if not ok or not fname:
            return jsonify({"ok": False, "error": "Use PNG/JPG/JPEG/WEBP only."}), 400
        category = request.form.get("category", "Other").strip()
        if category not in CATEGORIES:
            category = "Other"
        try:
            price = max(0.0, float(request.form.get("price", 0) or 0))
            price = price if math.isfinite(price) else 0.0
        except ValueError:
            price = 0.0
        mrp, ok_mrp = _parse_optional_mrp(request.form.get("mrp"))
        try:
            qty = max(0, int(request.form.get("quantity", 1) or 1))
        except ValueError:
            qty = 1
        name = _clean_title(request.form.get("orig_name", photo.filename))
        now = datetime.now().strftime("%Y-%m-%d %H:%M")
        cur = db.execute(
            """INSERT INTO items (shop_id, name, category, size, color, price, mrp, quantity, in_stock, image_filename, description, is_trending, is_new, views_count, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '', ?, ?, 0, ?)""",
            (shop_id, name, category, request.form.get("size", "").strip(), request.form.get("color", "").strip(),
             round(price, 2), mrp if ok_mrp else None, qty, 1 if qty > 0 else 0, fname,
             1 if request.form.get("is_trending") == "1" else 0, 1 if request.form.get("is_new") == "1" else 0, now),
        )
        _attach_item_qr(db, cur.lastrowid)
        db.commit()
        return jsonify({"ok": True, "item_id": cur.lastrowid, "name": name, "total_items": total_items + 1, "total_photos": total_photos + 1})
    except sqlite3.OperationalError:
        return jsonify({"ok": False, "error": "Database busy, retrying..."}), 503


@bp.route("/edit_item/<int:item_id>", methods=["GET", "POST"])
@login_required
def edit_item(item_id):
    db = get_db()
    shop_id = session["shop_id"]
    row = db.execute("SELECT * FROM items WHERE id = ? AND shop_id = ?", (item_id, shop_id)).fetchone()
    if not row:
        flash(tr("flash_item_not_found"), "danger")
        return redirect(url_for("owner.dashboard"))
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        if not name:
            flash(tr("flash_name_required"), "danger")
            return redirect(url_for("owner.edit_item", item_id=item_id))
        category = request.form.get("category", "Other").strip()
        if category not in CATEGORIES:
            category = "Other"
        try:
            price = float(request.form.get("price", 0))
            qty = int(request.form.get("quantity", 0))
            if not math.isfinite(price) or price < 0 or qty < 0:
                raise ValueError()
        except ValueError:
            flash(tr("flash_invalid_numbers"), "danger")
            return redirect(url_for("owner.edit_item", item_id=item_id))
        mrp, ok_mrp = _parse_optional_mrp(request.form.get("mrp"))
        if not ok_mrp:
            flash(tr("flash_invalid_numbers"), "danger")
            return redirect(url_for("owner.edit_item", item_id=item_id))
        cover = row["image_filename"] or ""
        new_cov = request.files.get("cover_image")
        if new_cov and new_cov.filename:
            _, tp = _shop_usage(db, shop_id)
            if not cover and tp >= MAX_PHOTOS_PER_SHOP:
                flash(tr("flash_photo_limit", max_photos=MAX_PHOTOS_PER_SHOP), "warning")
                return redirect(url_for("owner.edit_item", item_id=item_id))
            fn, ok = _save_photo(new_cov)
            if not ok:
                flash(tr("flash_invalid_photo"), "warning")
                return redirect(url_for("owner.edit_item", item_id=item_id))
            if cover:
                _remove_photo(cover)
            cover = fn
        in_stock = 1 if (request.form.get("in_stock") == "1" and qty > 0) else 0
        db.execute(
            """UPDATE items SET name=?, category=?, size=?, color=?, price=?, mrp=?, quantity=?, in_stock=?,
               image_filename=?, description=?, is_trending=?, is_new=?, updated_at=? WHERE id=? AND shop_id=?""",
            (name, category, request.form.get("size", "").strip(), request.form.get("color", "").strip(),
             round(price, 2), mrp, qty, in_stock, cover, request.form.get("description", "").strip(),
             1 if request.form.get("is_trending") == "1" else 0, 1 if request.form.get("is_new") == "1" else 0,
             datetime.now().strftime("%Y-%m-%d %H:%M"), item_id, shop_id),
        )
        db.commit()
        flash(tr("flash_item_updated"), "success")
        return redirect(url_for("owner.edit_item", item_id=item_id))
    extras = [dict(r) for r in db.execute("SELECT * FROM item_images WHERE item_id = ? AND shop_id = ? ORDER BY id ASC", (item_id, shop_id)).fetchall()]
    return render_page(EDIT_ITEM_HTML, title=tr("title_edit_item"), item=dict(row), extra_images=extras, categories=CATEGORIES)


@bp.route("/item_add_photos/<int:item_id>", methods=["POST"])
@login_required
def item_add_photos(item_id):
    db, shop_id = get_db(), session["shop_id"]
    row = db.execute("SELECT id, image_filename FROM items WHERE id = ? AND shop_id = ?", (item_id, shop_id)).fetchone()
    if not row:
        flash(tr("flash_item_not_found"), "danger")
        return redirect(url_for("owner.dashboard"))
    _, tp = _shop_usage(db, shop_id)
    cover, added, now = row["image_filename"] or "", 0, datetime.now().strftime("%Y-%m-%d %H:%M")
    for f in request.files.getlist("images"):
        if not f or not f.filename:
            continue
        if tp + added >= MAX_PHOTOS_PER_SHOP:
            flash(tr("flash_photo_limit", max_photos=MAX_PHOTOS_PER_SHOP), "warning")
            break
        fn, ok = _save_photo(f)
        if not ok:
            flash(tr("flash_invalid_photo"), "warning")
            continue
        if not cover:
            db.execute("UPDATE items SET image_filename=?, updated_at=? WHERE id=? AND shop_id=?", (fn, now, item_id, shop_id))
            cover = fn
        else:
            db.execute("INSERT INTO item_images (item_id, shop_id, filename, created_at) VALUES (?, ?, ?, ?)", (item_id, shop_id, fn, now))
        added += 1
    db.commit()
    if added:
        flash(tr("flash_photos_added", count=added), "success")
    return redirect(url_for("owner.edit_item", item_id=item_id))


@bp.route("/item_delete_photo/<int:photo_id>", methods=["POST"])
@login_required
def item_delete_photo(photo_id):
    db, shop_id = get_db(), session["shop_id"]
    row = db.execute("SELECT * FROM item_images WHERE id = ? AND shop_id = ?", (photo_id, shop_id)).fetchone()
    if not row:
        flash(tr("flash_item_not_found"), "danger")
        return redirect(url_for("owner.dashboard"))
    _remove_photo(row["filename"])
    db.execute("DELETE FROM item_images WHERE id = ? AND shop_id = ?", (photo_id, shop_id))
    db.commit()
    flash(tr("flash_photo_deleted"), "success")
    return redirect(url_for("owner.edit_item", item_id=row["item_id"]))


@bp.route("/update_item_quick/<int:item_id>", methods=["POST"])
@login_required
def update_item_quick(item_id):
    next_url = _safe_dash_next(request.form.get("next"))
    try:
        price = float(request.form.get("price", 0))
        qty = int(request.form.get("quantity", 0))
        if not math.isfinite(price) or price < 0 or qty < 0:
            raise ValueError()
    except ValueError:
        flash(tr("flash_invalid_numbers"), "danger")
        return redirect(next_url)
    db = get_db()
    db.execute(
        "UPDATE items SET price=?, quantity=?, in_stock=?, updated_at=? WHERE id=? AND shop_id=?",
        (round(price, 2), qty, 1 if qty > 0 else 0, datetime.now().strftime("%Y-%m-%d %H:%M"), item_id, session["shop_id"]),
    )
    db.commit()
    flash(tr("flash_status_updated"), "success")
    return redirect(next_url)


@bp.route("/toggle_flag/<int:item_id>/<flag>", methods=["POST"])
@login_required
def toggle_flag(item_id, flag):
    next_url = _safe_dash_next(request.form.get("next"))
    col = {"trending": "is_trending", "new": "is_new"}.get(flag)
    if not col:
        return redirect(next_url)
    db = get_db()
    row = db.execute(f"SELECT {col} FROM items WHERE id=? AND shop_id=?", (item_id, session["shop_id"])).fetchone()
    if row:
        db.execute(f"UPDATE items SET {col}=?, updated_at=? WHERE id=? AND shop_id=?",
                   (0 if row[col] == 1 else 1, datetime.now().strftime("%Y-%m-%d %H:%M"), item_id, session["shop_id"]))
        db.commit()
        flash(tr("flash_status_updated"), "success")
    return redirect(next_url)


@bp.route("/toggle_item/<int:item_id>", methods=["POST"])
@login_required
def toggle_item(item_id):
    next_url = _safe_dash_next(request.form.get("next"))
    db = get_db()
    item = db.execute("SELECT in_stock, quantity FROM items WHERE id=? AND shop_id=?", (item_id, session["shop_id"])).fetchone()
    if item:
        ns, nq = (0, item["quantity"]) if (item["in_stock"] == 1 and item["quantity"] > 0) else (1, max(1, item["quantity"]))
        db.execute("UPDATE items SET in_stock=?, quantity=?, updated_at=? WHERE id=? AND shop_id=?",
                   (ns, nq, datetime.now().strftime("%Y-%m-%d %H:%M"), item_id, session["shop_id"]))
        db.commit()
        flash(tr("flash_status_updated"), "success")
    return redirect(next_url)


@bp.route("/update_qty/<int:item_id>", methods=["POST"])
@login_required
def update_qty(item_id):
    next_url = _safe_dash_next(request.form.get("next"))
    try:
        qty = max(0, int(request.form.get("quantity", 0)))
    except ValueError:
        flash(tr("flash_invalid_numbers"), "danger")
        return redirect(next_url)
    db = get_db()
    db.execute("UPDATE items SET quantity=?, in_stock=?, updated_at=? WHERE id=? AND shop_id=?",
               (qty, 1 if qty > 0 else 0, datetime.now().strftime("%Y-%m-%d %H:%M"), item_id, session["shop_id"]))
    db.commit()
    flash(tr("flash_status_updated"), "success")
    return redirect(next_url)


@bp.route("/delete_item/<int:item_id>", methods=["POST"])
@login_required
def delete_item(item_id):
    next_url = _safe_dash_next(request.form.get("next"))
    db = get_db()
    item = db.execute("SELECT image_filename FROM items WHERE id=? AND shop_id=?", (item_id, session["shop_id"])).fetchone()
    if item:
        _remove_photo(item["image_filename"])
        for er in db.execute("SELECT filename FROM item_images WHERE item_id=? AND shop_id=?", (item_id, session["shop_id"])).fetchall():
            _remove_photo(er["filename"])
        db.execute("DELETE FROM item_images WHERE item_id=? AND shop_id=?", (item_id, session["shop_id"]))
        db.execute("DELETE FROM items WHERE id=? AND shop_id=?", (item_id, session["shop_id"]))
        db.commit()
        flash(tr("flash_item_deleted"), "success")
    return redirect(next_url)





def _attach_item_qr(db, item_id):
    """Auto-generates unique QR token for newly added/updated item."""
    try:
        from modules.qr_inventory import ensure_item_qr_token
        row = db.execute(
            "SELECT id, shop_id, name, size, color, qr_token FROM items WHERE id = ?",
            (item_id,)
        ).fetchone()
        if row:
            ensure_item_qr_token(db, row)
    except Exception:
        pass

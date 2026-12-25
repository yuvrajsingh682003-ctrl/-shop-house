import math
import os
import re
import urllib.parse
import uuid
from datetime import date, datetime

from flask import (
    Blueprint,
    flash,
    jsonify,
    redirect,
    request,
    send_from_directory,
    session,
    url_for,
)

import config
from core.db import add_column_if_missing, get_db, register_schema_init
from core.i18n import CATEGORIES, register_translations, tr
from core.ui import register_nav_item, render_page

bp = Blueprint("offers", __name__)

OFFER_CATEGORIES = ["All Store"] + list(CATEGORIES)
MONTH_NAMES = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


# ---------- Safe Auto-Migration ----------

def _init_offers_table(conn):
    """Creates or upgrades the offers table without deleting existing rows."""
    conn.execute("""
        CREATE TABLE IF NOT EXISTS offers (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            shop_id INTEGER NOT NULL,
            title TEXT NOT NULL,
            discount_text TEXT NOT NULL,
            category TEXT DEFAULT 'Other',
            valid_until TEXT DEFAULT '',
            created_at TEXT NOT NULL,
            FOREIGN KEY (shop_id) REFERENCES shops (id) ON DELETE CASCADE
        )
    """)
    add_column_if_missing(conn, "offers", "shop_name_display", "TEXT DEFAULT ''")
    add_column_if_missing(conn, "offers", "area_city", "TEXT DEFAULT ''")
    add_column_if_missing(conn, "offers", "full_address", "TEXT DEFAULT ''")
    add_column_if_missing(conn, "offers", "description", "TEXT DEFAULT ''")
    add_column_if_missing(conn, "offers", "original_price", "REAL")
    add_column_if_missing(conn, "offers", "offer_price", "REAL")
    add_column_if_missing(conn, "offers", "valid_from", "TEXT DEFAULT ''")
    add_column_if_missing(conn, "offers", "image_filename", "TEXT DEFAULT ''")
    add_column_if_missing(conn, "offers", "is_active", "INTEGER NOT NULL DEFAULT 1")
    add_column_if_missing(conn, "offers", "updated_at", "TEXT DEFAULT ''")


register_schema_init(_init_offers_table)


# ---------- Translations (EN default, HI, PA) ----------

register_translations({
    "en": {
        "nav_offers": "Offers",
        "nav_my_offers": "My Offers",
        "title_offers": "Shop Offers & Discounts",
        "title_my_offers": "Manage My Shop Offers",
        "title_edit_offer": "Edit Offer",
        "offers_heading": "Active Offers & Discounts",
        "offers_subtitle": "Special deals posted directly by local clothing shops with full shop name, address, and validity dates.",
        "offers_shop_heading": "Offers at {shop_name}",
        "offers_shop_subtitle": "Deals and discounts posted by this shop owner.",
        "my_offers_heading": "Manage Offers — {shop_name}",
        "my_offers_subtitle": "Add, edit, pause, or delete offers for your shop anytime. Only you (the owner) can manage or delete your offers.",
        "offer_btn_my_offers": "My Shop Offers",
        "offer_btn_login_post": "Owner Login to Post Offer",
        "offer_btn_all_offers": "All Shop Offers",
        "offer_btn_back_dashboard": "Back to Dashboard",
        "add_offer_heading": "Post a New Offer for Your Shop",
        "edit_offer_heading": "Edit Offer Details",
        "offer_shop_name_label": "Shop Name *",
        "offer_shop_name_ph": "Your shop name",
        "offer_area_label": "Area / Market / City *",
        "offer_area_ph": "e.g., Main Bazar, Dera Bassi",
        "offer_address_label": "Full Shop Address / Location *",
        "offer_address_ph": "Shop no., street, landmark, city...",
        "offer_title_label": "Offer Title *",
        "offer_title_placeholder": "e.g., Flat 20% Off on Denim Jeans",
        "offer_badge_label": "Discount Label *",
        "offer_badge_placeholder": "e.g., 20% OFF / Buy 1 Get 1",
        "offer_cat_all_store": "Whole Shop / All Clothes",
        "offer_orig_price_label": "Original Price (₹, optional)",
        "offer_orig_price_ph": "e.g., 1499",
        "offer_sale_price_label": "Offer Price (₹, optional)",
        "offer_sale_price_ph": "e.g., 999",
        "offer_valid_from_label": "Valid From (Start Date, optional)",
        "offer_valid_label": "Valid Until (End Date, optional)",
        "offer_validity_title": "Validity",
        "offer_range_both": "{start} to {end}",
        "offer_range_from": "From {start} onwards",
        "offer_range_until": "Until {end}",
        "offer_range_open": "No expiry date set",
        "offer_desc_label": "Offer Details / Terms (optional)",
        "offer_desc_ph": "e.g., Valid on selected brands, sizes M to XL, in-store only.",
        "offer_photo_label": "Offer Banner / Photo (optional, max 5MB)",
        "offer_remove_photo": "Remove current photo",
        "btn_post_offer": "Post Offer",
        "btn_save_offer_changes": "Save Changes",
        "btn_cancel": "Cancel",
        "offer_filter_search": "Search (offer, shop, area, address)",
        "offer_filter_search_ph": "e.g., Jeans, 20% OFF, Main Bazar...",
        "offer_filter_shop": "Shop",
        "offer_filter_all_shops": "All Shops",
        "offer_filter_area": "Area / City",
        "offer_filter_all_areas": "All Areas",
        "offer_filter_status": "Status",
        "offer_status_active": "Active Now",
        "offer_status_upcoming": "Upcoming Only",
        "offer_status_all": "All (Active, Upcoming & Expired)",
        "offer_status_expired": "Expired Only",
        "offer_status_paused": "Paused (Mine)",
        "offer_btn_filter": "Filter",
        "offer_btn_reset": "Reset",
        "offer_badge_active": "Active",
        "offer_badge_upcoming": "Upcoming",
        "offer_badge_ends_today": "Ends Today",
        "offer_badge_expired": "Expired",
        "offer_badge_paused": "Paused",
        "offer_save_txt": "Save ₹{saved} ({pct}% OFF)",
        "offer_address_txt": "Address",
        "offer_btn_call": "Call",
        "offer_btn_directions": "Directions",
        "offer_btn_view_shop": "View Shop",
        "offer_btn_shop_offers": "All Offers From Shop",
        "offer_owner_controls": "Owner Controls (Only you can edit/delete)",
        "offer_btn_edit": "Edit",
        "offer_btn_pause": "Pause",
        "offer_btn_activate": "Activate",
        "btn_remove_offer": "Delete",
        "offer_confirm_delete": "Delete this offer permanently? Only the shop owner can do this.",
        "offer_stat_total": "Total",
        "offer_stat_active": "Active",
        "offer_stat_upcoming": "Upcoming",
        "offer_stat_paused": "Paused",
        "offer_stat_expired": "Expired",
        "no_offers": "No offers matched your filter right now.",
        "no_my_offers": "You have not posted any offers yet. Use the form above to add your first offer.",
        "offer_count_label": "offers",
        "flash_offer_added": "Offer posted successfully!",
        "flash_offer_updated": "Offer updated successfully!",
        "flash_offer_removed": "Offer deleted.",
        "flash_offer_paused": "Offer paused (hidden from customers).",
        "flash_offer_activated": "Offer is now active based on its dates.",
        "flash_offer_invalid": "Please enter Offer Title, Discount Label, and Shop Name.",
        "flash_offer_address_req": "Please enter the shop's area and full address for this offer.",
        "flash_offer_price_invalid": "Please enter valid non-negative numbers for prices.",
        "flash_offer_date_invalid": "Please pick valid dates for Valid From / Valid Until.",
        "flash_offer_date_order": "Valid Until date cannot be earlier than Valid From date.",
        "flash_offer_photo_invalid": "Upload PNG, JPG, JPEG, or WEBP images only.",
        "flash_login_first": "Please log in as a shop owner first.",
        "flash_offer_not_found": "Offer not found.",
        "flash_owner_only_delete": "Permission denied: only the shop owner who posted this offer can delete it.",
        "flash_owner_only_edit": "Permission denied: only the shop owner who posted this offer can edit it.",
    },
    "hi": {
        "nav_offers": "ऑफर",
        "nav_my_offers": "मेरे ऑफर",
        "title_offers": "दुकानों के ऑफर और डिस्काउंट",
        "title_my_offers": "मेरी दुकान के ऑफर मैनेज करें",
        "title_edit_offer": "ऑफर एडिट करें",
        "offers_heading": "चालू ऑफर और डिस्काउंट",
        "offers_subtitle": "लोकल कपड़ों की दुकानों द्वारा डाले गए ऑफर — पूरे दुकान नाम, पते और वैलिडिटी तारीख़ सहित।",
        "offers_shop_heading": "{shop_name} के ऑफर",
        "offers_shop_subtitle": "इस दुकान के मालिक द्वारा डाले गए डिस्काउंट और ऑफर।",
        "my_offers_heading": "ऑफर मैनेज करें — {shop_name}",
        "my_offers_subtitle": "यहीं से अपनी दुकान के ऑफर जोड़ें, एडिट करें, रोकें (Pause) या डिलीट करें। इन्हें केवल आप (मालिक) ही बदल या डिलीट कर सकते हैं।",
        "offer_btn_my_offers": "मेरे ऑफर मैनेज करें",
        "offer_btn_login_post": "ऑफर डालने के लिए लॉगिन करें",
        "offer_btn_all_offers": "सभी दुकानों के ऑफर",
        "offer_btn_back_dashboard": "डैशबोर्ड पर वापस",
        "add_offer_heading": "अपनी दुकान का नया ऑफर डालें",
        "edit_offer_heading": "ऑफर की जानकारी एडिट करें",
        "offer_shop_name_label": "दुकान का नाम *",
        "offer_shop_name_ph": "आपकी दुकान का नाम",
        "offer_area_label": "एरिया / मार्केट / शहर *",
        "offer_area_ph": "जैसे: Main Bazar, Dera Bassi",
        "offer_address_label": "दुकान का पूरा पता / लोकेशन *",
        "offer_address_ph": "शॉप नंबर, गली, लैंडमार्क, शहर...",
        "offer_title_label": "ऑफर का नाम *",
        "offer_title_placeholder": "जैसे: जींस पर फ्लैट 20% छूट",
        "offer_badge_label": "डिस्काउंट लेबल *",
        "offer_badge_placeholder": "जैसे: 20% OFF / Buy 1 Get 1",
        "offer_cat_all_store": "पूरी दुकान / सभी कपड़े",
        "offer_orig_price_label": "पुरानी कीमत (₹, वैकल्पिक)",
        "offer_orig_price_ph": "जैसे: 1499",
        "offer_sale_price_label": "ऑफर कीमत (₹, वैकल्पिक)",
        "offer_sale_price_ph": "जैसे: 999",
        "offer_valid_from_label": "कब से शुरू (Start Date, वैकल्पिक)",
        "offer_valid_label": "कब तक वैध (End Date, वैकल्पिक)",
        "offer_validity_title": "वैधता",
        "offer_range_both": "{start} से {end} तक",
        "offer_range_from": "{start} से आगे",
        "offer_range_until": "{end} तक",
        "offer_range_open": "कोई आख़िरी तारीख़ तय नहीं",
        "offer_desc_label": "ऑफर की डिटेल / शर्तें (वैकल्पिक)",
        "offer_desc_ph": "जैसे: चुनिंदा ब्रांड पर, साइज़ M से XL, केवल दुकान पर उपलब्ध।",
        "offer_photo_label": "ऑफर बैनर / फ़ोटो (वैकल्पिक, max 5MB)",
        "offer_remove_photo": "मौजूदा फ़ोटो हटाएं",
        "btn_post_offer": "ऑफर जोड़ें",
        "btn_save_offer_changes": "बदलाव सेव करें",
        "btn_cancel": "रद्द करें",
        "offer_filter_search": "सर्च (ऑफर, दुकान, एरिया, पता)",
        "offer_filter_search_ph": "जैसे: Jeans, 20% OFF, Main Bazar...",
        "offer_filter_shop": "दुकान",
        "offer_filter_all_shops": "सभी दुकानें",
        "offer_filter_area": "एरिया / शहर",
        "offer_filter_all_areas": "सभी एरिया",
        "offer_filter_status": "स्टेटस",
        "offer_status_active": "अभी चालू",
        "offer_status_upcoming": "सिर्फ आने वाले",
        "offer_status_all": "सभी (चालू, आने वाले व एक्सपायर्ड)",
        "offer_status_expired": "सिर्फ एक्सपायर्ड",
        "offer_status_paused": "रोके गए (मेरे)",
        "offer_btn_filter": "फ़िल्टर करें",
        "offer_btn_reset": "रीसेट",
        "offer_badge_active": "चालू",
        "offer_badge_upcoming": "आने वाला",
        "offer_badge_ends_today": "आज आखिरी दिन",
        "offer_badge_expired": "एक्सपायर्ड",
        "offer_badge_paused": "रोका हुआ (Paused)",
        "offer_save_txt": "₹{saved} बचत ({pct}% OFF)",
        "offer_address_txt": "पता",
        "offer_btn_call": "कॉल करें",
        "offer_btn_directions": "रास्ता / दूरी",
        "offer_btn_view_shop": "दुकान देखें",
        "offer_btn_shop_offers": "इस दुकान के ऑफर",
        "offer_owner_controls": "ओनर कंट्रोल (सिर्फ आप एडिट/डिलीट कर सकते हैं)",
        "offer_btn_edit": "एडिट",
        "offer_btn_pause": "रोकें (Pause)",
        "offer_btn_activate": "चालू करें",
        "btn_remove_offer": "डिलीट",
        "offer_confirm_delete": "क्या आप यह ऑफर हमेशा के लिए डिलीट करना चाहते हैं? इसे सिर्फ़ दुकान का मालिक ही हटा सकता है।",
        "offer_stat_total": "कुल",
        "offer_stat_active": "चालू",
        "offer_stat_upcoming": "आने वाले",
        "offer_stat_paused": "रोके गए",
        "offer_stat_expired": "एक्सपायर्ड",
        "no_offers": "अभी इस फ़िल्टर से कोई ऑफर नहीं मिला।",
        "no_my_offers": "आपने अभी तक कोई ऑफर नहीं डाला है। ऊपर दिए फ़ॉर्म से पहला ऑफर जोड़ें।",
        "offer_count_label": "ऑफर",
        "flash_offer_added": "ऑफर सफलतापूर्वक जुड़ गया!",
        "flash_offer_updated": "ऑफर अपडेट हो गया!",
        "flash_offer_removed": "ऑफर डिलीट कर दिया गया।",
        "flash_offer_paused": "ऑफर रोक दिया गया है (कस्टमर को नहीं दिखेगा)।",
        "flash_offer_activated": "ऑफर अपनी तारीख़ के हिसाब से चालू कर दिया गया है।",
        "flash_offer_invalid": "ऑफर का नाम, डिस्काउंट लेबल और दुकान का नाम ज़रूरी है।",
        "flash_offer_address_req": "कृपया इस ऑफर के लिए दुकान का एरिया और पूरा पता डालें।",
        "flash_offer_price_invalid": "कीमत के लिए सही नंबर डालें (नेगेटिव नहीं)।",
        "flash_offer_date_invalid": "शुरू होने और आख़िरी तारीख़ सही चुनें।",
        "flash_offer_date_order": "आख़िरी तारीख़ (Valid Until), शुरू होने की तारीख़ (Valid From) से पहले नहीं हो सकती।",
        "flash_offer_photo_invalid": "फ़ोटो केवल PNG, JPG, JPEG या WEBP में अपलोड करें।",
        "flash_login_first": "कृपया पहले दुकानदार लॉगिन करें।",
        "flash_offer_not_found": "यह ऑफर नहीं मिला।",
        "flash_owner_only_delete": "अनुमति नहीं है: सिर्फ़ वही दुकानदार इस ऑफर को डिलीट कर सकता है जिसने इसे डाला है।",
        "flash_owner_only_edit": "अनुमति नहीं है: सिर्फ़ वही दुकानदार इस ऑफर को बदल सकता है जिसने इसे डाला है।",
    },
    "pa": {
        "nav_offers": "ਆਫ਼ਰ",
        "nav_my_offers": "ਮੇਰੇ ਆਫ਼ਰ",
        "title_offers": "ਦੁਕਾਨਾਂ ਦੇ ਆਫ਼ਰ ਅਤੇ ਛੋਟ",
        "title_my_offers": "ਮੇਰੀ ਦੁਕਾਨ ਦੇ ਆਫ਼ਰ ਮੈਨੇਜ ਕਰੋ",
        "title_edit_offer": "ਆਫ਼ਰ ਐਡਿਟ ਕਰੋ",
        "offers_heading": "ਚੱਲ ਰਹੇ ਆਫ਼ਰ ਅਤੇ ਛੋਟ",
        "offers_subtitle": "ਨੇੜਲੀਆਂ ਕੱਪੜਿਆਂ ਦੀਆਂ ਦੁਕਾਨਾਂ ਵੱਲੋਂ ਪਾਏ ਆਫ਼ਰ — ਪੂਰੇ ਦੁਕਾਨ ਨਾਮ, ਪਤੇ ਅਤੇ ਵੈਧਤਾ ਮਿਤੀਆਂ ਸਮੇਤ।",
        "offers_shop_heading": "{shop_name} ਦੇ ਆਫ਼ਰ",
        "offers_shop_subtitle": "ਇਸ ਦੁਕਾਨ ਦੇ ਮਾਲਕ ਵੱਲੋਂ ਪਾਏ ਆਫ਼ਰ ਅਤੇ ਛੋਟ।",
        "my_offers_heading": "ਆਫ਼ਰ ਮੈਨੇਜ ਕਰੋ — {shop_name}",
        "my_offers_subtitle": "ਇੱਥੋਂ ਆਪਣੀ ਦੁਕਾਨ ਦੇ ਆਫ਼ਰ ਜੋੜੋ, ਐਡਿਟ ਕਰੋ, ਰੋਕੋ ਜਾਂ ਮਿਟਾਓ। ਸਿਰਫ਼ ਤੁਸੀਂ (ਮਾਲਕ) ਹੀ ਇਹਨਾਂ ਨੂੰ ਬਦਲ ਜਾਂ ਮਿਟਾ ਸਕਦੇ ਹੋ।",
        "offer_btn_my_offers": "ਮੇਰੇ ਆਫ਼ਰ ਮੈਨੇਜ ਕਰੋ",
        "offer_btn_login_post": "ਆਫ਼ਰ ਪਾਉਣ ਲਈ ਲਾਗਇਨ ਕਰੋ",
        "offer_btn_all_offers": "ਸਾਰੀਆਂ ਦੁਕਾਨਾਂ ਦੇ ਆਫ਼ਰ",
        "offer_btn_back_dashboard": "ਡੈਸ਼ਬੋਰਡ 'ਤੇ ਵਾਪਸ",
        "add_offer_heading": "ਆਪਣੀ ਦੁਕਾਨ ਦਾ ਨਵਾਂ ਆਫ਼ਰ ਪਾਓ",
        "edit_offer_heading": "ਆਫ਼ਰ ਦੀ ਜਾਣਕਾਰੀ ਐਡਿਟ ਕਰੋ",
        "offer_shop_name_label": "ਦੁਕਾਨ ਦਾ ਨਾਮ *",
        "offer_shop_name_ph": "ਤੁਹਾਡੀ ਦੁਕਾਨ ਦਾ ਨਾਮ",
        "offer_area_label": "ਇਲਾਕਾ / ਮਾਰਕੀਟ / ਸ਼ਹਿਰ *",
        "offer_area_ph": "ਜਿਵੇਂ: Main Bazar, Dera Bassi",
        "offer_address_label": "ਦੁਕਾਨ ਦਾ ਪੂਰਾ ਪਤਾ / ਲੋਕੇਸ਼ਨ *",
        "offer_address_ph": "ਦੁਕਾਨ ਨੰਬਰ, ਗਲੀ, ਲੈਂਡਮਾਰਕ, ਸ਼ਹਿਰ...",
        "offer_title_label": "ਆਫ਼ਰ ਦਾ ਨਾਮ *",
        "offer_title_placeholder": "ਜਿਵੇਂ: ਜੀਨਸ 'ਤੇ ਫਲੈਟ 20% ਛੋਟ",
        "offer_badge_label": "ਛੋਟ ਲੇਬਲ *",
        "offer_badge_placeholder": "ਜਿਵੇਂ: 20% OFF / Buy 1 Get 1",
        "offer_cat_all_store": "ਪੂਰੀ ਦੁਕਾਨ / ਸਾਰੇ ਕੱਪੜੇ",
        "offer_orig_price_label": "ਪੁਰਾਣੀ ਕੀਮਤ (₹, ਵਿਕਲਪਿਕ)",
        "offer_orig_price_ph": "ਜਿਵੇਂ: 1499",
        "offer_sale_price_label": "ਆਫ਼ਰ ਕੀਮਤ (₹, ਵਿਕਲਪਿਕ)",
        "offer_sale_price_ph": "ਜਿਵੇਂ: 999",
        "offer_valid_from_label": "ਕਦੋਂ ਤੋਂ ਸ਼ੁਰੂ (Start Date, ਵਿਕਲਪਿਕ)",
        "offer_valid_label": "ਕਦੋਂ ਤੱਕ ਵੈਧ (End Date, ਵਿਕਲਪਿਕ)",
        "offer_validity_title": "ਵੈਧਤਾ",
        "offer_range_both": "{start} ਤੋਂ {end} ਤੱਕ",
        "offer_range_from": "{start} ਤੋਂ ਅੱਗੇ",
        "offer_range_until": "{end} ਤੱਕ",
        "offer_range_open": "ਕੋਈ ਆਖ਼ਰੀ ਮਿਤੀ ਤੈਅ ਨਹੀਂ",
        "offer_desc_label": "ਆਫ਼ਰ ਵੇਰਵੇ / ਸ਼ਰਤਾਂ (ਵਿਕਲਪਿਕ)",
        "offer_desc_ph": "ਜਿਵੇਂ: ਚੁਣੇ ਹੋਏ ਬ੍ਰਾਂਡਾਂ 'ਤੇ, ਸਾਈਜ਼ M ਤੋਂ XL, ਸਿਰਫ਼ ਦੁਕਾਨ 'ਤੇ।",
        "offer_photo_label": "ਆਫ਼ਰ ਬੈਨਰ / ਫੋਟੋ (ਵਿਕਲਪਿਕ, ਵੱਧ ਤੋਂ ਵੱਧ 5MB)",
        "offer_remove_photo": "ਮੌਜੂਦਾ ਫੋਟੋ ਹਟਾਓ",
        "btn_post_offer": "ਆਫ਼ਰ ਜੋੜੋ",
        "btn_save_offer_changes": "ਬਦਲਾਅ ਸੇਵ ਕਰੋ",
        "btn_cancel": "ਰੱਦ ਕਰੋ",
        "offer_filter_search": "ਖੋਜੋ (ਆਫ਼ਰ, ਦੁਕਾਨ, ਇਲਾਕਾ, ਪਤਾ)",
        "offer_filter_search_ph": "ਜਿਵੇਂ: Jeans, 20% OFF, Main Bazar...",
        "offer_filter_shop": "ਦੁਕਾਨ",
        "offer_filter_all_shops": "ਸਾਰੀਆਂ ਦੁਕਾਨਾਂ",
        "offer_filter_area": "ਇਲਾਕਾ / ਸ਼ਹਿਰ",
        "offer_filter_all_areas": "ਸਾਰੇ ਇਲਾਕੇ",
        "offer_filter_status": "ਸਟੇਟਸ",
        "offer_status_active": "ਹੁਣ ਚਾਲੂ",
        "offer_status_upcoming": "ਸਿਰਫ਼ ਆਉਣ ਵਾਲੇ",
        "offer_status_all": "ਸਾਰੇ (ਚਾਲੂ, ਆਉਣ ਵਾਲੇ ਤੇ ਮਿਆਦ ਪੁੱਗੇ)",
        "offer_status_expired": "ਸਿਰਫ਼ ਮਿਆਦ ਪੁੱਗੇ",
        "offer_status_paused": "ਰੋਕੇ ਹੋਏ (ਮੇਰੇ)",
        "offer_btn_filter": "ਫ਼ਿਲਟਰ ਕਰੋ",
        "offer_btn_reset": "ਰੀਸੈੱਟ",
        "offer_badge_active": "ਚਾਲੂ",
        "offer_badge_upcoming": "ਆਉਣ ਵਾਲਾ",
        "offer_badge_ends_today": "ਅੱਜ ਆਖਰੀ ਦਿਨ",
        "offer_badge_expired": "ਮਿਆਦ ਪੁੱਗੀ",
        "offer_badge_paused": "ਰੋਕਿਆ ਹੋਇਆ (Paused)",
        "offer_save_txt": "₹{saved} ਬਚਤ ({pct}% OFF)",
        "offer_address_txt": "ਪਤਾ",
        "offer_btn_call": "ਕਾਲ ਕਰੋ",
        "offer_btn_directions": "ਰਸਤਾ / ਦੂਰੀ",
        "offer_btn_view_shop": "ਦੁਕਾਨ ਦੇਖੋ",
        "offer_btn_shop_offers": "ਇਸ ਦੁਕਾਨ ਦੇ ਆਫ਼ਰ",
        "offer_owner_controls": "ਓਨਰ ਕੰਟਰੋਲ (ਸਿਰਫ਼ ਤੁਸੀਂ ਐਡਿਟ/ਮਿਟਾ ਸਕਦੇ ਹੋ)",
        "offer_btn_edit": "ਐਡਿਟ",
        "offer_btn_pause": "ਰੋਕੋ (Pause)",
        "offer_btn_activate": "ਚਾਲੂ ਕਰੋ",
        "btn_remove_offer": "ਮਿਟਾਓ",
        "offer_confirm_delete": "ਕੀ ਤੁਸੀਂ ਇਹ ਆਫ਼ਰ ਹਮੇਸ਼ਾ ਲਈ ਮਿਟਾਉਣਾ ਚਾਹੁੰਦੇ ਹੋ? ਸਿਰਫ਼ ਦੁਕਾਨ ਦਾ ਮਾਲਕ ਹੀ ਅਜਿਹਾ ਕਰ ਸਕਦਾ ਹੈ।",
        "offer_stat_total": "ਕੁੱਲ",
        "offer_stat_active": "ਚਾਲੂ",
        "offer_stat_upcoming": "ਆਉਣ ਵਾਲੇ",
        "offer_stat_paused": "ਰੋਕੇ ਹੋਏ",
        "offer_stat_expired": "ਮਿਆਦ ਪੁੱਗੇ",
        "no_offers": "ਇਸ ਫ਼ਿਲਟਰ ਨਾਲ ਹਾਲੇ ਕੋਈ ਆਫ਼ਰ ਨਹੀਂ ਮਿਲਿਆ।",
        "no_my_offers": "ਤੁਸੀਂ ਹਾਲੇ ਕੋਈ ਆਫ਼ਰ ਨਹੀਂ ਪਾਇਆ। ਉੱਪਰ ਦਿੱਤੇ ਫ਼ਾਰਮ ਰਾਹੀਂ ਪਹਿਲਾ ਆਫ਼ਰ ਜੋੜੋ।",
        "offer_count_label": "ਆਫ਼ਰ",
        "flash_offer_added": "ਆਫ਼ਰ ਸਫਲਤਾਪੂਰਵਕ ਜੁੜ ਗਿਆ!",
        "flash_offer_updated": "ਆਫ਼ਰ ਅੱਪਡੇਟ ਹੋ ਗਿਆ!",
        "flash_offer_removed": "ਆਫ਼ਰ ਮਿਟਾ ਦਿੱਤਾ ਗਿਆ।",
        "flash_offer_paused": "ਆਫ਼ਰ ਰੋਕ ਦਿੱਤਾ ਗਿਆ ਹੈ (ਗਾਹਕਾਂ ਨੂੰ ਨਹੀਂ ਦਿਖੇਗਾ)।",
        "flash_offer_activated": "ਆਫ਼ਰ ਆਪਣੀ ਮਿਤੀ ਅਨੁਸਾਰ ਚਾਲੂ ਕਰ ਦਿੱਤਾ ਗਿਆ ਹੈ।",
        "flash_offer_invalid": "ਆਫ਼ਰ ਦਾ ਨਾਮ, ਛੋਟ ਲੇਬਲ ਅਤੇ ਦੁਕਾਨ ਦਾ ਨਾਮ ਜ਼ਰੂਰੀ ਹੈ।",
        "flash_offer_address_req": "ਕਿਰਪਾ ਕਰਕੇ ਇਸ ਆਫ਼ਰ ਲਈ ਦੁਕਾਨ ਦਾ ਇਲਾਕਾ ਅਤੇ ਪੂਰਾ ਪਤਾ ਪਾਓ।",
        "flash_offer_price_invalid": "ਕੀਮਤ ਲਈ ਸਹੀ ਨੰਬਰ ਪਾਓ।",
        "flash_offer_date_invalid": "ਸ਼ੁਰੂ ਅਤੇ ਆਖ਼ਰੀ ਮਿਤੀ ਸਹੀ ਚੁਣੋ।",
        "flash_offer_date_order": "ਆਖ਼ਰੀ ਮਿਤੀ (Valid Until), ਸ਼ੁਰੂ ਹੋਣ ਵਾਲੀ ਮਿਤੀ (Valid From) ਤੋਂ ਪਹਿਲਾਂ ਨਹੀਂ ਹੋ ਸਕਦੀ।",
        "flash_offer_photo_invalid": "ਫੋਟੋ ਸਿਰਫ਼ PNG, JPG, JPEG ਜਾਂ WEBP ਵਿੱਚ ਅੱਪਲੋਡ ਕਰੋ।",
        "flash_login_first": "ਕਿਰਪਾ ਕਰਕੇ ਪਹਿਲਾਂ ਦੁਕਾਨਦਾਰ ਲਾਗਇਨ ਕਰੋ।",
        "flash_offer_not_found": "ਇਹ ਆਫ਼ਰ ਨਹੀਂ ਮਿਲਿਆ।",
        "flash_owner_only_delete": "ਇਜਾਜ਼ਤ ਨਹੀਂ ਹੈ: ਸਿਰਫ਼ ਉਹੀ ਦੁਕਾਨਦਾਰ ਇਸ ਆਫ਼ਰ ਨੂੰ ਮਿਟਾ ਸਕਦਾ ਹੈ ਜਿਸ ਨੇ ਇਸ ਨੂੰ ਪਾਇਆ ਹੈ।",
        "flash_owner_only_edit": "ਇਜਾਜ਼ਤ ਨਹੀਂ ਹੈ: ਸਿਰਫ਼ ਉਹੀ ਦੁਕਾਨਦਾਰ ਇਸ ਆਫ਼ਰ ਨੂੰ ਬਦਲ ਸਕਦਾ ਹੈ ਜਿਸ ਨੇ ਇਸ ਨੂੰ ਪਾਇਆ ਹੈ।",
    },
})

register_nav_item("nav_offers", "offers.list_offers", role="all", order=30)
register_nav_item("nav_my_offers", "offers.my_offers", role="owner", order=82)


# ---------- Helper Utilities ----------

def _normalize_name(text):
    return re.sub(r"[^a-z0-9]+", " ", (text or "").lower()).strip()


def _table_exists(db, table_name):
    return db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
        (table_name,),
    ).fetchone() is not None


def _allowed_file(filename):
    return "." in filename and filename.rsplit(".", 1)[1].lower() in config.ALLOWED_EXTENSIONS


def _remove_image_file(filename):
    if not filename:
        return
    safe_name = os.path.basename(filename)
    path = os.path.join(config.UPLOAD_FOLDER, safe_name)
    try:
        if os.path.exists(path):
            os.remove(path)
    except OSError:
        pass


def _parse_optional_price(raw_val):
    text = (raw_val or "").strip().replace(",", "")
    if not text:
        return None, True
    try:
        val = float(text)
        if not math.isfinite(val) or val < 0:
            return None, False
        return round(val, 2), True
    except ValueError:
        return None, False


def _format_price(val):
    if val is None:
        return ""
    if val == int(val):
        return f"{int(val):,}"
    return f"{val:,.2f}"


def _valid_date_str(raw_val):
    text = (raw_val or "").strip()
    if not text:
        return "", True
    try:
        date.fromisoformat(text)
        return text, True
    except ValueError:
        return "", False


def _fmt_display_date(iso_str):
    text = (iso_str or "").strip()
    if not text:
        return ""
    try:
        d = date.fromisoformat(text)
        return f"{d.day:02d} {MONTH_NAMES[d.month - 1]} {d.year}"
    except ValueError:
        return text


def _sanitize_tel(phone):
    return re.sub(r"[^0-9+]", "", phone or "")


def _safe_next(raw_next, fallback):
    text = (raw_next or "").strip()
    parsed = urllib.parse.urlparse(text)
    if not text or parsed.scheme or parsed.netloc or not text.startswith("/") or text.startswith("//"):
        return fallback
    return text


def _build_directions_url(shop_name, address, area, lat=None, lng=None, custom_addr=False):
    if not custom_addr and lat is not None and lng is not None:
        dest = f"{lat},{lng}"
    else:
        dest = ", ".join(p.strip() for p in (shop_name, address, area) if p and p.strip())
    if not dest:
        return ""
    return "https://www.google.com/maps/dir/?" + urllib.parse.urlencode({
        "api": "1",
        "destination": dest,
        "travelmode": "driving",
    })


def _get_owner_shop_defaults(db, shop_id):
    row = db.execute("SELECT * FROM shops WHERE id = ?", (shop_id,)).fetchone()
    if not row:
        return None
    shop = dict(row)
    area = (shop.get("city_area") or "").strip()
    addr = (shop.get("address") or "").strip()

    if (not area or not addr) and _table_exists(db, "directory_shops"):
        norm = _normalize_name(shop.get("shop_name", ""))
        for d in db.execute("SELECT shop_name, area_city, address FROM directory_shops").fetchall():
            if _normalize_name(d["shop_name"]) == norm:
                if not area and d["area_city"]:
                    area = d["area_city"].strip()
                if not addr and d["address"]:
                    addr = d["address"].strip()
                break

    return {
        "shop_name_display": (shop.get("shop_name") or "").strip(),
        "area_city": area,
        "full_address": addr,
        "title": "",
        "discount_text": "",
        "category": "All Store",
        "original_price": "",
        "offer_price": "",
        "valid_from": date.today().isoformat(),
        "valid_until": "",
        "description": "",
        "image_filename": "",
    }


def _enrich_offer(row, today_str):
    o = dict(row)
    o["display_shop_name"] = (o.get("shop_name_display") or "").strip() or (o.get("reg_shop_name") or "Shop")
    o["display_area"] = (o.get("area_city") or "").strip() or (o.get("reg_city_area") or "").strip()
    o["display_address"] = (o.get("full_address") or "").strip() or (o.get("reg_address") or "").strip()
    o["phone"] = (o.get("reg_phone") or "").strip()
    o["phone_tel"] = _sanitize_tel(o["phone"])
    o["is_active"] = 1 if (o.get("is_active") is None or int(o["is_active"]) == 1) else 0

    valid_from = (o.get("valid_from") or "").strip()
    valid_until = (o.get("valid_until") or "").strip()
    o["valid_from"] = valid_from
    o["valid_until"] = valid_until
    o["valid_from_fmt"] = _fmt_display_date(valid_from)
    o["valid_until_fmt"] = _fmt_display_date(valid_until)

    o["is_upcoming"] = bool(valid_from and valid_from > today_str)
    o["is_expired"] = bool(valid_until and valid_until < today_str)
    o["ends_today"] = bool(not o["is_upcoming"] and valid_until and valid_until == today_str)
    o["is_live_now"] = bool(o["is_active"] == 1 and not o["is_upcoming"] and not o["is_expired"])

    if o["valid_from_fmt"] and o["valid_until_fmt"]:
        o["date_range_text"] = tr("offer_range_both", start=o["valid_from_fmt"], end=o["valid_until_fmt"])
    elif o["valid_from_fmt"]:
        o["date_range_text"] = tr("offer_range_from", start=o["valid_from_fmt"])
    elif o["valid_until_fmt"]:
        o["date_range_text"] = tr("offer_range_until", end=o["valid_until_fmt"])
    else:
        o["date_range_text"] = tr("offer_range_open")

    orig = o.get("original_price")
    sale = o.get("offer_price")
    o["orig_price_fmt"] = _format_price(orig)
    o["sale_price_fmt"] = _format_price(sale)
    o["savings_text"] = ""
    if orig is not None and sale is not None and orig > sale and orig > 0:
        saved = orig - sale
        pct = round((saved / orig) * 100)
        o["savings_text"] = tr("offer_save_txt", saved=_format_price(round(saved, 2)), pct=pct)

    has_custom_addr = bool((o.get("full_address") or "").strip())
    o["directions_url"] = _build_directions_url(
        o["display_shop_name"],
        o["display_address"],
        o["display_area"],
        o.get("reg_lat"),
        o.get("reg_lng"),
        custom_addr=has_custom_addr,
    )
    o["cat_key"] = o.get("category") or "Other"
    return o


def _fetch_enriched_offers(db, shop_id_filter="", area_filter="", cat_filter="", search="", status_mode="active", viewer_shop_id=None):
    today_str = date.today().isoformat()
    rows = db.execute("""
        SELECT o.*,
               s.shop_name AS reg_shop_name,
               s.city_area AS reg_city_area,
               s.address AS reg_address,
               s.phone AS reg_phone,
               s.latitude AS reg_lat,
               s.longitude AS reg_lng
        FROM offers o
        JOIN shops s ON o.shop_id = s.id
        ORDER BY o.id DESC
    """).fetchall()

    all_offers = [_enrich_offer(r, today_str) for r in rows]
    areas = sorted({o["display_area"] for o in all_offers if o["display_area"]})

    q = (search or "").strip().lower()
    af = (area_filter or "").strip().lower()
    filtered = []

    for o in all_offers:
        is_mine = viewer_shop_id is not None and o["shop_id"] == viewer_shop_id
        if o["is_active"] == 0 and not is_mine:
            continue

        if shop_id_filter and str(o["shop_id"]) != str(shop_id_filter):
            continue
        if af and o["display_area"].lower() != af:
            continue
        if cat_filter and o["cat_key"] != cat_filter:
            continue

        if status_mode == "active":
            if not o["is_live_now"]:
                continue
        elif status_mode == "upcoming":
            if not (o["is_active"] == 1 and o["is_upcoming"]):
                continue
        elif status_mode == "expired":
            if not o["is_expired"]:
                continue
        elif status_mode == "paused":
            if not (o["is_active"] == 0 and is_mine):
                continue

        if q:
            haystack = " ".join([
                o["title"],
                o["discount_text"],
                o["display_shop_name"],
                o["display_area"],
                o["display_address"],
                o.get("description") or "",
                o["cat_key"],
                o["valid_from"],
                o["valid_until"],
                o["valid_from_fmt"],
                o["valid_until_fmt"],
            ]).lower()
            if q not in haystack:
                continue

        filtered.append(o)

    filtered.sort(key=lambda x: (
        0 if x["is_live_now"] else (1 if (x["is_active"] == 1 and x["is_upcoming"]) else (2 if x["is_active"] == 0 else 3)),
        -x["id"],
    ))
    return filtered, areas


# ---------- Reusable CSS & HTML Templates ----------

OFFERS_CSS = """
<style>
  .offer-card {
    background: #fff;
    border: 1px solid #e5e7eb;
    border-radius: 12px;
    overflow: hidden;
    display: flex;
    flex-direction: column;
    box-shadow: 0 1px 3px rgba(0,0,0,0.04);
  }
  .offer-img {
    width: 100%;
    height: 165px;
    object-fit: cover;
    background: #e5e7eb;
  }
  .offer-banner-top {
    background: linear-gradient(135deg, #1e3a8a, #2563eb);
    color: #fff;
    padding: 14px 14px 12px;
    display: flex;
    justify-content: space-between;
    align-items: center;
    gap: 8px;
  }
  .offer-banner-top.upcoming { background: linear-gradient(135deg, #6d28d9, #4f46e5); }
  .offer-banner-top.expired { background: linear-gradient(135deg, #6b7280, #4b5563); }
  .offer-banner-top.paused { background: linear-gradient(135deg, #b45309, #92400e); }
  .offer-discount-pill {
    background: #facc15;
    color: #111827;
    font-weight: 800;
    font-size: 0.92rem;
    padding: 4px 10px;
    border-radius: 999px;
    white-space: nowrap;
  }
  .offer-body {
    padding: 14px;
    flex: 1;
    display: flex;
    flex-direction: column;
    gap: 6px;
  }
  .offer-validity-box {
    background: #eff6ff;
    border: 1px solid #bfdbfe;
    color: #1e3a8a;
    border-radius: 8px;
    padding: 6px 10px;
    font-size: 0.84rem;
    margin: 2px 0;
  }
  .offer-validity-box.upcoming { background: #f5f3ff; border-color: #ddd6fe; color: #5b21b6; }
  .offer-validity-box.expired { background: #fef2f2; border-color: #fecaca; color: #991b1b; }
  .offer-price-row {
    display: flex;
    align-items: baseline;
    gap: 8px;
    flex-wrap: wrap;
    margin: 2px 0;
  }
  .offer-orig {
    text-decoration: line-through;
    color: #6b7280;
    font-size: 0.92rem;
  }
  .offer-sale {
    color: #15803d;
    font-size: 1.18rem;
    font-weight: 800;
  }
  .offer-owner-bar {
    margin-top: 8px;
    border-top: 1px dashed #cbd5e1;
    background: #f8fafc;
    margin-left: -14px;
    margin-right: -14px;
    margin-bottom: -14px;
    padding: 10px 14px 12px;
  }
  .offer-owner-label {
    font-size: 0.76rem;
    font-weight: 700;
    color: #475569;
    margin-bottom: 6px;
  }
  .offer-stats {
    display: grid;
    grid-template-columns: repeat(5, 1fr);
    gap: 8px;
    margin-bottom: 16px;
  }
  @media (max-width: 680px) {
    .offer-stats { grid-template-columns: repeat(2, 1fr); }
  }
</style>
"""

OFFER_FORM_PARTIAL = """
<div class="card">
  <h3 style="margin-bottom:12px;">{% if editing_offer %}✏️ {{ t['edit_offer_heading'] }}{% else %}➕ {{ t['add_offer_heading'] }}{% endif %}</h3>
  <form method="post" action="{{ form_action }}" enctype="multipart/form-data">
    <input type="hidden" name="next" value="{{ form_next }}">
    <div class="form-grid">
      <div>
        <label>{{ t['offer_shop_name_label'] }}</label>
        <input type="text" name="shop_name_display" required value="{{ form_values['shop_name_display'] }}" placeholder="{{ t['offer_shop_name_ph'] }}">
      </div>
      <div>
        <label>{{ t['offer_area_label'] }}</label>
        <input type="text" name="area_city" required value="{{ form_values['area_city'] }}" placeholder="{{ t['offer_area_ph'] }}">
      </div>
    </div>
    <div style="margin-bottom:12px;">
      <label>{{ t['offer_address_label'] }}</label>
      <input type="text" name="full_address" required value="{{ form_values['full_address'] }}" placeholder="{{ t['offer_address_ph'] }}">
    </div>
    <div class="form-grid">
      <div>
        <label>{{ t['offer_title_label'] }}</label>
        <input type="text" name="title" required value="{{ form_values['title'] }}" placeholder="{{ t['offer_title_placeholder'] }}">
      </div>
      <div>
        <label>{{ t['offer_badge_label'] }}</label>
        <input type="text" name="discount_text" required value="{{ form_values['discount_text'] }}" placeholder="{{ t['offer_badge_placeholder'] }}">
      </div>
      <div>
        <label>{{ t['category_label'] }}</label>
        <select name="category">
          {% for c in categories %}
            <option value="{{ c }}" {% if c == form_values['category'] %}selected{% endif %}>
              {% if c == 'All Store' %}{{ t['offer_cat_all_store'] }}{% else %}{{ cat_labels.get(c, c) }}{% endif %}
            </option>
          {% endfor %}
        </select>
      </div>
      <div>
        <label>{{ t['offer_orig_price_label'] }}</label>
        <input type="number" step="0.01" min="0" name="original_price" value="{{ form_values['original_price'] }}" placeholder="{{ t['offer_orig_price_ph'] }}">
      </div>
      <div>
        <label>{{ t['offer_sale_price_label'] }}</label>
        <input type="number" step="0.01" min="0" name="offer_price" value="{{ form_values['offer_price'] }}" placeholder="{{ t['offer_sale_price_ph'] }}">
      </div>
      <div>
        <label>{{ t['offer_valid_from_label'] }}</label>
        <input type="date" id="offerValidFrom" name="valid_from" value="{{ form_values['valid_from'] }}">
      </div>
      <div>
        <label>{{ t['offer_valid_label'] }}</label>
        <input type="date" id="offerValidUntil" name="valid_until" value="{{ form_values['valid_until'] }}">
      </div>
    </div>
    <div style="margin-bottom:12px;">
      <label>{{ t['offer_desc_label'] }}</label>
      <textarea name="description" rows="2" placeholder="{{ t['offer_desc_ph'] }}">{{ form_values['description'] }}</textarea>
    </div>
    <div style="margin-bottom:12px;">
      <label>{{ t['offer_photo_label'] }}</label>
      <input type="file" name="image" accept=".png,.jpg,.jpeg,.webp">
      {% if form_values['image_filename'] %}
        <div style="display:flex; align-items:center; gap:10px; margin-top:8px; flex-wrap:wrap;">
          <img src="/offers/uploads/{{ form_values['image_filename'] }}" alt="Offer" style="width:88px; height:58px; object-fit:cover; border-radius:6px; border:1px solid #e5e7eb;">
          <label style="display:flex; align-items:center; gap:6px; margin:0; cursor:pointer; font-weight:500;">
            <input type="checkbox" name="remove_image" value="1" style="width:auto;">
            {{ t['offer_remove_photo'] }}
          </label>
        </div>
      {% endif %}
    </div>
    <div style="display:flex; gap:8px; flex-wrap:wrap;">
      <button type="submit" class="btn btn-primary">{% if editing_offer %}{{ t['btn_save_offer_changes'] }}{% else %}{{ t['btn_post_offer'] }}{% endif %}</button>
      {% if editing_offer %}
        <a href="{{ form_next }}" class="btn btn-secondary">{{ t['btn_cancel'] }}</a>
      {% endif %}
    </div>
  </form>
</div>
<script>
  (function () {
    const fromInput = document.getElementById("offerValidFrom");
    const untilInput = document.getElementById("offerValidUntil");
    if (!fromInput || !untilInput) return;
    if (fromInput.value) {
      untilInput.min = fromInput.value;
    }
    fromInput.addEventListener("change", () => {
      if (fromInput.value) {
        untilInput.min = fromInput.value;
        if (untilInput.value && untilInput.value < fromInput.value) {
          untilInput.value = fromInput.value;
        }
      } else {
        untilInput.removeAttribute("min");
      }
    });
  })();
</script>
"""

OFFER_CARD_PARTIAL = """
<div class="offer-card">
  {% if o['image_filename'] %}
    <img class="offer-img" src="/offers/uploads/{{ o['image_filename'] }}" alt="{{ o['title'] }}">
  {% endif %}
  <div class="offer-banner-top{% if not o['is_active'] %} paused{% elif o['is_expired'] %} expired{% elif o['is_upcoming'] %} upcoming{% endif %}">
    <span class="offer-discount-pill">🏷️ {{ o['discount_text'] }}</span>
    {% if not o['is_active'] %}
      <span class="badge badge-warn">⏸️ {{ t['offer_badge_paused'] }}</span>
    {% elif o['is_expired'] %}
      <span class="badge badge-no">⌛ {{ t['offer_badge_expired'] }}</span>
    {% elif o['is_upcoming'] %}
      <span class="badge badge-info">⏳ {{ t['offer_badge_upcoming'] }}</span>
    {% elif o['ends_today'] %}
      <span class="badge badge-warn">🔥 {{ t['offer_badge_ends_today'] }}</span>
    {% else %}
      <span class="badge badge-ok">✅ {{ t['offer_badge_active'] }}</span>
    {% endif %}
  </div>

  <div class="offer-body">
    <strong style="font-size:1.05rem;">{{ o['title'] }}</strong>

    <div class="offer-validity-box{% if o['is_expired'] %} expired{% elif o['is_upcoming'] %} upcoming{% endif %}">
      📅 <strong>{{ t['offer_validity_title'] }}:</strong> {{ o['date_range_text'] }}
    </div>

    {% if o['orig_price_fmt'] or o['sale_price_fmt'] %}
      <div class="offer-price-row">
        {% if o['orig_price_fmt'] %}<span class="offer-orig">₹{{ o['orig_price_fmt'] }}</span>{% endif %}
        {% if o['sale_price_fmt'] %}<span class="offer-sale">₹{{ o['sale_price_fmt'] }}</span>{% endif %}
        {% if o['savings_text'] %}<span class="badge badge-ok">{{ o['savings_text'] }}</span>{% endif %}
      </div>
    {% endif %}

    {% if o['description'] %}
      <div class="meta" style="color:#374151;">{{ o['description'] }}</div>
    {% endif %}

    <div class="meta" style="margin-top:4px; padding-top:6px; border-top:1px solid #f3f4f6;">
      🏪 <a href="/shop/{{ o['shop_id'] }}" style="color:#1e3a8a; font-weight:700; text-decoration:none;">{{ o['display_shop_name'] }}</a>
    </div>
    {% if o['display_area'] %}
      <div class="meta">📍 <strong>{{ o['display_area'] }}</strong></div>
    {% endif %}
    {% if o['display_address'] %}
      <div class="meta">{{ t['offer_address_txt'] }}: {{ o['display_address'] }}</div>
    {% endif %}
    <div class="meta">
      👕 {% if o['cat_key'] == 'All Store' %}{{ t['offer_cat_all_store'] }}{% else %}{{ cat_labels.get(o['cat_key'], o['cat_key']) }}{% endif %}
    </div>

    <div class="row-actions" style="margin-top:auto; padding-top:6px;">
      <a href="/shop/{{ o['shop_id'] }}" class="btn btn-primary btn-sm">{{ t['offer_btn_view_shop'] }}</a>
      {% if not active_shop %}
        <a href="{{ url_for('offers.shop_offers', shop_id=o['shop_id']) }}" class="btn btn-secondary btn-sm">🏷️ {{ t['offer_btn_shop_offers'] }}</a>
      {% endif %}
      {% if o['phone_tel'] %}
        <a href="tel:{{ o['phone_tel'] }}" class="btn btn-secondary btn-sm">📞 {{ t['offer_btn_call'] }}</a>
      {% endif %}
      {% if o['directions_url'] %}
        <a href="{{ o['directions_url'] }}" target="_blank" rel="noopener noreferrer" class="btn btn-secondary btn-sm">🧭 {{ t['offer_btn_directions'] }}</a>
      {% endif %}
    </div>

    {% if session.get('shop_id') == o['shop_id'] %}
      <div class="offer-owner-bar">
        <div class="offer-owner-label">🔒 {{ t['offer_owner_controls'] }}</div>
        <div class="row-actions" style="margin-top:0;">
          <a href="{{ url_for('offers.edit_offer', offer_id=o['id'], next=current_return_url) }}" class="btn btn-primary btn-sm">✏️ {{ t['offer_btn_edit'] }}</a>
          <form method="post" action="{{ url_for('offers.toggle_offer', offer_id=o['id']) }}" style="display:inline;">
            <input type="hidden" name="next" value="{{ current_return_url }}">
            {% if o['is_active'] %}
              <button type="submit" class="btn btn-secondary btn-sm">⏸️ {{ t['offer_btn_pause'] }}</button>
            {% else %}
              <button type="submit" class="btn btn-success btn-sm">▶️ {{ t['offer_btn_activate'] }}</button>
            {% endif %}
          </form>
          <form
            method="post"
            action="{{ url_for('offers.delete_offer', offer_id=o['id']) }}"
            style="display:inline;"
            data-confirm="{{ t['offer_confirm_delete'] }}"
            onsubmit="return confirm(this.dataset.confirm);"
          >
            <input type="hidden" name="next" value="{{ current_return_url }}">
            <button type="submit" class="btn btn-danger btn-sm">🗑️ {{ t['btn_remove_offer'] }}</button>
          </form>
        </div>
      </div>
    {% endif %}
  </div>
</div>
"""

OFFERS_LIST_HTML = (
    OFFERS_CSS
    + """
<div class="card">
  <div style="display:flex; justify-content:space-between; align-items:flex-start; flex-wrap:wrap; gap:10px;">
    <div>
      <h2 style="margin-bottom:4px;">🏷️ {{ heading }}</h2>
      <p class="muted">{{ subtitle }}</p>
    </div>
    <div style="display:flex; gap:8px; flex-wrap:wrap;">
      {% if active_shop %}
        <a href="{{ url_for('offers.list_offers') }}" class="btn btn-secondary btn-sm">← {{ t['offer_btn_all_offers'] }}</a>
        <a href="/shop/{{ active_shop['id'] }}" class="btn btn-secondary btn-sm">🏪 {{ t['offer_btn_view_shop'] }}</a>
      {% endif %}
      {% if session.get('shop_id') %}
        <a href="{{ url_for('offers.my_offers') }}" class="btn btn-primary btn-sm">⚙️ {{ t['offer_btn_my_offers'] }}</a>
      {% else %}
        <a href="/login" class="btn btn-primary btn-sm">🔐 {{ t['offer_btn_login_post'] }}</a>
      {% endif %}
    </div>
  </div>
</div>

{% if show_post_form %}
  __OFFER_FORM_SLOT__
{% endif %}

<div class="card">
  <form method="get" action="{{ filter_action }}">
    <div class="form-grid">
      <div>
        <label>{{ t['offer_filter_search'] }}</label>
        <input type="text" name="q" value="{{ search }}" placeholder="{{ t['offer_filter_search_ph'] }}">
      </div>
      {% if not active_shop %}
        <div>
          <label>{{ t['offer_filter_shop'] }}</label>
          <select name="shop_id">
            <option value="">{{ t['offer_filter_all_shops'] }}</option>
            {% for s in shops %}
              <option value="{{ s['id'] }}" {% if (s['id']|string) == selected_shop %}selected{% endif %}>{{ s['shop_name'] }}</option>
            {% endfor %}
          </select>
        </div>
      {% endif %}
      <div>
        <label>{{ t['offer_filter_area'] }}</label>
        <select name="area">
          <option value="">{{ t['offer_filter_all_areas'] }}</option>
          {% for a in areas %}
            <option value="{{ a }}" {% if a == selected_area %}selected{% endif %}>{{ a }}</option>
          {% endfor %}
        </select>
      </div>
      <div>
        <label>{{ t['category_label'] }}</label>
        <select name="category">
          <option value="">{{ t['all_categories_option'] }}</option>
          {% for c in categories %}
            <option value="{{ c }}" {% if c == selected_category %}selected{% endif %}>
              {% if c == 'All Store' %}{{ t['offer_cat_all_store'] }}{% else %}{{ cat_labels.get(c, c) }}{% endif %}
            </option>
          {% endfor %}
        </select>
      </div>
      <div>
        <label>{{ t['offer_filter_status'] }}</label>
        <select name="status">
          <option value="active" {% if status_mode == 'active' %}selected{% endif %}>{{ t['offer_status_active'] }}</option>
          <option value="upcoming" {% if status_mode == 'upcoming' %}selected{% endif %}>{{ t['offer_status_upcoming'] }}</option>
          <option value="all" {% if status_mode == 'all' %}selected{% endif %}>{{ t['offer_status_all'] }}</option>
          <option value="expired" {% if status_mode == 'expired' %}selected{% endif %}>{{ t['offer_status_expired'] }}</option>
          {% if session.get('shop_id') %}
            <option value="paused" {% if status_mode == 'paused' %}selected{% endif %}>{{ t['offer_status_paused'] }}</option>
          {% endif %}
        </select>
      </div>
    </div>
    <div style="display:flex; gap:8px; flex-wrap:wrap; align-items:center;">
      <button type="submit" class="btn btn-primary btn-sm">{{ t['offer_btn_filter'] }}</button>
      <a href="{{ filter_action }}" class="btn btn-secondary btn-sm">{{ t['offer_btn_reset'] }}</a>
      <span class="meta" style="margin-left:auto;"><strong>{{ offers|length }}</strong> {{ t['offer_count_label'] }}</span>
    </div>
  </form>
</div>

{% if offers %}
  <div class="items-grid">
    {% for o in offers %}
      __OFFER_CARD_SLOT__
    {% endfor %}
  </div>
{% else %}
  <div class="card" style="text-align:center; padding:26px;">
    <p class="muted">{{ t['no_offers'] }}</p>
  </div>
{% endif %}
"""
).replace("__OFFER_FORM_SLOT__", OFFER_FORM_PARTIAL).replace("__OFFER_CARD_SLOT__", OFFER_CARD_PARTIAL)

MY_OFFERS_HTML = (
    OFFERS_CSS
    + """
<div class="card">
  <div style="display:flex; justify-content:space-between; align-items:flex-start; flex-wrap:wrap; gap:10px;">
    <div>
      <h2 style="margin-bottom:4px;">🏷️ {{ heading }}</h2>
      <p class="muted">{{ t['my_offers_subtitle'] }}</p>
    </div>
    <div style="display:flex; gap:8px; flex-wrap:wrap;">
      <a href="/dashboard" class="btn btn-secondary btn-sm">← {{ t['offer_btn_back_dashboard'] }}</a>
      <a href="{{ url_for('offers.shop_offers', shop_id=shop_id) }}" class="btn btn-secondary btn-sm">🏪 {{ t['offer_btn_shop_offers'] }}</a>
      <a href="{{ url_for('offers.list_offers') }}" class="btn btn-secondary btn-sm">🌐 {{ t['offer_btn_all_offers'] }}</a>
    </div>
  </div>
</div>

<div class="offer-stats">
  <div class="stat-box">
    <div class="stat-num">{{ stats['total'] }}</div>
    <div class="meta">{{ t['offer_stat_total'] }}</div>
  </div>
  <div class="stat-box">
    <div class="stat-num" style="color:#16a34a;">{{ stats['active'] }}</div>
    <div class="meta">{{ t['offer_stat_active'] }}</div>
  </div>
  <div class="stat-box">
    <div class="stat-num" style="color:#6d28d9;">{{ stats['upcoming'] }}</div>
    <div class="meta">{{ t['offer_stat_upcoming'] }}</div>
  </div>
  <div class="stat-box">
    <div class="stat-num" style="color:#b45309;">{{ stats['paused'] }}</div>
    <div class="meta">{{ t['offer_stat_paused'] }}</div>
  </div>
  <div class="stat-box">
    <div class="stat-num" style="color:#dc2626;">{{ stats['expired'] }}</div>
    <div class="meta">{{ t['offer_stat_expired'] }}</div>
  </div>
</div>

__OFFER_FORM_SLOT__

{% if offers %}
  <div class="items-grid">
    {% for o in offers %}
      __OFFER_CARD_SLOT__
    {% endfor %}
  </div>
{% else %}
  <div class="card" style="text-align:center; padding:26px;">
    <p class="muted">{{ t['no_my_offers'] }}</p>
  </div>
{% endif %}
"""
).replace("__OFFER_FORM_SLOT__", OFFER_FORM_PARTIAL).replace("__OFFER_CARD_SLOT__", OFFER_CARD_PARTIAL)

EDIT_OFFER_HTML = (
    OFFERS_CSS
    + """
<div class="card">
  <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:10px;">
    <h2>✏️ {{ t['edit_offer_heading'] }}</h2>
    <a href="{{ form_next }}" class="btn btn-secondary btn-sm">← {{ t['btn_cancel'] }}</a>
  </div>
</div>
__OFFER_FORM_SLOT__
"""
).replace("__OFFER_FORM_SLOT__", OFFER_FORM_PARTIAL)


# ---------- Routes ----------

@bp.route("/offers")
def list_offers():
    db = get_db()
    viewer_shop_id = session.get("shop_id")
    search = request.args.get("q", "").strip()
    selected_shop = request.args.get("shop_id", "").strip()
    selected_area = request.args.get("area", "").strip()
    selected_category = request.args.get("category", "").strip()
    status_mode = request.args.get("status", "active").strip()
    if status_mode not in ("active", "upcoming", "all", "expired", "paused"):
        status_mode = "active"
    if status_mode == "paused" and not viewer_shop_id:
        status_mode = "active"

    offers, areas = _fetch_enriched_offers(
        db,
        shop_id_filter=selected_shop,
        area_filter=selected_area,
        cat_filter=selected_category,
        search=search,
        status_mode=status_mode,
        viewer_shop_id=viewer_shop_id,
    )
    shops = [dict(r) for r in db.execute("SELECT id, shop_name FROM shops ORDER BY shop_name").fetchall()]

    show_post_form = False
    form_values = {}
    if viewer_shop_id:
        defaults = _get_owner_shop_defaults(db, viewer_shop_id)
        if defaults:
            show_post_form = True
            form_values = defaults

    current_return_url = request.full_path if request.query_string else request.path
    return render_page(
        OFFERS_LIST_HTML,
        title=tr("title_offers"),
        heading=tr("offers_heading"),
        subtitle=tr("offers_subtitle"),
        active_shop=None,
        filter_action=url_for("offers.list_offers"),
        offers=offers,
        shops=shops,
        areas=areas,
        categories=OFFER_CATEGORIES,
        search=search,
        selected_shop=selected_shop,
        selected_area=selected_area,
        selected_category=selected_category,
        status_mode=status_mode,
        show_post_form=show_post_form,
        editing_offer=False,
        form_action=url_for("offers.add_offer"),
        form_next=current_return_url,
        form_values=form_values,
        current_return_url=current_return_url,
    )


@bp.route("/shop/<int:shop_id>/offers")
def shop_offers(shop_id):
    db = get_db()
    shop_row = db.execute("SELECT id, shop_name, city_area, address, phone FROM shops WHERE id = ?", (shop_id,)).fetchone()
    if not shop_row:
        flash(tr("flash_offer_not_found"), "danger")
        return redirect(url_for("offers.list_offers"))

    active_shop = dict(shop_row)
    viewer_shop_id = session.get("shop_id")
    search = request.args.get("q", "").strip()
    selected_area = request.args.get("area", "").strip()
    selected_category = request.args.get("category", "").strip()
    default_status = "all" if viewer_shop_id == shop_id else "active"
    status_mode = request.args.get("status", default_status).strip()
    if status_mode not in ("active", "upcoming", "all", "expired", "paused"):
        status_mode = default_status
    if status_mode == "paused" and viewer_shop_id != shop_id:
        status_mode = "active"

    offers, areas = _fetch_enriched_offers(
        db,
        shop_id_filter=str(shop_id),
        area_filter=selected_area,
        cat_filter=selected_category,
        search=search,
        status_mode=status_mode,
        viewer_shop_id=viewer_shop_id,
    )

    show_post_form = False
    form_values = {}
    if viewer_shop_id == shop_id:
        defaults = _get_owner_shop_defaults(db, viewer_shop_id)
        if defaults:
            show_post_form = True
            form_values = defaults

    current_return_url = request.full_path if request.query_string else request.path
    return render_page(
        OFFERS_LIST_HTML,
        title=tr("offers_shop_heading", shop_name=active_shop["shop_name"]),
        heading=tr("offers_shop_heading", shop_name=active_shop["shop_name"]),
        subtitle=tr("offers_shop_subtitle"),
        active_shop=active_shop,
        filter_action=url_for("offers.shop_offers", shop_id=shop_id),
        offers=offers,
        shops=[],
        areas=areas,
        categories=OFFER_CATEGORIES,
        search=search,
        selected_shop=str(shop_id),
        selected_area=selected_area,
        selected_category=selected_category,
        status_mode=status_mode,
        show_post_form=show_post_form,
        editing_offer=False,
        form_action=url_for("offers.add_offer"),
        form_next=current_return_url,
        form_values=form_values,
        current_return_url=current_return_url,
    )


@bp.route("/offers/my")
def my_offers():
    shop_id = session.get("shop_id")
    if not shop_id:
        flash(tr("flash_login_first"), "warning")
        return redirect("/login")

    db = get_db()
    defaults = _get_owner_shop_defaults(db, shop_id)
    if not defaults:
        session.pop("shop_id", None)
        flash(tr("flash_login_first"), "warning")
        return redirect("/login")

    offers, _ = _fetch_enriched_offers(
        db,
        shop_id_filter=str(shop_id),
        status_mode="all",
        viewer_shop_id=shop_id,
    )
    stats = {
        "total": len(offers),
        "active": sum(1 for o in offers if o["is_live_now"]),
        "upcoming": sum(1 for o in offers if o["is_active"] == 1 and o["is_upcoming"]),
        "paused": sum(1 for o in offers if o["is_active"] == 0),
        "expired": sum(1 for o in offers if o["is_active"] == 1 and o["is_expired"]),
    }

    current_return_url = url_for("offers.my_offers")
    return render_page(
        MY_OFFERS_HTML,
        title=tr("title_my_offers"),
        heading=tr("my_offers_heading", shop_name=defaults["shop_name_display"]),
        shop_id=shop_id,
        active_shop=None,
        offers=offers,
        stats=stats,
        categories=OFFER_CATEGORIES,
        editing_offer=False,
        form_action=url_for("offers.add_offer"),
        form_next=current_return_url,
        form_values=defaults,
        current_return_url=current_return_url,
    )


@bp.route("/offers/add", methods=["POST"])
def add_offer():
    shop_id = session.get("shop_id")
    if not shop_id:
        flash(tr("flash_login_first"), "warning")
        return redirect("/login")

    next_url = _safe_next(request.form.get("next"), url_for("offers.my_offers"))
    db = get_db()
    defaults = _get_owner_shop_defaults(db, shop_id)
    if not defaults:
        flash(tr("flash_login_first"), "warning")
        return redirect("/login")

    shop_name_display = request.form.get("shop_name_display", "").strip() or defaults["shop_name_display"]
    area_city = request.form.get("area_city", "").strip()
    full_address = request.form.get("full_address", "").strip()
    title = request.form.get("title", "").strip()
    discount_text = request.form.get("discount_text", "").strip()
    category = request.form.get("category", "All Store").strip()
    if category not in OFFER_CATEGORIES:
        category = "Other"
    description = request.form.get("description", "").strip()

    if not title or not discount_text or not shop_name_display:
        flash(tr("flash_offer_invalid"), "danger")
        return redirect(next_url)

    if not area_city or not full_address:
        flash(tr("flash_offer_address_req"), "danger")
        return redirect(next_url)

    orig_price, ok_orig = _parse_optional_price(request.form.get("original_price"))
    sale_price, ok_sale = _parse_optional_price(request.form.get("offer_price"))
    if not ok_orig or not ok_sale:
        flash(tr("flash_offer_price_invalid"), "danger")
        return redirect(next_url)

    valid_from, ok_from = _valid_date_str(request.form.get("valid_from"))
    valid_until, ok_until = _valid_date_str(request.form.get("valid_until"))
    if not ok_from or not ok_until:
        flash(tr("flash_offer_date_invalid"), "danger")
        return redirect(next_url)
    if valid_from and valid_until and valid_until < valid_from:
        flash(tr("flash_offer_date_order"), "danger")
        return redirect(next_url)

    image_filename = ""
    photo = request.files.get("image")
    if photo and photo.filename:
        if _allowed_file(photo.filename):
            ext = photo.filename.rsplit(".", 1)[1].lower()
            image_filename = f"offer_{uuid.uuid4().hex}.{ext}"
            os.makedirs(config.UPLOAD_FOLDER, exist_ok=True)
            photo.save(os.path.join(config.UPLOAD_FOLDER, image_filename))
        else:
            flash(tr("flash_offer_photo_invalid"), "warning")
            return redirect(next_url)

    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    db.execute(
        """INSERT INTO offers
           (shop_id, shop_name_display, area_city, full_address, title, discount_text,
            category, description, original_price, offer_price, valid_from, valid_until,
            image_filename, is_active, created_at, updated_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)""",
        (
            shop_id, shop_name_display, area_city, full_address, title, discount_text,
            category, description, orig_price, sale_price, valid_from, valid_until,
            image_filename, now, now,
        ),
    )
    db.commit()
    flash(tr("flash_offer_added"), "success")
    return redirect(next_url)


@bp.route("/offers/edit/<int:offer_id>", methods=["GET", "POST"])
def edit_offer(offer_id):
    shop_id = session.get("shop_id")
    if not shop_id:
        flash(tr("flash_owner_only_edit"), "danger")
        return redirect("/login")

    db = get_db()
    row = db.execute("SELECT * FROM offers WHERE id = ?", (offer_id,)).fetchone()
    next_url = _safe_next(request.values.get("next"), url_for("offers.my_offers"))

    if not row:
        flash(tr("flash_offer_not_found"), "danger")
        return redirect(next_url)

    if row["shop_id"] != shop_id:
        flash(tr("flash_owner_only_edit"), "danger")
        return redirect(url_for("offers.list_offers"))

    if request.method == "POST":
        defaults = _get_owner_shop_defaults(db, shop_id) or {}
        shop_name_display = request.form.get("shop_name_display", "").strip() or defaults.get("shop_name_display", "")
        area_city = request.form.get("area_city", "").strip()
        full_address = request.form.get("full_address", "").strip()
        title = request.form.get("title", "").strip()
        discount_text = request.form.get("discount_text", "").strip()
        category = request.form.get("category", "All Store").strip()
        if category not in OFFER_CATEGORIES:
            category = "Other"
        description = request.form.get("description", "").strip()

        if not title or not discount_text or not shop_name_display:
            flash(tr("flash_offer_invalid"), "danger")
            return redirect(url_for("offers.edit_offer", offer_id=offer_id, next=next_url))

        if not area_city or not full_address:
            flash(tr("flash_offer_address_req"), "danger")
            return redirect(url_for("offers.edit_offer", offer_id=offer_id, next=next_url))

        orig_price, ok_orig = _parse_optional_price(request.form.get("original_price"))
        sale_price, ok_sale = _parse_optional_price(request.form.get("offer_price"))
        if not ok_orig or not ok_sale:
            flash(tr("flash_offer_price_invalid"), "danger")
            return redirect(url_for("offers.edit_offer", offer_id=offer_id, next=next_url))

        valid_from, ok_from = _valid_date_str(request.form.get("valid_from"))
        valid_until, ok_until = _valid_date_str(request.form.get("valid_until"))
        if not ok_from or not ok_until:
            flash(tr("flash_offer_date_invalid"), "danger")
            return redirect(url_for("offers.edit_offer", offer_id=offer_id, next=next_url))
        if valid_from and valid_until and valid_until < valid_from:
            flash(tr("flash_offer_date_order"), "danger")
            return redirect(url_for("offers.edit_offer", offer_id=offer_id, next=next_url))

        old_img = row["image_filename"] or ""
        image_filename = old_img
        if request.form.get("remove_image") == "1" and old_img:
            _remove_image_file(old_img)
            image_filename = ""

        photo = request.files.get("image")
        if photo and photo.filename:
            if _allowed_file(photo.filename):
                ext = photo.filename.rsplit(".", 1)[1].lower()
                new_filename = f"offer_{uuid.uuid4().hex}.{ext}"
                os.makedirs(config.UPLOAD_FOLDER, exist_ok=True)
                photo.save(os.path.join(config.UPLOAD_FOLDER, new_filename))
                if image_filename:
                    _remove_image_file(image_filename)
                image_filename = new_filename
            else:
                flash(tr("flash_offer_photo_invalid"), "warning")
                return redirect(url_for("offers.edit_offer", offer_id=offer_id, next=next_url))

        db.execute(
            """UPDATE offers
               SET shop_name_display=?, area_city=?, full_address=?, title=?, discount_text=?,
                   category=?, description=?, original_price=?, offer_price=?, valid_from=?, valid_until=?,
                   image_filename=?, updated_at=?
               WHERE id=? AND shop_id=?""",
            (
                shop_name_display, area_city, full_address, title, discount_text,
                category, description, orig_price, sale_price, valid_from, valid_until,
                image_filename, datetime.now().strftime("%Y-%m-%d %H:%M"),
                offer_id, shop_id,
            ),
        )
        db.commit()
        flash(tr("flash_offer_updated"), "success")
        return redirect(next_url)

    defaults = _get_owner_shop_defaults(db, shop_id) or {}
    form_values = {
        "shop_name_display": (row["shop_name_display"] or "").strip() or defaults.get("shop_name_display", ""),
        "area_city": (row["area_city"] or "").strip() or defaults.get("area_city", ""),
        "full_address": (row["full_address"] or "").strip() or defaults.get("full_address", ""),
        "title": row["title"] or "",
        "discount_text": row["discount_text"] or "",
        "category": row["category"] or "All Store",
        "original_price": "" if row["original_price"] is None else row["original_price"],
        "offer_price": "" if row["offer_price"] is None else row["offer_price"],
        "valid_from": (row["valid_from"] or "").strip(),
        "valid_until": (row["valid_until"] or "").strip(),
        "description": row["description"] or "",
        "image_filename": row["image_filename"] or "",
    }
    return render_page(
        EDIT_OFFER_HTML,
        title=tr("title_edit_offer"),
        categories=OFFER_CATEGORIES,
        editing_offer=True,
        form_action=url_for("offers.edit_offer", offer_id=offer_id),
        form_next=next_url,
        form_values=form_values,
    )


@bp.route("/offers/toggle/<int:offer_id>", methods=["POST"])
def toggle_offer(offer_id):
    shop_id = session.get("shop_id")
    next_url = _safe_next(request.form.get("next"), url_for("offers.my_offers"))
    if not shop_id:
        flash(tr("flash_owner_only_edit"), "danger")
        return redirect("/login")

    db = get_db()
    row = db.execute("SELECT id, shop_id, is_active FROM offers WHERE id = ?", (offer_id,)).fetchone()
    if not row:
        flash(tr("flash_offer_not_found"), "danger")
        return redirect(next_url)

    if row["shop_id"] != shop_id:
        flash(tr("flash_owner_only_edit"), "danger")
        return redirect(url_for("offers.list_offers"))

    new_active = 0 if (row["is_active"] is None or int(row["is_active"]) == 1) else 1
    db.execute(
        "UPDATE offers SET is_active = ?, updated_at = ? WHERE id = ? AND shop_id = ?",
        (new_active, datetime.now().strftime("%Y-%m-%d %H:%M"), offer_id, shop_id),
    )
    db.commit()
    flash(tr("flash_offer_activated") if new_active == 1 else tr("flash_offer_paused"), "success")
    return redirect(next_url)


@bp.route("/offers/delete/<int:offer_id>", methods=["POST"])
def delete_offer(offer_id):
    shop_id = session.get("shop_id")
    next_url = _safe_next(request.form.get("next"), url_for("offers.my_offers"))

    if not shop_id:
        flash(tr("flash_owner_only_delete"), "danger")
        return redirect("/login")

    db = get_db()
    row = db.execute("SELECT id, shop_id, image_filename FROM offers WHERE id = ?", (offer_id,)).fetchone()
    if not row:
        flash(tr("flash_offer_not_found"), "danger")
        return redirect(next_url)

    if row["shop_id"] != shop_id:
        flash(tr("flash_owner_only_delete"), "danger")
        return redirect(url_for("offers.list_offers"))

    _remove_image_file(row["image_filename"])
    db.execute("DELETE FROM offers WHERE id = ? AND shop_id = ?", (offer_id, shop_id))
    db.commit()
    flash(tr("flash_offer_removed"), "success")
    return redirect(next_url)


@bp.route("/offers/uploads/<path:filename>")
def uploaded_offer_image(filename):
    return send_from_directory(config.UPLOAD_FOLDER, filename)


@bp.route("/offers/api/list")
def api_list():
    db = get_db()
    viewer_shop_id = session.get("shop_id")
    raw_status = request.args.get("status", "active").strip()
    status_mode = raw_status if raw_status in ("active", "upcoming", "all", "expired") else "active"
    offers, areas = _fetch_enriched_offers(
        db,
        shop_id_filter=request.args.get("shop_id", "").strip(),
        area_filter=request.args.get("area", "").strip(),
        cat_filter=request.args.get("category", "").strip(),
        search=request.args.get("q", "").strip(),
        status_mode=status_mode,
        viewer_shop_id=viewer_shop_id,
    )
    return jsonify({"count": len(offers), "areas": areas, "offers": offers})



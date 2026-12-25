import hmac
import math
import os
import sqlite3
from datetime import datetime

from flask import Blueprint, current_app, flash, redirect, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

import config
from core.db import get_db, register_schema_init
from core.i18n import register_translations, tr
from core.ui import register_nav_item, render_page

bp = Blueprint("approval", __name__)

# Master Approval Password (env var overrides the code default if set in the terminal)
MASTER_APPROVAL_PASSWORD = os.environ.get("SHOP_APPROVAL_PASSWORD", "yuvrajshophouse@12345")

# Maximum unapproved requests kept in queue (prevents random spam filling the DB)
MAX_PENDING_REQUESTS = 100

# Set to False later if you want to hide the "Approvals" link from the top navbar
# (you can still open /approval/admin directly anytime)
SHOW_NAV_LINK = True


# ---------- Safe Separate Database Table ----------

def _init_approval_schema(conn):
    """Creates a separate pending_shops queue so unapproved shops never enter the live shops table."""
    conn.execute("""
        CREATE TABLE IF NOT EXISTS pending_shops (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            shop_name TEXT NOT NULL,
            owner_name TEXT NOT NULL,
            username TEXT NOT NULL,
            password_hash TEXT NOT NULL,
            city_area TEXT DEFAULT '',
            phone TEXT DEFAULT '',
            address TEXT DEFAULT '',
            latitude REAL,
            longitude REAL,
            place_id TEXT DEFAULT '',
            map_source TEXT DEFAULT '',
            status TEXT NOT NULL DEFAULT 'pending',
            admin_note TEXT DEFAULT '',
            created_at TEXT NOT NULL
        )
    """)
    conn.execute("CREATE INDEX IF NOT EXISTS idx_pending_username ON pending_shops (username)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_pending_status ON pending_shops (status)")
    conn.commit()


register_schema_init(_init_approval_schema)


# ---------- Translations (EN default, HI, PA) ----------

register_translations({
    "en": {
        "nav_approvals": "Approvals",
        "title_register": "Register Shop",
        "title_pending": "Approval Pending",
        "title_approval_admin": "Shop Approval Panel",
        "reg_gate_heading": "Register a New Shop",
        "reg_gate_subtitle": "Create your Shop ID and password. New shops remain hidden until approved by the Admin.",
        "reg_gate_notice": "Approval required: Your shop will not appear on the app or allow login until the Admin gives final approval (or enters the Master Approval Password below).",
        "reg_shop_name": "Shop Name *",
        "reg_shop_name_ph": "e.g., Delhi Garments",
        "reg_owner_name": "Owner Name *",
        "reg_owner_ph": "Full name",
        "reg_area": "City / Market Area",
        "reg_area_ph": "e.g., Main Bazar",
        "reg_phone": "Mobile Number",
        "reg_phone_ph": "e.g., 9876543210",
        "reg_username": "Shop Login ID (no spaces) *",
        "reg_username_ph": "e.g., delhi_garments",
        "reg_password": "Shop Password *",
        "reg_password_ph": "At least 4 characters",
        "reg_master_label": "Master Approval Password (Admin Only — optional)",
        "reg_master_ph": "Leave blank to submit for approval",
        "reg_master_help": "Only the app owner knows this password. Enter it to approve immediately; otherwise leave blank to send a request.",
        "reg_map_linked": "Map location linked automatically.",
        "reg_btn_submit": "Submit Shop Registration",
        "reg_already": "Already approved?",
        "reg_login_link": "Login here",
        "pending_heading": "Waiting for Admin Approval",
        "pending_msg": "Your registration request has been saved securely in the pending queue. It is NOT visible on the app yet.",
        "pending_shop_label": "Shop Name:",
        "pending_next": "Once the app owner approves your request using the Master Approval Password, your shop will become visible and you can log in with your Shop ID and password.",
        "pending_btn_home": "Back to Home",
        "pending_btn_shops": "Browse Live Shops",
        "pending_btn_login": "Try Login",
        "adm_login_heading": "Admin Final Approval Login",
        "adm_login_sub": "Enter the Master Approval Password to approve, reject, or permanently delete any shop.",
        "adm_pass_label": "Master Approval Password",
        "adm_pass_ph": "Enter Master Approval Password",
        "adm_btn_unlock": "Unlock Approval Panel",
        "adm_default_warn": "Default testing password is 'admin1234'. Change it using the SHOP_APPROVAL_PASSWORD environment variable before going live.",
        "adm_heading": "Shop Approval & Delete Panel",
        "adm_sub": "Approve pending shops or delete any live, pending, rejected, or directory shop anytime.",
        "adm_search_ph": "Search any shop by name, owner, ID, phone, or area...",
        "adm_btn_lock": "Lock Panel",
        "adm_btn_clear_rej": "Clear All Rejected",
        "adm_confirm_clear_rej": "Delete all rejected shop requests permanently?",
        "adm_stat_pending": "Pending Requests",
        "adm_stat_approved": "Live / Approved Shops",
        "adm_stat_rejected": "Rejected Requests",
        "adm_stat_directory": "Directory Shops",
        "adm_sec_pending": "Pending Requests (Waiting for Your Final Approval)",
        "adm_sec_rejected": "Rejected Requests",
        "adm_sec_approved": "Live / Approved Shops (Delete Anytime)",
        "adm_sec_directory": "Directory Shops (Saved from Maps)",
        "adm_no_pending": "No pending shop requests right now.",
        "adm_no_rejected": "No rejected requests.",
        "adm_no_approved": "No live shops yet.",
        "adm_no_directory": "No directory shops saved yet.",
        "adm_btn_approve": "Approve & Make Live",
        "adm_btn_reject": "Reject",
        "adm_btn_delete": "Delete",
        "adm_btn_delete_shop": "Delete Shop",
        "adm_btn_view_shop": "View Shop",
        "adm_note_ph": "Optional note (e.g., invalid number)",
        "adm_items_offers_meta": "{items} items • {offers} offers",
        "adm_confirm_approve": "Approve this shop and make it live on the app?",
        "adm_confirm_delete": "Delete this request permanently?",
        "adm_confirm_del_live": "PERMANENTLY DELETE '{shop_name}' along with all its items, uploaded photos, offers, and reviews? This cannot be undone.",
        "adm_confirm_del_dir": "Delete directory shop '{shop_name}' from your database?",
        "flash_reg_invalid": "Please fill Shop Name, Owner Name, Login ID, and a password (min 4 characters).",
        "flash_username_taken": "This Login ID is already registered. Please choose another ID.",
        "flash_username_pending": "A request with this Login ID is already waiting for Admin Approval.",
        "flash_wrong_master": "Incorrect Master Approval Password. Shop was NOT approved. Leave that box blank to submit a pending request.",
        "flash_queue_full": "Pending approval queue is full ({max_q}). Ask the Admin to review older requests first.",
        "flash_submitted_pending": "Request submitted! Your shop will go live only after Admin approval.",
        "flash_instant_approved": "Master password verified! Your shop is approved and live now.",
        "flash_still_pending": "Your shop '{shop_name}' is still waiting for Admin Approval. You cannot log in until it is approved.",
        "flash_was_rejected": "Your registration request for '{shop_name}' was rejected by the Admin.",
        "flash_adm_wrong_pass": "Incorrect Master Approval Password.",
        "flash_adm_unlocked": "Shop Approval Panel unlocked.",
        "flash_adm_locked": "Approval Panel locked.",
        "flash_adm_required": "Please enter the Master Approval Password first.",
        "flash_req_not_found": "Request not found.",
        "flash_shop_not_found": "Shop not found.",
        "flash_approved_ok": "Approved! '{shop_name}' is now live and visible across the app.",
        "flash_rejected_ok": "Request for '{shop_name}' marked as rejected.",
        "flash_deleted_ok": "Request deleted from pending queue.",
        "flash_live_deleted_ok": "Shop '{shop_name}' deleted permanently ({photos} photo file(s) removed).",
        "flash_dir_deleted_ok": "Directory shop '{shop_name}' deleted.",
        "flash_cleared_rej": "Removed {count} rejected request(s).",
        "flash_dup_on_approve": "Cannot approve: Login ID '{username}' already exists in live shops.",
    },
    "hi": {
        "nav_approvals": "अप्रूवल",
        "title_register": "नई दुकान रजिस्टर",
        "title_pending": "अप्रूवल पेंडिंग",
        "title_approval_admin": "शॉप अप्रूवल पैनल",
        "reg_gate_heading": "नई दुकान रजिस्टर करें",
        "reg_gate_subtitle": "अपनी शॉप ID और पासवर्ड बनाएं। जब तक Admin अप्रूव न करे, नई दुकान ऐप पर नहीं दिखेगी।",
        "reg_gate_notice": "अप्रूवल ज़रूरी: आपकी दुकान तब तक ऐप पर नहीं दिखेगी और न लॉगिन होगा जब तक Admin फ़ाइनल अप्रूवल न दे (या नीचे Master Approval Password न डाले)।",
        "reg_shop_name": "दुकान का नाम *",
        "reg_shop_name_ph": "जैसे: Delhi Garments",
        "reg_owner_name": "मालिक का नाम *",
        "reg_owner_ph": "पूरा नाम",
        "reg_area": "शहर / मार्केट एरिया",
        "reg_area_ph": "जैसे: Main Bazar",
        "reg_phone": "मोबाइल नंबर",
        "reg_phone_ph": "जैसे: 9876543210",
        "reg_username": "शॉप लॉगिन ID (बिना स्पेस) *",
        "reg_username_ph": "जैसे: delhi_garments",
        "reg_password": "शॉप पासवर्ड *",
        "reg_password_ph": "कम से कम 4 अक्षर",
        "reg_master_label": "Master Approval Password (सिर्फ Admin के लिए — वैकल्पिक)",
        "reg_master_ph": "रिक्वेस्ट भेजने के लिए खाली छोड़ें",
        "reg_master_help": "यह पासवर्ड सिर्फ़ ऐप मालिक को पता है। डालते ही दुकान तुरंत अप्रूव हो जाएगी; वरना खाली छोड़कर अप्रूवल रिक्वेस्ट भेजें।",
        "reg_map_linked": "मैप लोकेशन अपने-आप जुड़ गई है।",
        "reg_btn_submit": "दुकान रजिस्ट्रेशन सबमिट करें",
        "reg_already": "पहले से अप्रूव है?",
        "reg_login_link": "यहाँ लॉगिन करें",
        "pending_heading": "Admin के अप्रूवल का इंतज़ार",
        "pending_msg": "आपकी रजिस्ट्रेशन रिक्वेस्ट पेंडिंग लिस्ट में सुरक्षित सेव हो गई है। अभी यह ऐप पर दिखाई नहीं देगी।",
        "pending_shop_label": "दुकान का नाम:",
        "pending_next": "जैसे ही ऐप मालिक अपना Master Approval Password डालकर आपकी रिक्वेस्ट अप्रूव करेंगे, आपकी दुकान दिखने लगेगी और आप अपनी ID/पासवर्ड से लॉगिन कर सकेंगे।",
        "pending_btn_home": "होम पर वापस",
        "pending_btn_shops": "लाइव दुकानें देखें",
        "pending_btn_login": "लॉगिन चेक करें",
        "adm_login_heading": "Admin फ़ाइनल अप्रूवल लॉगिन",
        "adm_login_sub": "किसी भी दुकान को अप्रूव, रिजेक्ट या डिलीट करने के लिए Master Approval Password डालें।",
        "adm_pass_label": "Master Approval Password",
        "adm_pass_ph": "पासवर्ड डालें",
        "adm_btn_unlock": "अप्रूवल पैनल खोलें",
        "adm_default_warn": "टेस्टिंग का डिफ़ॉल्ट पासवर्ड 'admin1234' है। ऐप लाइव करने से पहले SHOP_APPROVAL_PASSWORD एनवायरनमेंट वेरिएबल से इसे बदल लें।",
        "adm_heading": "शॉप अप्रूवल व डिलीट पैनल",
        "adm_sub": "यहाँ से आप पेंडिंग दुकानें अप्रूव कर सकते हैं और किसी भी लाइव, पेंडिंग, रिजेक्टेड या डायरेक्टरी दुकान को जब चाहें डिलीट कर सकते हैं।",
        "adm_search_ph": "नाम, मालिक, ID, फ़ोन या एरिया से दुकान खोजें...",
        "adm_btn_lock": "पैनल लॉक करें",
        "adm_btn_clear_rej": "सारी रिजेक्टेड हटाएं",
        "adm_confirm_clear_rej": "सभी रिजेक्ट की गई रिक्वेस्ट हमेशा के लिए डिलीट करें?",
        "adm_stat_pending": "पेंडिंग रिक्वेस्ट",
        "adm_stat_approved": "लाइव / अप्रूव्ड दुकानें",
        "adm_stat_rejected": "रिजेक्टेड रिक्वेस्ट",
        "adm_stat_directory": "डायरेक्टरी दुकानें",
        "adm_sec_pending": "पेंडिंग रिक्वेस्ट (आपके फ़ाइनल अप्रूवल के लिए)",
        "adm_sec_rejected": "रिजेक्ट की गई रिक्वेस्ट",
        "adm_sec_approved": "लाइव / अप्रूव्ड दुकानें (जब चाहें डिलीट करें)",
        "adm_sec_directory": "डायरेक्टरी दुकानें (Maps से सेव)",
        "adm_no_pending": "अभी कोई नई पेंडिंग रिक्वेस्ट नहीं है।",
        "adm_no_rejected": "कोई रिजेक्टेड रिक्वेस्ट नहीं है।",
        "adm_no_approved": "अभी कोई लाइव दुकान नहीं है।",
        "adm_no_directory": "अभी कोई डायरेक्टरी दुकान सेव नहीं है।",
        "adm_btn_approve": "अप्रूव और लाइव करें",
        "adm_btn_reject": "रिजेक्ट",
        "adm_btn_delete": "डिलीट",
        "adm_btn_delete_shop": "शॉप डिलीट करें",
        "adm_btn_view_shop": "दुकान देखें",
        "adm_note_ph": "वैकल्पिक नोट (जैसे: गलत नंबर)",
        "adm_items_offers_meta": "{items} कपड़े • {offers} ऑफर",
        "adm_confirm_approve": "इस दुकान को अप्रूव करके ऐप पर लाइव करें?",
        "adm_confirm_delete": "यह रिक्वेस्ट हमेशा के लिए डिलीट करें?",
        "adm_confirm_del_live": "क्या '{shop_name}' को इसके सारे कपड़ों, फ़ोटो, ऑफर और रिव्यू के साथ हमेशा के लिए डिलीट करना चाहते हैं?",
        "adm_confirm_del_dir": "क्या डायरेक्टरी दुकान '{shop_name}' को डेटाबेस से डिलीट करें?",
        "flash_reg_invalid": "दुकान का नाम, मालिक का नाम, लॉगिन ID और कम से कम 4 अक्षरों का पासवर्ड ज़रूरी है।",
        "flash_username_taken": "यह लॉगिन ID पहले से रजिस्टर है। कोई दूसरी ID चुनें।",
        "flash_username_pending": "इस लॉगिन ID से एक रिक्वेस्ट पहले से Admin अप्रूवल के लिए पेंडिंग है।",
        "flash_wrong_master": "Master Approval Password गलत है। दुकान अप्रूव नहीं हुई। रिक्वेस्ट भेजने के लिए वह बॉक्स खाली छोड़ें।",
        "flash_queue_full": "पेंडिंग लिस्ट भर गई है ({max_q})। पहले पुरानी रिक्वेस्ट क्लियर करें।",
        "flash_submitted_pending": "रिक्वेस्ट सबमिट हो गई! Admin के अप्रूव करने के बाद ही आपकी दुकान ऐप पर लाइव होगी।",
        "flash_instant_approved": "Master पासवर्ड सही निकला! आपकी दुकान अप्रूव होकर लाइव हो गई है।",
        "flash_still_pending": "आपकी दुकान '{shop_name}' अभी Admin अप्रूवल के लिए पेंडिंग है। अप्रूव होने के बाद ही लॉगिन होगा।",
        "flash_was_rejected": "'{shop_name}' की रजिस्ट्रेशन रिक्वेस्ट Admin द्वारा रिजेक्ट कर दी गई है।",
        "flash_adm_wrong_pass": "Master Approval Password गलत है।",
        "flash_adm_unlocked": "शॉप अप्रूवल पैनल खुल गया।",
        "flash_adm_locked": "अप्रूवल पैनल लॉक हो गया।",
        "flash_adm_required": "कृपया पहले Master Approval Password डालें।",
        "flash_req_not_found": "यह रिक्वेस्ट नहीं मिली।",
        "flash_shop_not_found": "यह दुकान नहीं मिली।",
        "flash_approved_ok": "अप्रूव हो गया! '{shop_name}' अब पूरे ऐप पर लाइव दिख रही है।",
        "flash_rejected_ok": "'{shop_name}' की रिक्वेस्ट रिजेक्ट कर दी गई।",
        "flash_deleted_ok": "रिक्वेस्ट पेंडिंग लिस्ट से हटा दी गई।",
        "flash_live_deleted_ok": "दुकान '{shop_name}' हमेशा के लिए डिलीट हो गई ({photos} फ़ोटो फ़ाइलें हटाई गईं)।",
        "flash_dir_deleted_ok": "डायरेक्टरी दुकान '{shop_name}' डिलीट हो गई।",
        "flash_cleared_rej": "{count} रिजेक्टेड रिक्वेस्ट हटा दी गईं।",
        "flash_dup_on_approve": "अप्रूव नहीं हो सकता: लॉगिन ID '{username}' पहले से लाइव दुकानों में मौजूद है।",
    },
    "pa": {
        "nav_approvals": "ਮਨਜ਼ੂਰੀ",
        "title_register": "ਨਵੀਂ ਦੁਕਾਨ ਰਜਿਸਟਰ",
        "title_pending": "ਮਨਜ਼ੂਰੀ ਬਾਕੀ",
        "title_approval_admin": "ਸ਼ਾਪ ਮਨਜ਼ੂਰੀ ਪੈਨਲ",
        "reg_gate_heading": "ਨਵੀਂ ਦੁਕਾਨ ਰਜਿਸਟਰ ਕਰੋ",
        "reg_gate_subtitle": "ਆਪਣੀ ਸ਼ਾਪ ID ਤੇ ਪਾਸਵਰਡ ਬਣਾਓ। Admin ਦੀ ਮਨਜ਼ੂਰੀ ਤੋਂ ਬਿਨਾਂ ਦੁਕਾਨ ਐਪ 'ਤੇ ਨਹੀਂ ਦਿਖੇਗੀ।",
        "reg_gate_notice": "ਮਨਜ਼ੂਰੀ ਜ਼ਰੂਰੀ: ਜਦੋਂ ਤੱਕ Admin ਆਖ਼ਰੀ ਮਨਜ਼ੂਰੀ ਨਾ ਦੇਵੇ (ਜਾਂ ਹੇਠਾਂ Master Approval Password ਨਾ ਪਾਵੇ), ਦੁਕਾਨ ਲੁਕੀ ਰਹੇਗੀ ਤੇ ਲਾਗਇਨ ਨਹੀਂ ਹੋਵੇਗਾ।",
        "reg_shop_name": "ਦੁਕਾਨ ਦਾ ਨਾਮ *",
        "reg_shop_name_ph": "ਜਿਵੇਂ: Delhi Garments",
        "reg_owner_name": "ਮਾਲਕ ਦਾ ਨਾਮ *",
        "reg_owner_ph": "ਪੂਰਾ ਨਾਮ",
        "reg_area": "ਸ਼ਹਿਰ / ਮਾਰਕੀਟ",
        "reg_area_ph": "ਜਿਵੇਂ: Main Bazar",
        "reg_phone": "ਮੋਬਾਈਲ ਨੰਬਰ",
        "reg_phone_ph": "ਜਿਵੇਂ: 9876543210",
        "reg_username": "ਸ਼ਾਪ ਲਾਗਇਨ ID *",
        "reg_username_ph": "ਜਿਵੇਂ: delhi_garments",
        "reg_password": "ਸ਼ਾਪ ਪਾਸਵਰਡ *",
        "reg_password_ph": "ਘੱਟੋ-ਘੱਟ 4 ਅੱਖਰ",
        "reg_master_label": "Master Approval Password (ਸਿਰਫ਼ Admin ਲਈ — ਵਿਕਲਪਿਕ)",
        "reg_master_ph": "ਬੇਨਤੀ ਭੇਜਣ ਲਈ ਖਾਲੀ ਛੱਡੋ",
        "reg_master_help": "ਇਹ ਪਾਸਵਰਡ ਸਿਰਫ਼ ਐਪ ਮਾਲਕ ਨੂੰ ਪਤਾ ਹੈ। ਤੁਰੰਤ ਮਨਜ਼ੂਰੀ ਲਈ ਪਾਓ; ਨਹੀਂ ਤਾਂ ਖਾਲੀ ਛੱਡ ਕੇ ਬੇਨਤੀ ਭੇਜੋ।",
        "reg_map_linked": "ਮੈਪ ਲੋਕੇਸ਼ਨ ਜੁੜ ਗਈ।",
        "reg_btn_submit": "ਦੁਕਾਨ ਰਜਿਸਟ੍ਰੇਸ਼ਨ ਭੇਜੋ",
        "reg_already": "ਪਹਿਲਾਂ ਹੀ ਮਨਜ਼ੂਰ ਹੈ?",
        "reg_login_link": "ਇੱਥੇ ਲਾਗਇਨ ਕਰੋ",
        "pending_heading": "Admin ਦੀ ਮਨਜ਼ੂਰੀ ਦੀ ਉਡੀਕ",
        "pending_msg": "ਤੁਹਾਡੀ ਬੇਨਤੀ ਪੈਂਡਿੰਗ ਲਿਸਟ ਵਿੱਚ ਸੇਵ ਹੋ ਗਈ ਹੈ। ਇਹ ਹਾਲੇ ਐਪ 'ਤੇ ਨਹੀਂ ਦਿਖ ਰਹੀ।",
        "pending_shop_label": "ਦੁਕਾਨ ਦਾ ਨਾਮ:",
        "pending_next": "ਜਿਵੇਂ ਹੀ ਐਪ ਮਾਲਕ Master Approval Password ਨਾਲ ਮਨਜ਼ੂਰੀ ਦੇਵੇਗਾ, ਤੁਹਾਡੀ ਦੁਕਾਨ ਲਾਈਵ ਹੋ ਜਾਵੇਗੀ ਤੇ ਤੁਸੀਂ ਲਾਗਇਨ ਕਰ ਸਕੋਗੇ।",
        "pending_btn_home": "ਹੋਮ 'ਤੇ ਵਾਪਸ",
        "pending_btn_shops": "ਲਾਈਵ ਦੁਕਾਨਾਂ ਦੇਖੋ",
        "pending_btn_login": "ਲਾਗਇਨ ਚੈੱਕ ਕਰੋ",
        "adm_login_heading": "Admin ਆਖ਼ਰੀ ਮਨਜ਼ੂਰੀ ਲਾਗਇਨ",
        "adm_login_sub": "ਕਿਸੇ ਵੀ ਦੁਕਾਨ ਨੂੰ ਮਨਜ਼ੂਰ, ਰੱਦ ਜਾਂ ਮਿਟਾਉਣ ਲਈ Master Approval Password ਪਾਓ।",
        "adm_pass_label": "Master Approval Password",
        "adm_pass_ph": "ਪਾਸਵਰਡ ਪਾਓ",
        "adm_btn_unlock": "ਪੈਨਲ ਖੋਲ੍ਹੋ",
        "adm_default_warn": "ਡਿਫਾਲਟ ਟੈਸਟ ਪਾਸਵਰਡ 'admin1234' ਹੈ। ਲਾਈਵ ਕਰਨ ਤੋਂ ਪਹਿਲਾਂ SHOP_APPROVAL_PASSWORD ਨਾਲ ਬਦਲ ਲਓ।",
        "adm_heading": "ਸ਼ਾਪ ਮਨਜ਼ੂਰੀ ਤੇ ਡਿਲੀਟ ਪੈਨਲ",
        "adm_sub": "ਇੱਥੋਂ ਤੁਸੀਂ ਪੈਂਡਿੰਗ ਦੁਕਾਨਾਂ ਮਨਜ਼ੂਰ ਕਰ ਸਕਦੇ ਹੋ ਤੇ ਕਿਸੇ ਵੀ ਲਾਈਵ, ਪੈਂਡਿੰਗ, ਰੱਦ ਜਾਂ ਡਾਇਰੈਕਟਰੀ ਦੁਕਾਨ ਨੂੰ ਜਦੋਂ ਚਾਹੋ ਮਿਟਾ ਸਕਦੇ ਹੋ।",
        "adm_search_ph": "ਨਾਮ, ਮਾਲਕ, ID, ਫ਼ੋਨ ਜਾਂ ਇਲਾਕੇ ਨਾਲ ਖੋਜੋ...",
        "adm_btn_lock": "ਪੈਨਲ ਲਾਕ ਕਰੋ",
        "adm_btn_clear_rej": "ਸਾਰੀਆਂ ਰੱਦ ਕੀਤੀਆਂ ਹਟਾਓ",
        "adm_confirm_clear_rej": "ਸਾਰੀਆਂ ਰੱਦ ਕੀਤੀਆਂ ਬੇਨਤੀਆਂ ਹਮੇਸ਼ਾ ਲਈ ਮਿਟਾਉਣੀਆਂ ਹਨ?",
        "adm_stat_pending": "ਪੈਂਡਿੰਗ",
        "adm_stat_approved": "ਲਾਈਵ / ਮਨਜ਼ੂਰ",
        "adm_stat_rejected": "ਰੱਦ ਕੀਤੀਆਂ",
        "adm_stat_directory": "ਡਾਇਰੈਕਟਰੀ",
        "adm_sec_pending": "ਪੈਂਡਿੰਗ ਬੇਨਤੀਆਂ",
        "adm_sec_rejected": "ਰੱਦ ਕੀਤੀਆਂ ਬੇਨਤੀਆਂ",
        "adm_sec_approved": "ਲਾਈਵ / ਮਨਜ਼ੂਰ ਦੁਕਾਨਾਂ (ਜਦੋਂ ਚਾਹੋ ਮਿਟਾਓ)",
        "adm_sec_directory": "ਡਾਇਰੈਕਟਰੀ ਦੁਕਾਨਾਂ",
        "adm_no_pending": "ਹਾਲੇ ਕੋਈ ਪੈਂਡਿੰਗ ਬੇਨਤੀ ਨਹੀਂ।",
        "adm_no_rejected": "ਕੋਈ ਰੱਦ ਬੇਨਤੀ ਨਹੀਂ।",
        "adm_no_approved": "ਹਾਲੇ ਕੋਈ ਲਾਈਵ ਦੁਕਾਨ ਨਹੀਂ।",
        "adm_no_directory": "ਹਾਲੇ ਕੋਈ ਡਾਇਰੈਕਟਰੀ ਦੁਕਾਨ ਨਹੀਂ।",
        "adm_btn_approve": "ਮਨਜ਼ੂਰ ਤੇ ਲਾਈਵ ਕਰੋ",
        "adm_btn_reject": "ਰੱਦ ਕਰੋ",
        "adm_btn_delete": "ਮਿਟਾਓ",
        "adm_btn_delete_shop": "ਦੁਕਾਨ ਮਿਟਾਓ",
        "adm_btn_view_shop": "ਦੁਕਾਨ ਦੇਖੋ",
        "adm_note_ph": "ਵਿਕਲਪਿਕ ਨੋਟ",
        "adm_items_offers_meta": "{items} ਕੱਪੜੇ • {offers} ਆਫ਼ਰ",
        "adm_confirm_approve": "ਇਸ ਦੁਕਾਨ ਨੂੰ ਮਨਜ਼ੂਰ ਕਰਕੇ ਲਾਈਵ ਕਰਨਾ ਹੈ?",
        "adm_confirm_delete": "ਇਹ ਬੇਨਤੀ ਹਮੇਸ਼ਾ ਲਈ ਮਿਟਾਉਣੀ ਹੈ?",
        "adm_confirm_del_live": "ਕੀ '{shop_name}' ਨੂੰ ਇਸ ਦੇ ਸਾਰੇ ਕੱਪੜਿਆਂ, ਫੋਟੋਆਂ, ਆਫ਼ਰਾਂ ਅਤੇ ਰੀਵਿਊਆਂ ਸਮੇਤ ਹਮੇਸ਼ਾ ਲਈ ਮਿਟਾਉਣਾ ਹੈ?",
        "adm_confirm_del_dir": "ਕੀ ਡਾਇਰੈਕਟਰੀ ਦੁਕਾਨ '{shop_name}' ਨੂੰ ਡਾਟਾਬੇਸ ਤੋਂ ਮਿਟਾਉਣਾ ਹੈ?",
        "flash_reg_invalid": "ਸਾਰੀ ਜ਼ਰੂਰੀ ਜਾਣਕਾਰੀ ਭਰੋ (ਪਾਸਵਰਡ ਘੱਟੋ-ਘੱਟ 4 ਅੱਖਰ)।",
        "flash_username_taken": "ਇਹ ਲਾਗਇਨ ID ਪਹਿਲਾਂ ਹੀ ਮੌਜੂਦ ਹੈ।",
        "flash_username_pending": "ਇਸ ID ਨਾਲ ਇੱਕ ਬੇਨਤੀ ਪਹਿਲਾਂ ਹੀ ਪੈਂਡਿੰਗ ਹੈ।",
        "flash_wrong_master": "Master Approval Password ਗਲਤ ਹੈ। ਬੇਨਤੀ ਭੇਜਣ ਲਈ ਉਹ ਬਾਕਸ ਖਾਲੀ ਛੱਡੋ।",
        "flash_queue_full": "ਪੈਂਡਿੰਗ ਲਿਸਟ ਭਰ ਗਈ ਹੈ ({max_q})।",
        "flash_submitted_pending": "ਬੇਨਤੀ ਭੇਜੀ ਗਈ! Admin ਦੀ ਮਨਜ਼ੂਰੀ ਤੋਂ ਬਾਅਦ ਹੀ ਦੁਕਾਨ ਲਾਈਵ ਹੋਵੇਗੀ।",
        "flash_instant_approved": "Master ਪਾਸਵਰਡ ਸਹੀ! ਤੁਹਾਡੀ ਦੁਕਾਨ ਲਾਈਵ ਹੋ ਗਈ ਹੈ।",
        "flash_still_pending": "ਤੁਹਾਡੀ ਦੁਕਾਨ '{shop_name}' ਹਾਲੇ ਮਨਜ਼ੂਰੀ ਲਈ ਪੈਂਡਿੰਗ ਹੈ।",
        "flash_was_rejected": "'{shop_name}' ਦੀ ਬੇਨਤੀ Admin ਵੱਲੋਂ ਰੱਦ ਕਰ ਦਿੱਤੀ ਗਈ ਹੈ।",
        "flash_adm_wrong_pass": "Master Approval Password ਗਲਤ ਹੈ।",
        "flash_adm_unlocked": "ਮਨਜ਼ੂਰੀ ਪੈਨਲ ਖੁੱਲ੍ਹ ਗਿਆ।",
        "flash_adm_locked": "ਮਨਜ਼ੂਰੀ ਪੈਨਲ ਲਾਕ ਹੋ ਗਿਆ।",
        "flash_adm_required": "ਕਿਰਪਾ ਕਰਕੇ ਪਹਿਲਾਂ Master Approval Password ਪਾਓ।",
        "flash_req_not_found": "ਬੇਨਤੀ ਨਹੀਂ ਮਿਲੀ।",
        "flash_shop_not_found": "ਦੁਕਾਨ ਨਹੀਂ ਮਿਲੀ।",
        "flash_approved_ok": "ਮਨਜ਼ੂਰ! '{shop_name}' ਹੁਣ ਐਪ 'ਤੇ ਲਾਈਵ ਹੈ।",
        "flash_rejected_ok": "'{shop_name}' ਦੀ ਬੇਨਤੀ ਰੱਦ ਕੀਤੀ ਗਈ।",
        "flash_deleted_ok": "ਬੇਨਤੀ ਮਿਟਾ ਦਿੱਤੀ ਗਈ।",
        "flash_live_deleted_ok": "ਦੁਕਾਨ '{shop_name}' ਹਮੇਸ਼ਾ ਲਈ ਮਿਟਾ ਦਿੱਤੀ ਗਈ ({photos} ਫੋਟੋ ਫ਼ਾਈਲਾਂ ਹਟਾਈਆਂ ਗਈਆਂ)।",
        "flash_dir_deleted_ok": "ਡਾਇਰੈਕਟਰੀ ਦੁਕਾਨ '{shop_name}' ਮਿਟਾ ਦਿੱਤੀ ਗਈ।",
        "flash_cleared_rej": "{count} ਰੱਦ ਕੀਤੀਆਂ ਬੇਨਤੀਆਂ ਹਟਾਈਆਂ ਗਈਆਂ।",
        "flash_dup_on_approve": "ਮਨਜ਼ੂਰ ਨਹੀਂ ਹੋ ਸਕਦਾ: '{username}' ਪਹਿਲਾਂ ਹੀ ਲਾਈਵ ਦੁਕਾਨਾਂ ਵਿੱਚ ਹੈ।",
    },
})

if SHOW_NAV_LINK:
    register_nav_item("nav_approvals", "approval.admin_panel", role="all", order=95)


# ---------- Helper Utilities ----------

def _is_admin():
    return bool(session.get("approval_admin"))


def _check_master_password(entered):
    a = (entered or "").encode("utf-8")
    b = (MASTER_APPROVAL_PASSWORD or "").encode("utf-8")
    return bool(b) and hmac.compare_digest(a, b)


def _safe_float(val):
    try:
        v = float(val) if val not in (None, "") else None
        return v if (v is None or math.isfinite(v)) else None
    except (TypeError, ValueError):
        return None


def _safe_url(endpoint, fallback="/"):
    return url_for(endpoint) if endpoint in current_app.view_functions else fallback


def _table_exists(db, table_name):
    return db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
        (table_name,),
    ).fetchone() is not None


def _table_cols(db, table_name):
    return {r[1] for r in db.execute(f"PRAGMA table_info({table_name})").fetchall()}


def _shops_columns(db):
    return _table_cols(db, "shops")


def _remove_upload_files(filenames):
    upload_dir = getattr(config, "UPLOAD_FOLDER", "")
    if not upload_dir:
        return 0
    removed = 0
    for fn in set(filenames):
        safe_name = os.path.basename((fn or "").strip())
        if not safe_name:
            continue
        path = os.path.join(upload_dir, safe_name)
        try:
            if os.path.isfile(path):
                os.remove(path)
                removed += 1
        except OSError:
            pass
    return removed


def _insert_into_shops(db, data):
    """Inserts an approved shop using only columns present in the live shops table."""
    cols = _shops_columns(db)
    ordered = [
        "shop_name", "owner_name", "username", "password_hash",
        "city_area", "phone", "address", "latitude", "longitude",
        "place_id", "map_source", "created_at",
    ]
    use_cols = [c for c in ordered if c in cols]
    placeholders = ", ".join("?" for _ in use_cols)
    col_sql = ", ".join(use_cols)
    vals = [data.get(c) for c in use_cols]
    cur = db.execute(f"INSERT INTO shops ({col_sql}) VALUES ({placeholders})", vals)
    return cur.lastrowid


def _extract_prefill(source_dict):
    return {
        "shop_name": (source_dict.get("shop_name") or "").strip(),
        "owner_name": (source_dict.get("owner_name") or "").strip(),
        "city_area": (source_dict.get("city_area") or "").strip(),
        "phone": (source_dict.get("phone") or "").strip(),
        "username": (source_dict.get("username") or "").strip(),
        "lat": str(source_dict.get("lat") or source_dict.get("latitude") or "").strip(),
        "lng": str(source_dict.get("lng") or source_dict.get("longitude") or "").strip(),
        "place_id": (source_dict.get("place_id") or "").strip(),
        "address": (source_dict.get("address") or "").strip(),
        "map_source": (source_dict.get("map_source") or "").strip(),
    }


# ---------- HTML Templates ----------

REGISTER_GATE_HTML = """
<div class="card" style="max-width:540px; margin:20px auto;">
  <h2 style="margin-bottom:6px;">🛡️ {{ t['reg_gate_heading'] }}</h2>
  <p class="muted" style="margin-bottom:10px;">{{ t['reg_gate_subtitle'] }}</p>
  <div class="flash warning" style="font-size:0.84rem; margin-bottom:14px;">
    🔒 {{ t['reg_gate_notice'] }}
  </div>
  {% if prefill['lat'] and prefill['lng'] %}
    <div class="flash success" style="font-size:0.84rem; margin-bottom:12px;">📍 {{ t['reg_map_linked'] }}</div>
  {% endif %}
  <form method="post" action="/register">
    <input type="hidden" name="latitude" value="{{ prefill['lat'] }}">
    <input type="hidden" name="longitude" value="{{ prefill['lng'] }}">
    <input type="hidden" name="place_id" value="{{ prefill['place_id'] }}">
    <input type="hidden" name="address" value="{{ prefill['address'] }}">
    <input type="hidden" name="map_source" value="{{ prefill['map_source'] }}">
    <div class="form-grid">
      <div>
        <label>{{ t['reg_shop_name'] }}</label>
        <input type="text" name="shop_name" required value="{{ prefill['shop_name'] }}" placeholder="{{ t['reg_shop_name_ph'] }}">
      </div>
      <div>
        <label>{{ t['reg_owner_name'] }}</label>
        <input type="text" name="owner_name" required value="{{ prefill['owner_name'] }}" placeholder="{{ t['reg_owner_ph'] }}">
      </div>
      <div>
        <label>{{ t['reg_area'] }}</label>
        <input type="text" name="city_area" value="{{ prefill['city_area'] }}" placeholder="{{ t['reg_area_ph'] }}">
      </div>
      <div>
        <label>{{ t['reg_phone'] }}</label>
        <input type="text" name="phone" value="{{ prefill['phone'] }}" placeholder="{{ t['reg_phone_ph'] }}">
      </div>
      <div>
        <label>{{ t['reg_username'] }}</label>
        <input type="text" name="username" required value="{{ prefill['username'] }}" placeholder="{{ t['reg_username_ph'] }}">
      </div>
      <div>
        <label>{{ t['reg_password'] }}</label>
        <input type="password" name="password" required minlength="4" placeholder="{{ t['reg_password_ph'] }}">
      </div>
    </div>

    <div style="background:#f8fafc; border:1.5px dashed #2563eb; border-radius:10px; padding:12px; margin:4px 0 14px;">
      <label style="color:#1e3a8a;">🔑 {{ t['reg_master_label'] }}</label>
      <input type="password" name="approval_password" autocomplete="off" placeholder="{{ t['reg_master_ph'] }}">
      <div class="meta" style="margin-top:4px;">{{ t['reg_master_help'] }}</div>
    </div>

    <button type="submit" class="btn btn-primary" style="width:100%;">{{ t['reg_btn_submit'] }}</button>
  </form>
  <p class="muted" style="margin-top:12px;">
    {{ t['reg_already'] }} <a href="{{ login_url }}">{{ t['reg_login_link'] }}</a>
  </p>
</div>
"""

PENDING_HTML = """
<div class="card" style="max-width:500px; margin:28px auto; text-align:center; padding:26px 20px;">
  <div style="font-size:2.6rem; margin-bottom:8px;">⏳</div>
  <h2 style="margin-bottom:8px; color:#92400e;">{{ t['pending_heading'] }}</h2>
  {% if shop_name %}
    <div style="background:#fef3c7; color:#78350f; display:inline-block; padding:6px 14px; border-radius:999px; font-weight:700; margin-bottom:12px;">
      {{ t['pending_shop_label'] }} {{ shop_name }}
    </div>
  {% endif %}
  <p style="margin-bottom:10px; color:#374151;">{{ t['pending_msg'] }}</p>
  <p class="meta" style="margin-bottom:18px;">{{ t['pending_next'] }}</p>
  <div class="row-actions" style="justify-content:center;">
    <a href="{{ home_url }}" class="btn btn-primary btn-sm">{{ t['pending_btn_home'] }}</a>
    <a href="{{ shops_url }}" class="btn btn-secondary btn-sm">{{ t['pending_btn_shops'] }}</a>
    <a href="{{ login_url }}" class="btn btn-secondary btn-sm">{{ t['pending_btn_login'] }}</a>
  </div>
</div>
"""

ADMIN_LOGIN_HTML = """
<div class="card" style="max-width:430px; margin:28px auto;">
  <h2 style="margin-bottom:6px;">🔐 {{ t['adm_login_heading'] }}</h2>
  <p class="muted" style="margin-bottom:14px;">{{ t['adm_login_sub'] }}</p>
  <form method="post" action="{{ url_for('approval.admin_login') }}">
    <div style="margin-bottom:12px;">
      <label>{{ t['adm_pass_label'] }}</label>
      <input type="password" name="password" required autofocus placeholder="{{ t['adm_pass_ph'] }}">
    </div>
    <button type="submit" class="btn btn-primary" style="width:100%;">{{ t['adm_btn_unlock'] }}</button>
  </form>
  {% if password_is_default %}
    <div class="flash warning" style="font-size:0.82rem; margin-top:12px;">{{ t['adm_default_warn'] }}</div>
  {% endif %}
  <div style="margin-top:12px;">
    <a href="{{ home_url }}" class="btn btn-secondary btn-sm">← {{ t['pending_btn_home'] }}</a>
  </div>
</div>
"""

ADMIN_PANEL_HTML = """
<style>
  .ap-stats { display:grid; grid-template-columns:repeat(4,1fr); gap:10px; margin-bottom:16px; }
  @media (max-width:640px){ .ap-stats{ grid-template-columns:repeat(2,1fr); } }
  .ap-row { border-bottom:1px solid #e5e7eb; padding:12px 0; display:flex; justify-content:space-between; align-items:flex-start; flex-wrap:wrap; gap:10px; }
  .ap-row:last-child { border-bottom:none; }
</style>

<div class="card">
  <div style="display:flex; justify-content:space-between; align-items:flex-start; flex-wrap:wrap; gap:10px;">
    <div>
      <h2 style="margin-bottom:4px;">🛡️ {{ t['adm_heading'] }}</h2>
      <p class="muted">{{ t['adm_sub'] }}</p>
    </div>
    <div style="display:flex; gap:8px; flex-wrap:wrap;">
      <a href="{{ shops_url }}" class="btn btn-secondary btn-sm">{{ t['pending_btn_shops'] }}</a>
      <form method="post" action="{{ url_for('approval.admin_logout') }}" style="display:inline;">
        <button type="submit" class="btn btn-danger btn-sm">🔒 {{ t['adm_btn_lock'] }}</button>
      </form>
    </div>
  </div>
  {% if password_is_default %}
    <div class="flash warning" style="font-size:0.82rem; margin-top:10px;">{{ t['adm_default_warn'] }}</div>
  {% endif %}
  <input type="text" id="apSearch" placeholder="{{ t['adm_search_ph'] }}" style="margin-top:12px;">
</div>

<div class="ap-stats">
  <div class="stat-box">
    <div class="stat-num" style="color:#b45309;">{{ stats['pending'] }}</div>
    <div class="meta">{{ t['adm_stat_pending'] }} ({{ stats['pending'] }} / {{ max_pending }})</div>
  </div>
  <div class="stat-box">
    <div class="stat-num" style="color:#16a34a;">{{ stats['approved'] }}</div>
    <div class="meta">{{ t['adm_stat_approved'] }}</div>
  </div>
  <div class="stat-box">
    <div class="stat-num" style="color:#dc2626;">{{ stats['rejected'] }}</div>
    <div class="meta">{{ t['adm_stat_rejected'] }}</div>
  </div>
  <div class="stat-box">
    <div class="stat-num" style="color:#2563eb;">{{ stats['directory'] }}</div>
    <div class="meta">{{ t['adm_stat_directory'] }}</div>
  </div>
</div>

<div class="card">
  <h3 style="margin-bottom:10px;">✅ {{ t['adm_sec_approved'] }} ({{ approved|length }})</h3>
  {% if approved %}
    {% for s in approved %}
      <div class="ap-row" data-ap-row="1" data-ap-search="{{ s.get('shop_name','') }} {{ s.get('owner_name','') }} {{ s.get('username','') }} {{ s.get('phone','') }} {{ s.get('city_area','') }}">
        <div style="flex:1; min-width:220px;">
          <strong>🏪 {{ s['shop_name'] }}</strong>
          <span class="badge badge-ok">LIVE</span>
          <div class="meta">
            {% if s.get('owner_name') %}👤 {{ s['owner_name'] }} | {% endif %}
            ID: <strong>{{ s.get('username','') }}</strong>
            {% if s.get('city_area') %} | 📍 {{ s['city_area'] }}{% endif %}
            {% if s.get('phone') %} | 📞 {{ s['phone'] }}{% endif %}
          </div>
          <div class="meta">{{ t['adm_items_offers_meta'].replace('{items}', s['item_count']|string).replace('{offers}', s['offer_count']|string) }}</div>
        </div>
        <div class="row-actions" style="margin-top:0;">
          <a href="/shop/{{ s['id'] }}" class="btn btn-primary btn-sm">{{ t['adm_btn_view_shop'] }}</a>
          <form
            method="post"
            action="{{ url_for('approval.delete_live_shop', shop_id=s['id']) }}"
            style="display:inline;"
            data-confirm="{{ t['adm_confirm_del_live'].replace('{shop_name}', s['shop_name']) }}"
            onsubmit="return confirm(this.dataset.confirm);"
          >
            <button type="submit" class="btn btn-danger btn-sm">🗑️ {{ t['adm_btn_delete_shop'] }}</button>
          </form>
        </div>
      </div>
    {% endfor %}
  {% else %}
    <p class="muted">{{ t['adm_no_approved'] }}</p>
  {% endif %}
</div>

<div class="card">
  <h3 style="margin-bottom:10px;">⏳ {{ t['adm_sec_pending'] }} ({{ pending|length }})</h3>
  {% if pending %}
    {% for p in pending %}
      <div class="ap-row" data-ap-row="1" data-ap-search="{{ p['shop_name'] }} {{ p['owner_name'] }} {{ p['username'] }} {{ p['phone'] }} {{ p['city_area'] }}">
        <div style="flex:1; min-width:220px;">
          <strong>🏪 {{ p['shop_name'] }}</strong>
          <span class="badge badge-warn">PENDING</span>
          <div class="meta">👤 {{ p['owner_name'] }} | ID: <strong>{{ p['username'] }}</strong>{% if p['phone'] %} | 📞 {{ p['phone'] }}{% endif %}</div>
          <div class="meta">{% if p['city_area'] %}📍 {{ p['city_area'] }} | {% endif %}🕒 {{ p['created_at'] }}</div>
          {% if p['address'] %}<div class="meta">{{ p['address'] }}</div>{% endif %}
        </div>
        <div style="display:flex; flex-direction:column; gap:6px; min-width:220px;">
          <form method="post" action="{{ url_for('approval.approve_shop', req_id=p['id']) }}" data-confirm="{{ t['adm_confirm_approve'] }}" onsubmit="return confirm(this.dataset.confirm);">
            <button type="submit" class="btn btn-success btn-sm" style="width:100%;">✅ {{ t['adm_btn_approve'] }}</button>
          </form>
          <form method="post" action="{{ url_for('approval.reject_shop', req_id=p['id']) }}" style="display:flex; gap:6px;">
            <input type="text" name="note" placeholder="{{ t['adm_note_ph'] }}" style="padding:5px 8px; font-size:0.8rem;">
            <button type="submit" class="btn btn-secondary btn-sm">{{ t['adm_btn_reject'] }}</button>
          </form>
          <form method="post" action="{{ url_for('approval.delete_request', req_id=p['id']) }}" data-confirm="{{ t['adm_confirm_delete'] }}" onsubmit="return confirm(this.dataset.confirm);">
            <button type="submit" class="btn btn-danger btn-sm" style="width:100%;">🗑️ {{ t['adm_btn_delete'] }}</button>
          </form>
        </div>
      </div>
    {% endfor %}
  {% else %}
    <p class="muted">{{ t['adm_no_pending'] }}</p>
  {% endif %}
</div>

<div class="card">
  <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:8px; margin-bottom:10px;">
    <h3>❌ {{ t['adm_sec_rejected'] }} ({{ rejected|length }})</h3>
    {% if rejected %}
      <form method="post" action="{{ url_for('approval.clear_rejected') }}" data-confirm="{{ t['adm_confirm_clear_rej'] }}" onsubmit="return confirm(this.dataset.confirm);">
        <button type="submit" class="btn btn-danger btn-sm">🗑️ {{ t['adm_btn_clear_rej'] }}</button>
      </form>
    {% endif %}
  </div>
  {% if rejected %}
    {% for r in rejected %}
      <div class="ap-row" data-ap-row="1" data-ap-search="{{ r['shop_name'] }} {{ r['owner_name'] }} {{ r['username'] }} {{ r['phone'] }} {{ r['city_area'] }}">
        <div style="flex:1; min-width:220px;">
          <strong>🏪 {{ r['shop_name'] }}</strong>
          <span class="badge badge-no">REJECTED</span>
          <div class="meta">👤 {{ r['owner_name'] }} | ID: <strong>{{ r['username'] }}</strong>{% if r['phone'] %} | 📞 {{ r['phone'] }}{% endif %}</div>
          {% if r['admin_note'] %}<div class="meta" style="color:#991b1b;">📝 {{ r['admin_note'] }}</div>{% endif %}
        </div>
        <div class="row-actions" style="margin-top:0;">
          <form method="post" action="{{ url_for('approval.approve_shop', req_id=r['id']) }}" data-confirm="{{ t['adm_confirm_approve'] }}" onsubmit="return confirm(this.dataset.confirm);">
            <button type="submit" class="btn btn-success btn-sm">✅ {{ t['adm_btn_approve'] }}</button>
          </form>
          <form method="post" action="{{ url_for('approval.delete_request', req_id=r['id']) }}" data-confirm="{{ t['adm_confirm_delete'] }}" onsubmit="return confirm(this.dataset.confirm);">
            <button type="submit" class="btn btn-danger btn-sm">🗑️ {{ t['adm_btn_delete'] }}</button>
          </form>
        </div>
      </div>
    {% endfor %}
  {% else %}
    <p class="muted">{{ t['adm_no_rejected'] }}</p>
  {% endif %}
</div>

{% if has_directory %}
<div class="card">
  <h3 style="margin-bottom:10px;">📋 {{ t['adm_sec_directory'] }} ({{ directory_shops|length }})</h3>
  {% if directory_shops %}
    {% for d in directory_shops %}
      <div class="ap-row" data-ap-row="1" data-ap-search="{{ d.get('shop_name','') }} {{ d.get('owner_name','') }} {{ d.get('phone','') }} {{ d.get('area_city','') }} {{ d.get('address','') }}">
        <div style="flex:1; min-width:220px;">
          <strong>🏪 {{ d['shop_name'] }}</strong>
          <span class="badge badge-info">DIRECTORY</span>
          <div class="meta">
            {% if d.get('owner_name') %}👤 {{ d['owner_name'] }} | {% endif %}
            {% if d.get('phone') %}📞 {{ d['phone'] }} | {% endif %}
            {% if d.get('area_city') %}📍 {{ d['area_city'] }}{% endif %}
          </div>
          {% if d.get('address') %}<div class="meta">{{ d['address'] }}</div>{% endif %}
        </div>
        <div class="row-actions" style="margin-top:0;">
          <form
            method="post"
            action="{{ url_for('approval.delete_directory_shop', dir_id=d['id']) }}"
            style="display:inline;"
            data-confirm="{{ t['adm_confirm_del_dir'].replace('{shop_name}', d['shop_name']) }}"
            onsubmit="return confirm(this.dataset.confirm);"
          >
            <button type="submit" class="btn btn-danger btn-sm">🗑️ {{ t['adm_btn_delete_shop'] }}</button>
          </form>
        </div>
      </div>
    {% endfor %}
  {% else %}
    <p class="muted">{{ t['adm_no_directory'] }}</p>
  {% endif %}
</div>
{% endif %}

<script>
  (function () {
    const input = document.getElementById("apSearch");
    if (!input) return;
    input.addEventListener("input", () => {
      const q = input.value.trim().toLowerCase();
      document.querySelectorAll("[data-ap-row]").forEach((row) => {
        const hay = (row.dataset.apSearch || "").toLowerCase();
        row.style.display = (!q || hay.includes(q)) ? "" : "none";
      });
    });
  })();
</script>
"""


# ---------- Request Gatekeepers ----------

def _intercept_register():
    if request.method == "GET":
        prefill = _extract_prefill(request.args)
        return render_page(
            REGISTER_GATE_HTML,
            title=tr("title_register"),
            prefill=prefill,
            login_url=_safe_url("owner.login", "/login"),
        )

    prefill = _extract_prefill(request.form)
    shop_name = prefill["shop_name"]
    owner_name = prefill["owner_name"]
    city_area = prefill["city_area"]
    phone = prefill["phone"]
    username = prefill["username"].lower().replace(" ", "_")
    prefill["username"] = username
    password = request.form.get("password", "")
    master_entered = request.form.get("approval_password", "")
    lat = _safe_float(prefill["lat"])
    lng = _safe_float(prefill["lng"])
    place_id = prefill["place_id"]
    address = prefill["address"]
    map_source = prefill["map_source"]

    if not shop_name or not owner_name or not username or len(password) < 4:
        flash(tr("flash_reg_invalid"), "danger")
        return render_page(
            REGISTER_GATE_HTML,
            title=tr("title_register"),
            prefill=prefill,
            login_url=_safe_url("owner.login", "/login"),
        )

    db = get_db()
    _init_approval_schema(db)

    if db.execute("SELECT 1 FROM shops WHERE username = ?", (username,)).fetchone():
        flash(tr("flash_username_taken"), "danger")
        return render_page(
            REGISTER_GATE_HTML,
            title=tr("title_register"),
            prefill=prefill,
            login_url=_safe_url("owner.login", "/login"),
        )

    now = datetime.now().strftime("%Y-%m-%d %H:%M")

    # Instant approval when Master Approval Password is entered during registration
    if master_entered:
        if not _check_master_password(master_entered):
            flash(tr("flash_wrong_master"), "danger")
            return render_page(
                REGISTER_GATE_HTML,
                title=tr("title_register"),
                prefill=prefill,
                login_url=_safe_url("owner.login", "/login"),
            )
        try:
            new_id = _insert_into_shops(db, {
                "shop_name": shop_name,
                "owner_name": owner_name,
                "username": username,
                "password_hash": generate_password_hash(password),
                "city_area": city_area,
                "phone": phone,
                "address": address,
                "latitude": lat,
                "longitude": lng,
                "place_id": place_id,
                "map_source": map_source,
                "created_at": now,
            })
            db.execute("DELETE FROM pending_shops WHERE username = ?", (username,))
            db.commit()
            session["shop_id"] = new_id
            session["shop_name"] = shop_name
            flash(tr("flash_instant_approved"), "success")
            return redirect(_safe_url("owner.dashboard", "/dashboard"))
        except sqlite3.IntegrityError:
            flash(tr("flash_username_taken"), "danger")
            return render_page(
                REGISTER_GATE_HTML,
                title=tr("title_register"),
                prefill=prefill,
                login_url=_safe_url("owner.login", "/login"),
            )

    if db.execute("SELECT 1 FROM pending_shops WHERE username = ? AND status = 'pending'", (username,)).fetchone():
        flash(tr("flash_username_pending"), "warning")
        session["pending_shop_name"] = shop_name
        return redirect(url_for("approval.pending_page"))

    pending_cnt = db.execute("SELECT COUNT(*) FROM pending_shops WHERE status = 'pending'").fetchone()[0]
    if pending_cnt >= MAX_PENDING_REQUESTS:
        flash(tr("flash_queue_full", max_q=MAX_PENDING_REQUESTS), "danger")
        return redirect(url_for("approval.pending_page"))

    db.execute(
        """INSERT INTO pending_shops
           (shop_name, owner_name, username, password_hash, city_area, phone,
            address, latitude, longitude, place_id, map_source, status, admin_note, created_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', '', ?)""",
        (
            shop_name, owner_name, username, generate_password_hash(password),
            city_area, phone, address, lat, lng, place_id, map_source, now,
        ),
    )
    db.commit()
    session["pending_shop_name"] = shop_name
    flash(tr("flash_submitted_pending"), "warning")
    return redirect(url_for("approval.pending_page"))


def _intercept_login():
    username = request.form.get("username", "").strip().lower()
    password = request.form.get("password", "")
    if not username or not password:
        return None

    db = get_db()
    if db.execute("SELECT 1 FROM shops WHERE username = ?", (username,)).fetchone():
        return None

    _init_approval_schema(db)
    row = db.execute(
        "SELECT shop_name, password_hash, status FROM pending_shops WHERE username = ? ORDER BY id DESC LIMIT 1",
        (username,),
    ).fetchone()
    if row and check_password_hash(row["password_hash"], password):
        if row["status"] == "pending":
            session["pending_shop_name"] = row["shop_name"]
            flash(tr("flash_still_pending", shop_name=row["shop_name"]), "warning")
            return redirect(url_for("approval.pending_page"))
        if row["status"] == "rejected":
            flash(tr("flash_was_rejected", shop_name=row["shop_name"]), "danger")
            return redirect(_safe_url("owner.login", "/login"))
    return None


def _approval_before_request():
    if request.endpoint == "owner.register":
        return _intercept_register()
    if request.endpoint == "owner.login" and request.method == "POST":
        return _intercept_login()
    return None


def init_approval(app):
    """Plug-in initializer called from app.py."""
    if "approval" not in app.blueprints:
        app.register_blueprint(bp)
        app.before_request(_approval_before_request)
    with app.app_context():
        _init_approval_schema(get_db())


# ---------- Routes ----------

@bp.route("/approval/pending")
def pending_page():
    return render_page(
        PENDING_HTML,
        title=tr("title_pending"),
        shop_name=session.get("pending_shop_name", ""),
        home_url=_safe_url("welcome.landing", "/"),
        shops_url=_safe_url("customer.shops_list", "/shops"),
        login_url=_safe_url("owner.login", "/login"),
    )


@bp.route("/approval/admin")
def admin_panel():
    is_default = MASTER_APPROVAL_PASSWORD == "admin1234"
    if not _is_admin():
        return render_page(
            ADMIN_LOGIN_HTML,
            title=tr("title_approval_admin"),
            home_url=_safe_url("welcome.landing", "/"),
            password_is_default=is_default,
        )

    db = get_db()
    _init_approval_schema(db)

    pending = [dict(r) for r in db.execute(
        "SELECT * FROM pending_shops WHERE status = 'pending' ORDER BY id DESC"
    ).fetchall()]
    rejected = [dict(r) for r in db.execute(
        "SELECT * FROM pending_shops WHERE status = 'rejected' ORDER BY id DESC"
    ).fetchall()]

    item_counts = {}
    if _table_exists(db, "items"):
        for r in db.execute("SELECT shop_id, COUNT(*) AS cnt FROM items GROUP BY shop_id").fetchall():
            item_counts[r["shop_id"]] = r["cnt"]

    offer_counts = {}
    if _table_exists(db, "offers"):
        for r in db.execute("SELECT shop_id, COUNT(*) AS cnt FROM offers GROUP BY shop_id").fetchall():
            offer_counts[r["shop_id"]] = r["cnt"]

    approved = []
    if _table_exists(db, "shops"):
        for r in db.execute("SELECT * FROM shops ORDER BY id DESC").fetchall():
            s = dict(r)
            s["item_count"] = item_counts.get(s["id"], 0)
            s["offer_count"] = offer_counts.get(s["id"], 0)
            approved.append(s)

    has_directory = _table_exists(db, "directory_shops")
    directory_shops = []
    if has_directory:
        directory_shops = [dict(r) for r in db.execute(
            "SELECT * FROM directory_shops ORDER BY id DESC"
        ).fetchall()]

    return render_page(
        ADMIN_PANEL_HTML,
        title=tr("title_approval_admin"),
        pending=pending,
        rejected=rejected,
        approved=approved,
        has_directory=has_directory,
        directory_shops=directory_shops,
        stats={
            "pending": len(pending),
            "rejected": len(rejected),
            "approved": len(approved),
            "directory": len(directory_shops),
        },
        max_pending=MAX_PENDING_REQUESTS,
        home_url=_safe_url("welcome.landing", "/"),
        shops_url=_safe_url("customer.shops_list", "/shops"),
        password_is_default=is_default,
    )


@bp.route("/approval/admin/login", methods=["POST"])
def admin_login():
    entered = request.form.get("password", "")
    if _check_master_password(entered):
        session["approval_admin"] = True
        flash(tr("flash_adm_unlocked"), "success")
    else:
        flash(tr("flash_adm_wrong_pass"), "danger")
    return redirect(url_for("approval.admin_panel"))


@bp.route("/approval/admin/logout", methods=["POST"])
def admin_logout():
    session.pop("approval_admin", None)
    flash(tr("flash_adm_locked"), "success")
    return redirect(_safe_url("welcome.landing", "/"))


@bp.route("/approval/admin/approve/<int:req_id>", methods=["POST"])
def approve_shop(req_id):
    if not _is_admin():
        flash(tr("flash_adm_required"), "warning")
        return redirect(url_for("approval.admin_panel"))

    db = get_db()
    _init_approval_schema(db)
    row = db.execute("SELECT * FROM pending_shops WHERE id = ?", (req_id,)).fetchone()
    if not row:
        flash(tr("flash_req_not_found"), "danger")
        return redirect(url_for("approval.admin_panel"))

    if db.execute("SELECT 1 FROM shops WHERE username = ?", (row["username"],)).fetchone():
        flash(tr("flash_dup_on_approve", username=row["username"]), "danger")
        return redirect(url_for("approval.admin_panel"))

    try:
        _insert_into_shops(db, dict(row))
        db.execute("DELETE FROM pending_shops WHERE username = ? OR id = ?", (row["username"], req_id))
        db.commit()
        flash(tr("flash_approved_ok", shop_name=row["shop_name"]), "success")
    except sqlite3.IntegrityError:
        flash(tr("flash_dup_on_approve", username=row["username"]), "danger")
    return redirect(url_for("approval.admin_panel"))


@bp.route("/approval/admin/reject/<int:req_id>", methods=["POST"])
def reject_shop(req_id):
    if not _is_admin():
        flash(tr("flash_adm_required"), "warning")
        return redirect(url_for("approval.admin_panel"))

    db = get_db()
    _init_approval_schema(db)
    row = db.execute("SELECT id, shop_name FROM pending_shops WHERE id = ?", (req_id,)).fetchone()
    if not row:
        flash(tr("flash_req_not_found"), "danger")
        return redirect(url_for("approval.admin_panel"))

    note = request.form.get("note", "").strip()[:200]
    db.execute("UPDATE pending_shops SET status = 'rejected', admin_note = ? WHERE id = ?", (note, req_id))
    db.commit()
    flash(tr("flash_rejected_ok", shop_name=row["shop_name"]), "warning")
    return redirect(url_for("approval.admin_panel"))


@bp.route("/approval/admin/delete/<int:req_id>", methods=["POST"])
def delete_request(req_id):
    if not _is_admin():
        flash(tr("flash_adm_required"), "warning")
        return redirect(url_for("approval.admin_panel"))

    db = get_db()
    _init_approval_schema(db)
    db.execute("DELETE FROM pending_shops WHERE id = ?", (req_id,))
    db.commit()
    flash(tr("flash_deleted_ok"), "success")
    return redirect(url_for("approval.admin_panel"))


@bp.route("/approval/admin/clear-rejected", methods=["POST"])
def clear_rejected():
    if not _is_admin():
        flash(tr("flash_adm_required"), "warning")
        return redirect(url_for("approval.admin_panel"))

    db = get_db()
    _init_approval_schema(db)
    cur = db.execute("DELETE FROM pending_shops WHERE status = 'rejected'")
    db.commit()
    flash(tr("flash_cleared_rej", count=cur.rowcount), "success")
    return redirect(url_for("approval.admin_panel"))


@bp.route("/approval/admin/delete-live/<int:shop_id>", methods=["POST"])
def delete_live_shop(shop_id):
    """Permanently deletes any live/approved shop along with its items, images, offers, and reviews."""
    if not _is_admin():
        flash(tr("flash_adm_required"), "warning")
        return redirect(url_for("approval.admin_panel"))

    db = get_db()
    row = db.execute("SELECT * FROM shops WHERE id = ?", (shop_id,)).fetchone()
    if not row:
        flash(tr("flash_shop_not_found"), "danger")
        return redirect(url_for("approval.admin_panel"))

    shop = dict(row)
    shop_name = shop.get("shop_name", f"Shop #{shop_id}")
    username = shop.get("username", "")
    files_to_remove = []

    has_items = _table_exists(db, "items")

    # 1. Collect item cover photos
    if has_items:
        item_cols = _table_cols(db, "items")
        if "image_filename" in item_cols:
            for r in db.execute("SELECT image_filename FROM items WHERE shop_id = ?", (shop_id,)).fetchall():
                if r[0]:
                    files_to_remove.append(r[0])

    # 2. Collect & delete extra gallery photos (subquery handles 1,000+ items cleanly)
    if _table_exists(db, "item_images"):
        img_cols = _table_cols(db, "item_images")
        fn_col = "filename" if "filename" in img_cols else ("image_filename" if "image_filename" in img_cols else None)
        if fn_col:
            if "shop_id" in img_cols and has_items:
                q_rows = db.execute(
                    f"SELECT {fn_col} FROM item_images WHERE shop_id = ? OR item_id IN (SELECT id FROM items WHERE shop_id = ?)",
                    (shop_id, shop_id),
                ).fetchall()
            elif "shop_id" in img_cols:
                q_rows = db.execute(f"SELECT {fn_col} FROM item_images WHERE shop_id = ?", (shop_id,)).fetchall()
            elif has_items:
                q_rows = db.execute(
                    f"SELECT {fn_col} FROM item_images WHERE item_id IN (SELECT id FROM items WHERE shop_id = ?)",
                    (shop_id,),
                ).fetchall()
            else:
                q_rows = []
            for r in q_rows:
                if r[0]:
                    files_to_remove.append(r[0])

        if "shop_id" in img_cols and has_items:
            db.execute(
                "DELETE FROM item_images WHERE shop_id = ? OR item_id IN (SELECT id FROM items WHERE shop_id = ?)",
                (shop_id, shop_id),
            )
        elif "shop_id" in img_cols:
            db.execute("DELETE FROM item_images WHERE shop_id = ?", (shop_id,))
        elif has_items:
            db.execute(
                "DELETE FROM item_images WHERE item_id IN (SELECT id FROM items WHERE shop_id = ?)",
                (shop_id,),
            )

    # 3. Delete item reviews
    if _table_exists(db, "item_reviews"):
        ir_cols = _table_cols(db, "item_reviews")
        if "shop_id" in ir_cols and has_items:
            db.execute(
                "DELETE FROM item_reviews WHERE shop_id = ? OR item_id IN (SELECT id FROM items WHERE shop_id = ?)",
                (shop_id, shop_id),
            )
        elif "shop_id" in ir_cols:
            db.execute("DELETE FROM item_reviews WHERE shop_id = ?", (shop_id,))
        elif has_items:
            db.execute(
                "DELETE FROM item_reviews WHERE item_id IN (SELECT id FROM items WHERE shop_id = ?)",
                (shop_id,),
            )

    # 4. Delete shop reviews
    if _table_exists(db, "shop_reviews"):
        db.execute("DELETE FROM shop_reviews WHERE shop_id = ?", (shop_id,))

    # 5. Collect offer banners & delete offers
    if _table_exists(db, "offers"):
        offer_cols = _table_cols(db, "offers")
        if "image_filename" in offer_cols and "shop_id" in offer_cols:
            for r in db.execute("SELECT image_filename FROM offers WHERE shop_id = ?", (shop_id,)).fetchall():
                if r[0]:
                    files_to_remove.append(r[0])
        if "shop_id" in offer_cols:
            db.execute("DELETE FROM offers WHERE shop_id = ?", (shop_id,))

    # 6. Delete items
    if has_items:
        db.execute("DELETE FROM items WHERE shop_id = ?", (shop_id,))

    # 7. Delete recommendation view logs & stale pending entries
    if _table_exists(db, "shop_views"):
        db.execute("DELETE FROM shop_views WHERE shop_key = ?", (f"reg:{shop_id}",))
    if username and _table_exists(db, "pending_shops"):
        db.execute("DELETE FROM pending_shops WHERE username = ?", (username,))

    # 8. Delete the shop record itself
    db.execute("DELETE FROM shops WHERE id = ?", (shop_id,))
    db.commit()

    # Delete image files after successful DB commit
    removed_photos = _remove_upload_files(files_to_remove)

    # Clear active owner session if that same shop was logged in on this browser
    if session.get("shop_id") == shop_id:
        session.pop("shop_id", None)
        session.pop("shop_name", None)

    flash(tr("flash_live_deleted_ok", shop_name=shop_name, photos=removed_photos), "success")
    return redirect(url_for("approval.admin_panel"))


@bp.route("/approval/admin/delete-directory/<int:dir_id>", methods=["POST"])
def delete_directory_shop(dir_id):
    """Deletes a curated directory shop saved from Google Maps."""
    if not _is_admin():
        flash(tr("flash_adm_required"), "warning")
        return redirect(url_for("approval.admin_panel"))

    db = get_db()
    if not _table_exists(db, "directory_shops"):
        flash(tr("flash_shop_not_found"), "danger")
        return redirect(url_for("approval.admin_panel"))

    row = db.execute("SELECT id, shop_name FROM directory_shops WHERE id = ?", (dir_id,)).fetchone()
    if not row:
        flash(tr("flash_shop_not_found"), "danger")
        return redirect(url_for("approval.admin_panel"))

    if _table_exists(db, "shop_views"):
        db.execute("DELETE FROM shop_views WHERE shop_key = ?", (f"dir:{dir_id}",))
    db.execute("DELETE FROM directory_shops WHERE id = ?", (dir_id,))
    db.commit()

    flash(tr("flash_dir_deleted_ok", shop_name=row["shop_name"]), "success")
    return redirect(url_for("approval.admin_panel"))

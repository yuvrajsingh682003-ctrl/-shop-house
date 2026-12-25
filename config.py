
import os

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

APP_NAME = "Shop House"
APP_VERSION = "2.3.0"

# Change via environment variable before deploying publicly
SECRET_KEY = os.environ.get("SECRET_KEY", "shop-house-dev-secret-change-in-production")

DB_PATH = os.environ.get("KAPDA_DB_PATH", os.path.join(BASE_DIR, "kapda_shops.db"))
UPLOAD_FOLDER = os.environ.get("KAPDA_UPLOAD_DIR", os.path.join(BASE_DIR, "uploads"))

# 25 MB per upload request (bulk uploader also sends photos in small chunks of 5)
MAX_CONTENT_LENGTH = 25 * 1024 * 1024
ALLOWED_EXTENSIONS = {"png", "jpg", "jpeg", "webp"}

# Per-shop photo limit (supports 1,000+ photos easily; raise anytime if needed)
MAX_PHOTOS_PER_SHOP = int(os.environ.get("MAX_PHOTOS_PER_SHOP", "2000"))

# Default opening language: "en" | "hi" | "pa"
DEFAULT_LANGUAGE = os.environ.get("DEFAULT_LANGUAGE", "en")

GOOGLE_MAPS_API_KEY = os.environ.get("GOOGLE_MAPS_API_KEY", "").strip()
DEFAULT_MAP_CITY = os.environ.get("DEFAULT_MAP_CITY", "Dera Bassi, Punjab, India")

# QR Inventory Settings
QR_TOKEN_PREFIX = os.environ.get("QR_TOKEN_PREFIX", "SH")
QR_AUTO_HIDE_SOLD_OUT = os.environ.get("QR_AUTO_HIDE_SOLD_OUT", "true").lower() == "true"

# Plug-and-Play Feature Flags
FEATURE_FLAGS = {
    "welcome": True,       # Front role-selection screen (Shop Owner vs. Customer)
    "customer": True,      # Public clothing browsing (/browse), storefronts (/shop/<id>), & item pages (/item/<id>)
    "owner": True,         # Shop owner login, register, bulk 1,000+ photo uploader & dashboard
    "nearby": False,       # Curated shop directory & Google Maps directions
    "offers": True,        # Shop discounts & validity-dated offers
    "qr": True,            # Real QR code generator (loaded if modules/qr_code.py exists)
    "qr_inventory": True,  # Item-level unique QR labels, camera scanner & auto stock deduct (/qr/*)
    "contact": True,       # Contact Us & Support page (/contact)
}

SEED_DEMO_SHOP = True



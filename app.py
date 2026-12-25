
import os
import traceback
from urllib.parse import urlparse

from flask import (
    Flask, Response, flash, jsonify, redirect,
    render_template_string, request, session, url_for
)

import config
from core.db import close_db, get_db, init_all_dbs
from core.i18n import TRANSLATIONS, inject_template_i18n, tr
from core.ui import inject_nav, render_page


def _safe_register_blueprint(app, flag_key, module_name, rel_path=None):
    """Safely registers a module blueprint so one missing or broken file never crashes the app."""
    if not config.FEATURE_FLAGS.get(flag_key):
        return False
    if rel_path:
        full_path = os.path.join(config.BASE_DIR, *rel_path)
        if not os.path.isfile(full_path):
            return False
    try:
        mod = __import__(f"modules.{module_name}", fromlist=["bp"])
        bp = getattr(mod, "bp", None)
        if bp is not None and bp.name not in app.blueprints:
            app.register_blueprint(bp)
            return True
    except Exception as exc:
        app.logger.warning("Skipped module '%s': %s", module_name, exc)
    return False


def create_app():
    app = Flask(__name__)
    app.secret_key = config.SECRET_KEY
    app.config["MAX_CONTENT_LENGTH"] = config.MAX_CONTENT_LENGTH
    app.config["JSON_SORT_KEYS"] = False
    app.config["SEND_FILE_MAX_AGE_DEFAULT"] = 86400

    # Shared hooks
    app.teardown_appcontext(close_db)
    app.context_processor(inject_template_i18n)
    app.context_processor(inject_nav)

    # ---------- Plug-in Registry (Crash-Safe) ----------
    _safe_register_blueprint(app, "welcome", "welcome")
    _safe_register_blueprint(app, "customer", "customer")
    _safe_register_blueprint(app, "owner", "owner")
    _safe_register_blueprint(app, "nearby", "nearby")
    _safe_register_blueprint(app, "offers", "offers")
    _safe_register_blueprint(app, "qr", "qr_code", rel_path=("modules", "qr_code.py"))
    _safe_register_blueprint(app, "qr_inventory", "qr_inventory", rel_path=("modules", "qr_inventory.py"))
    contact_loaded = _safe_register_blueprint(app, "contact", "contact", rel_path=("modules", "contact.py"))

    # Approval module (if present)
    if config.FEATURE_FLAGS.get("approval", True):
        try:
            from modules import approval
            approval.init_approval(app)
        except Exception as exc:
            app.logger.warning("Skipped approval init: %s", exc)

    # Build or safely upgrade database tables
    try:
        init_all_dbs()
    except Exception as exc:
        app.logger.error("Database init warning: %s", exc)

    # ---------- Built-in Contact Us (works even without modules/contact.py) ----------
    if not contact_loaded and "contact.contact_us" not in app.view_functions:
        @app.route("/contact", methods=["GET", "POST"], endpoint="contact.contact_us")
        def built_in_contact():
            if request.method == "POST":
                name = (request.form.get("name") or "").strip()
                phone = (request.form.get("phone") or "").strip()
                message = (request.form.get("message") or "").strip()

                if not name or not phone or not message:
                    flash("Please fill in your name, mobile number, and message.", "warning")
                    return redirect(url_for("contact.contact_us"))

                try:
                    db = get_db()
                    db.execute(
                        """CREATE TABLE IF NOT EXISTS contact_messages (
                            id SERIAL PRIMARY KEY,
                            name TEXT NOT NULL,
                            phone TEXT NOT NULL,
                            message TEXT NOT NULL,
                            created_at TEXT DEFAULT CURRENT_TIMESTAMP
                        )"""
                    )
                    db.execute(
                        "INSERT INTO contact_messages (name, phone, message) VALUES (?, ?, ?)",
                        (name, phone, message),
                    )
                    db.commit()
                    flash("Thank you! Your message has been sent. We will contact you soon.", "success")
                except Exception as exc:
                    app.logger.error("Contact save failed: %s", exc)
                    flash("Could not save message right now. Please try again in a moment.", "danger")
                return redirect(url_for("contact.contact_us"))

            contact_html = """
            <div class="card" style="max-width:520px; margin:16px auto; border-top:4px solid #0284c7;">
              <h2 style="margin-bottom:6px; color:#0284c7;">📞 Contact Us</h2>
              <p class="muted" style="margin-bottom:14px;">
                Need help with Shop House, QR inventory labels, or adding your shop? Send us a message anytime.
              </p>
              <form method="post" autocomplete="on">
                <div style="margin-bottom:10px;">
                  <label>Your Name *</label>
                  <input type="text" name="name" required placeholder="Enter your full name">
                </div>
                <div style="margin-bottom:10px;">
                  <label>Mobile Number *</label>
                  <input type="tel" name="phone" required placeholder="10-digit mobile number">
                </div>
                <div style="margin-bottom:12px;">
                  <label>Message / Problem *</label>
                  <textarea name="message" rows="4" required placeholder="Write your question or issue here..."></textarea>
                </div>
                <button type="submit" class="btn btn-primary" style="width:100%; padding:10px;">Send Message</button>
              </form>
              <div class="row-actions" style="justify-content:center; margin-top:14px;">
                <a href="/" class="btn btn-secondary btn-sm">← Back to Home</a>
              </div>
            </div>
            """
            return render_page(contact_html, title="Contact Us")

    # ---------- Performance & Smoothness Headers ----------
    @app.after_request
    def add_performance_headers(response):
        response.headers["X-Content-Type-Options"] = "nosniff"
        if request.path in ("/icon.svg", "/manifest.json"):
            response.headers["Cache-Control"] = "public, max-age=86400"
        elif request.path == "/sw.js":
            response.headers["Cache-Control"] = "no-cache"
        return response

    # ---------- Language Switch ----------
    @app.route("/set_lang/<lang_code>")
    def set_lang(lang_code):
        if lang_code in TRANSLATIONS:
            session["lang"] = lang_code
        next_url = request.args.get("next", "")
        parsed = urlparse(next_url)
        if not next_url or parsed.scheme or parsed.netloc or not next_url.startswith("/") or next_url.startswith("//"):
            next_url = "/"
        return redirect(next_url)

    # ---------- Health Check ----------
    @app.route("/health")
    def health():
        return jsonify({
            "status": "ok",
            "app": config.APP_NAME,
            "version": config.APP_VERSION,
            "features": config.FEATURE_FLAGS,
            "maps_mode": "directory_db" if not config.GOOGLE_MAPS_API_KEY else "google",
        })

    # ---------- Clean Mobile-Friendly Error Pages ----------
    def _friendly_error(code, title, message):
        html = f"""
        <div class="card" style="max-width:460px; margin:28px auto; text-align:center; padding:24px 18px;">
          <div style="font-size:2.4rem; margin-bottom:8px;">{'🔍' if code == 404 else '⚠️'}</div>
          <h2 style="color:#0284c7; margin-bottom:6px;">{title}</h2>
          <p class="muted" style="margin-bottom:16px;">{message}</p>
          <div class="row-actions" style="justify-content:center;">
            <a href="/" class="btn btn-primary">🏠 Go to Home</a>
            <a href="/contact" class="btn btn-secondary">📞 Contact Us</a>
          </div>
        </div>
        """
        try:
            return render_page(html, title=title), code
        except Exception:
            fallback = f"<h2>{title}</h2><p>{message}</p><a href='/'>Go to Home</a>"
            return render_template_string(fallback), code

    @app.errorhandler(404)
    def page_not_found(e):
        return _friendly_error(404, "Page Not Found", "This page or product link is no longer available.")

    @app.errorhandler(413)
    def file_too_large(e):
        msg = tr("flash_file_too_large") if "flash_file_too_large" in TRANSLATIONS["en"] else "Upload size is too large. Please select smaller photos."
        flash(msg, "danger")
        return redirect(url_for("owner.dashboard") if "owner.dashboard" in app.view_functions else "/")

    @app.errorhandler(500)
    def server_error(e):
        app.logger.error("Unhandled 500 error: %s\n%s", e, traceback.format_exc())
        return _friendly_error(500, "Something Went Wrong", "Please refresh once or go back to the home page. Our app is safe.")

    # ---------- PWA Endpoints (Android Install / Fast App-like Feel) ----------
    @app.route("/icon.svg")
    def app_icon():
        svg = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 192 192">
          <rect width="192" height="192" rx="36" fill="#0284c7"/>
          <text x="50%" y="56%" font-size="96" text-anchor="middle" dominant-baseline="middle">👕</text>
        </svg>"""
        return Response(svg, mimetype="image/svg+xml")

    @app.route("/manifest.json")
    def manifest():
        return jsonify({
            "name": f"{config.APP_NAME} - Smart Shop Inventory",
            "short_name": config.APP_NAME,
            "start_url": "/",
            "display": "standalone",
            "background_color": "#f0f9ff",
            "theme_color": "#0284c7",
            "icons": [{"src": "/icon.svg", "sizes": "192x192 512x512", "type": "image/svg+xml", "purpose": "any"}],
        })

    @app.route("/sw.js")
    def service_worker():
        js = """
        const CACHE_NAME = 'shop-house-v2';
        self.addEventListener('install', (e) => {
          self.skipWaiting();
        });
        self.addEventListener('activate', (e) => {
          e.waitUntil(
            caches.keys().then((keys) =>
              Promise.all(keys.filter((k) => k !== CACHE_NAME).map((k) => caches.delete(k)))
            ).then(() => clients.claim())
          );
        });
        self.addEventListener('fetch', (e) => {
          if (e.request.method !== 'GET') return;
          e.respondWith(
            fetch(e.request).catch(() => caches.match(e.request))
          );
        });
        """
        return Response(js, mimetype="application/javascript")

    from modules import pwa as _sh_pwa
    _sh_pwa.init_pwa(app)

    return app


app = create_app()

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port, debug=True, threaded=True)



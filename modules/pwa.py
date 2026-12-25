import os
import re

from flask import request, send_from_directory

_PWA_HEAD_HTML = """
<link rel="manifest" href="/manifest.json">
<meta name="theme-color" content="#1e3a8a">
<meta name="mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-status-bar-style" content="default">
<meta name="apple-mobile-web-app-title" content="Shop House">
<link rel="apple-touch-icon" href="/static/icons/apple-touch-icon.png">
"""

_PWA_FOOT_HTML = """
<style>
  @media print { #shPwaInstallBar { display: none !important; } }
  #shPwaInstallBar {
    position: fixed;
    right: 14px;
    bottom: 76px;
    z-index: 9999;
    display: none;
    align-items: center;
    gap: 8px;
    padding: 8px 10px 8px 13px;
    border-radius: 999px;
    background: #1e3a8a;
    color: #ffffff;
    font-family: system-ui, -apple-system, Segoe UI, Roboto, sans-serif;
    font-size: 0.86rem;
    font-weight: 700;
    box-shadow: 0 8px 22px rgba(15, 23, 42, 0.25);
  }
  #shPwaInstallBtn {
    border: none;
    background: #38bdf8;
    color: #0f172a;
    font-weight: 800;
    font-size: 0.82rem;
    padding: 6px 11px;
    border-radius: 999px;
    cursor: pointer;
  }
  #shPwaCloseBtn {
    border: none;
    background: transparent;
    color: #cbd5e1;
    font-size: 1rem;
    font-weight: 700;
    cursor: pointer;
    padding: 0 4px;
  }
</style>
<div id="shPwaInstallBar" class="no-print" role="region" aria-label="Install Shop House App">
  <span>Install Shop House</span>
  <button type="button" id="shPwaInstallBtn">Install</button>
  <button type="button" id="shPwaCloseBtn" aria-label="Close">x</button>
</div>
<script>
(function () {
  if ("serviceWorker" in navigator) {
    window.addEventListener("load", function () {
      navigator.serviceWorker.register("/sw.js", { scope: "/" }).then(function (reg) {
        reg.addEventListener("updatefound", function () {
          var nw = reg.installing;
          if (!nw) return;
          nw.addEventListener("statechange", function () {
            if (nw.state === "installed" && navigator.serviceWorker.controller) {
              nw.postMessage({ type: "SKIP_WAITING" });
            }
          });
        });
      }).catch(function () {});
    });
  }

  var deferredPrompt = null;
  var bar = document.getElementById("shPwaInstallBar");
  var btn = document.getElementById("shPwaInstallBtn");
  var closeBtn = document.getElementById("shPwaCloseBtn");

  function isStandalone() {
    return (window.matchMedia && window.matchMedia("(display-mode: standalone)").matches) || window.navigator.standalone === true;
  }

  window.addEventListener("beforeinstallprompt", function (e) {
    e.preventDefault();
    if (isStandalone()) return;
    try {
      if (sessionStorage.getItem("sh_pwa_dismissed") === "1") return;
    } catch (err) {}
    deferredPrompt = e;
    if (bar) bar.style.display = "flex";
  });

  if (btn) {
    btn.addEventListener("click", async function () {
      if (!deferredPrompt) return;
      deferredPrompt.prompt();
      try { await deferredPrompt.userChoice; } catch (err) {}
      deferredPrompt = null;
      if (bar) bar.style.display = "none";
    });
  }

  if (closeBtn) {
    closeBtn.addEventListener("click", function () {
      try { sessionStorage.setItem("sh_pwa_dismissed", "1"); } catch (err) {}
      if (bar) bar.style.display = "none";
    });
  }

  window.addEventListener("appinstalled", function () {
    deferredPrompt = null;
    if (bar) bar.style.display = "none";
  });
})();
</script>
"""


def init_pwa(app):
    """Serve /manifest.json, /sw.js, /offline.html from root and inject PWA tags."""
    if app.extensions.get("sh_pwa_initialized"):
        return
    app.extensions["sh_pwa_initialized"] = True
    static_dir = os.path.join(app.root_path, "static")

    def _serve_pwa_files():
        p = request.path
        if p == "/manifest.json" and os.path.isfile(os.path.join(static_dir, "manifest.json")):
            resp = send_from_directory(static_dir, "manifest.json", mimetype="application/manifest+json")
            resp.headers["Cache-Control"] = "no-cache"
            return resp
        if p == "/sw.js" and os.path.isfile(os.path.join(static_dir, "sw.js")):
            resp = send_from_directory(static_dir, "sw.js", mimetype="application/javascript")
            resp.headers["Service-Worker-Allowed"] = "/"
            resp.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
            return resp
        if p == "/offline.html" and os.path.isfile(os.path.join(static_dir, "offline.html")):
            resp = send_from_directory(static_dir, "offline.html", mimetype="text/html")
            resp.headers["Cache-Control"] = "no-cache"
            return resp
        return None

    def _inject_pwa_tags(response):
        try:
            if (
                request.method != "GET"
                or response.status_code != 200
                or response.direct_passthrough
                or response.headers.get("Content-Encoding")
                or request.path in ("/offline.html", "/manifest.json", "/sw.js")
            ):
                return response
            ct = (response.content_type or "").lower()
            if not ct.startswith("text/html"):
                return response

            html = response.get_data(as_text=True)
            low = html.lower()
            changed = False

            if 'rel="manifest"' not in low and "rel='manifest'" not in low:
                new_html, n1 = re.subn(
                    r"</head\s*>",
                    lambda m: _PWA_HEAD_HTML + m.group(0),
                    html,
                    count=1,
                    flags=re.I,
                )
                if n1:
                    html = new_html
                    changed = True

            if "serviceworker.register" not in low and "shpwainstallbar" not in low:
                new_html, n2 = re.subn(
                    r"</body\s*>",
                    lambda m: _PWA_FOOT_HTML + m.group(0),
                    html,
                    count=1,
                    flags=re.I,
                )
                if n2:
                    html = new_html
                    changed = True

            if changed:
                response.set_data(html)
        except Exception:
            return response
        return response

    app.before_request(_serve_pwa_files)
    app.after_request(_inject_pwa_tags)

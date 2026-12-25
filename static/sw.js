const CACHE_VERSION = "shophouse-pwa-v1";
const SHELL_CACHE = "sh-shell-" + CACHE_VERSION;
const IMG_CACHE = "sh-img-" + CACHE_VERSION;
const PAGE_CACHE = "sh-page-" + CACHE_VERSION;

const OFFLINE_URL = "/offline.html";
const MAX_IMAGES = 100;
const MAX_PAGES = 25;

const PRECACHE_URLS = [
  "/offline.html",
  "/manifest.json",
  "/static/icons/icon-192.png",
  "/static/icons/icon-512.png",
  "/static/icons/icon-512-maskable.png",
  "/static/icons/apple-touch-icon.png"
];

const LIVE_PREFIXES = [
  "/login",
  "/logout",
  "/register",
  "/dashboard",
  "/approval",
  "/offers/my",
  "/offers/add",
  "/offers/edit",
  "/offers/toggle",
  "/offers/delete",
  "/add_item",
  "/edit_item",
  "/item_add_photos",
  "/item_delete_photo",
  "/update_item_quick",
  "/toggle_flag",
  "/toggle_item",
  "/update_qty",
  "/delete_item",
  "/qr",
  "/barcode",
  "/api",
  "/health",
  "/set_lang"
];

function isLivePath(pathname) {
  return LIVE_PREFIXES.some(
    (prefix) => pathname === prefix || pathname.startsWith(prefix + "/")
  );
}

async function trimCache(cacheName, maxItems) {
  const cache = await caches.open(cacheName);
  const keys = await cache.keys();
  while (keys.length > maxItems) {
    const oldest = keys.shift();
    if (oldest) await cache.delete(oldest);
  }
}

async function cacheFirstStatic(request) {
  const cache = await caches.open(SHELL_CACHE);
  const cached = await cache.match(request);
  if (cached) return cached;
  const response = await fetch(request);
  if (response && response.ok && response.type === "basic" && !response.redirected) {
    cache.put(request, response.clone()).catch(() => {});
  }
  return response;
}

async function staleWhileRevalidate(request, cacheName) {
  const cache = await caches.open(cacheName);
  const cached = await cache.match(request);
  const netPromise = fetch(request)
    .then((response) => {
      if (response && response.ok && response.type === "basic" && !response.redirected) {
        cache.put(request, response.clone()).catch(() => {});
      }
      return response;
    })
    .catch(() => null);

  if (cached) return cached;
  const net = await netPromise;
  return net || new Response("Offline", { status: 503 });
}

async function cacheFirstImage(request) {
  const cache = await caches.open(IMG_CACHE);
  const cached = await cache.match(request);
  if (cached) return cached;
  try {
    const response = await fetch(request);
    if (response && (response.ok || response.type === "opaque")) {
      cache.put(request, response.clone())
        .then(() => trimCache(IMG_CACHE, MAX_IMAGES))
        .catch(() => {});
    }
    return response;
  } catch (err) {
    return new Response("", { status: 504, statusText: "Image offline" });
  }
}

async function networkFirstPage(request) {
  try {
    const response = await fetch(request);
    if (response && response.ok && response.type === "basic" && !response.redirected) {
      const cc = (response.headers.get("Cache-Control") || "").toLowerCase();
      if (!cc.includes("no-store") && !cc.includes("private")) {
        const cache = await caches.open(PAGE_CACHE);
        cache.put(request, response.clone())
          .then(() => trimCache(PAGE_CACHE, MAX_PAGES))
          .catch(() => {});
      }
    }
    return response;
  } catch (err) {
    const cached = await caches.match(request);
    if (cached) return cached;
    const offline = await caches.match(OFFLINE_URL);
    return (
      offline ||
      new Response("You are offline. Please check your internet connection.", {
        status: 503,
        headers: { "Content-Type": "text/plain; charset=utf-8" }
      })
    );
  }
}

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(SHELL_CACHE).then(async (cache) => {
      await Promise.allSettled(
        PRECACHE_URLS.map((url) =>
          cache.add(new Request(url, { cache: "reload" })).catch(() => {})
        )
      );
    }).then(() => self.skipWaiting())
  );
});

self.addEventListener("activate", (event) => {
  const keep = new Set([SHELL_CACHE, IMG_CACHE, PAGE_CACHE]);
  event.waitUntil(
    caches.keys()
      .then((names) =>
        Promise.all(
          names
            .filter((name) => name.startsWith("sh-") && !keep.has(name))
            .map((name) => caches.delete(name))
        )
      )
      .then(() => self.clients.claim())
  );
});

self.addEventListener("message", (event) => {
  if (!event.data) return;
  if (event.data.type === "SKIP_WAITING") {
    self.skipWaiting();
  }
  if (event.data.type === "CLEAR_CACHE") {
    event.waitUntil(
      caches.keys().then((names) =>
        Promise.all(names.filter((n) => n.startsWith("sh-")).map((n) => caches.delete(n)))
      )
    );
  }
});

self.addEventListener("fetch", (event) => {
  const req = event.request;
  if (req.method !== "GET") return;
  if (req.headers.has("range")) return;

  let url;
  try {
    url = new URL(req.url);
  } catch (e) {
    return;
  }
  if (url.protocol !== "http:" && url.protocol !== "https:") return;

  if (url.hostname === "res.cloudinary.com" || url.hostname.endsWith(".cloudinary.com")) {
    event.respondWith(cacheFirstImage(req));
    return;
  }

  if (url.origin !== self.location.origin) return;

  const pathname = url.pathname;
  if (pathname === "/sw.js") return;

  if (pathname === "/manifest.json") {
    event.respondWith(staleWhileRevalidate(req, SHELL_CACHE));
    return;
  }

  if (pathname === OFFLINE_URL || pathname.startsWith("/static/")) {
    event.respondWith(cacheFirstStatic(req));
    return;
  }

  if (isLivePath(pathname)) {
    if (req.mode === "navigate") {
      event.respondWith(
        fetch(req).catch(async () => {
          const offline = await caches.match(OFFLINE_URL);
          return (
            offline ||
            new Response("Offline - reconnect to manage inventory.", {
              status: 503,
              headers: { "Content-Type": "text/plain; charset=utf-8" }
            })
          );
        })
      );
    }
    return;
  }

  if (req.mode === "navigate") {
    event.respondWith(networkFirstPage(req));
    return;
  }
});

/* Librotheca — Service Worker (PWA + caché ligera de shell/portadas) */
const CACHE_NAME = "librotheca-shell-v10";
const SHELL_URLS = [
  "/",
  "/manifest.json",
  "/static/styles.css",
  "/static/app.js",
  "/static/features.js",
  "/static/analytics.js",
  "/static/icon.svg",
  "/static/vendor/chart.umd.min.js",
  "/static/vendor/echarts.min.js",
];

self.addEventListener("install", event => {
  event.waitUntil(
    caches.open(CACHE_NAME)
      .then(cache => Promise.all(
        SHELL_URLS.map(u =>
          fetch(u, { cache: "no-cache", credentials: "same-origin" })
            .then(res => (res && res.ok ? cache.put(u, res) : null))
            .catch(() => {})
        )
      ))
      .then(() => self.skipWaiting())
  );
});

self.addEventListener("activate", event => {
  event.waitUntil(
    caches.keys()
      .then(keys => Promise.all(keys.filter(k => k !== CACHE_NAME).map(k => caches.delete(k))))
      .then(() => self.clients.claim())
  );
});

self.addEventListener("fetch", event => {
  const req = event.request;
  if (req.method !== "GET") return;
  const url = new URL(req.url);
  if (url.origin !== self.location.origin) return;

  // Never cache auth endpoints or mutable API responses
  if (url.pathname.startsWith("/api/")) {
    return;
  }

  // Network-first (bypassing stale HTTP cache) for HTML & JS/CSS so local updates appear immediately
  if (url.pathname === "/" || url.pathname.startsWith("/static/")) {
    event.respondWith(
      fetch(url.href, { cache: "no-cache", credentials: "same-origin" })
        .then(res => {
          if (res && res.ok) {
            const copy = res.clone();
            caches.open(CACHE_NAME).then(c => c.put(url.pathname, copy)).catch(() => {});
          }
          return res;
        })
        .catch(() => caches.match(req, { ignoreSearch: true }))
    );
    return;
  }

  // Stale-while-revalidate for cover images (only if authenticated / 200)
  if (url.pathname.startsWith("/assets/covers/")) {
    event.respondWith(
      caches.match(req).then(cached => {
        const net = fetch(req).then(res => {
          if (res && res.ok) {
            const copy = res.clone();
            caches.open(CACHE_NAME).then(c => c.put(req, copy)).catch(() => {});
          }
          return res;
        }).catch(() => cached);
        return cached || net;
      })
    );
  }
});

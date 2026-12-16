/* Librotheca — Service Worker (PWA + caché ligera de archivos estáticos) */
const CACHE_NAME = "librotheca-shell-v27";
const SHELL_URLS = [
  "/",
  "/manifest.json",
  "/static/styles.css",
  "/static/app.js",
  "/static/users.js",
  "/static/wrapped.js",
  "/static/year.js",
  "/static/home.js",
  "/static/bookdive.js",
  "/static/features.js",
  "/static/analytics.js",
  "/static/icon.svg",
  "/static/favicon.svg",
  "/static/vendor/fonts/fonts.css",
];

self.addEventListener("install", event => {
  event.waitUntil(
    caches.open(CACHE_NAME)
      .then(cache => Promise.all(
        SHELL_URLS.map(u =>
          fetch(u, { cache: "no-cache", credentials: "same-origin" })
            .then(res => (res && res.status === 200 ? cache.put(u, res) : null))
            .catch(() => {})
        )
      ))
      .then(() => self.skipWaiting())
  );
});

self.addEventListener("activate", event => {
  event.waitUntil(
    caches.keys()
      .then(keys => Promise.all(keys.filter(k => k.startsWith("librotheca-shell-") && k !== CACHE_NAME).map(k => caches.delete(k))))
      .then(() => self.clients.claim())
  );
});

self.addEventListener("fetch", event => {
  const req = event.request;
  if (req.method !== "GET") return;
  const url = new URL(req.url);
  if (url.origin !== self.location.origin) return;

  // Never cache auth endpoints, user covers, or mutable API responses
  if (url.pathname.startsWith("/api/") || url.pathname.startsWith("/assets/")) {
    return;
  }

  // Immutable vendor assets (fonts, ECharts, Chart.js): cache-first to avoid re-downloading/rewriting 1.2+ MB on every load
  if (url.pathname.startsWith("/static/vendor/")) {
    event.respondWith(
      caches.open(CACHE_NAME).then(cache =>
        cache.match(url.pathname).then(cached => {
          if (cached) return cached;
          return fetch(req, { credentials: "same-origin" })
            .then(res => {
              if (res && res.status === 200) {
                cache.put(url.pathname, res.clone()).catch(() => {});
              }
              return res;
            })
            .catch(() => new Response("", { status: 503 }));
        })
      )
    );
    return;
  }

  // Network-first for HTML, manifest & app JS/CSS so local updates appear immediately
  if (
    url.pathname === "/" ||
    url.pathname === "/index.html" ||
    url.pathname === "/manifest.json" ||
    url.pathname.startsWith("/static/")
  ) {
    const cacheKey = url.pathname === "/index.html" ? "/" : url.pathname;
    event.respondWith(
      fetch(url.href, { cache: "no-cache", credentials: "same-origin" })
        .then(res => {
          if (res && res.status === 200) {
            const copy = res.clone();
            caches.open(CACHE_NAME).then(c => c.put(cacheKey, copy)).catch(() => {});
          }
          return res;
        })
        .catch(() =>
          caches.match(cacheKey, { ignoreSearch: true })
            .then(hit => hit || new Response("", { status: 503 }))
        )
    );
    return;
  }
});

const CACHE = "railway-ai-v1.4.4";
const STATIC = [
  "/",
  "/static/styles.css",
  "/static/app.js",
  "/static/manifest.webmanifest",
  "/static/icon.svg",
];

self.addEventListener("install", (event) => {
  event.waitUntil(caches.open(CACHE).then((cache) => cache.addAll(STATIC)));
  self.skipWaiting();
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys().then((keys) =>
      Promise.all(keys.filter((key) => key !== CACHE).map((key) => caches.delete(key)))
    )
  );
  self.clients.claim();
});

self.addEventListener("fetch", (event) => {
  const url = new URL(event.request.url);
  if (url.pathname === "/video_feed" || url.pathname.startsWith("/api/")) {
    return;
  }
  // Network-first: file UI baru langsung dipakai, cache hanya cadangan offline.
  event.respondWith(
    fetch(event.request)
      .then((respon) => {
        if (respon.ok && url.origin === location.origin && event.request.method === "GET") {
          const salinan = respon.clone();
          caches.open(CACHE).then((cache) => cache.put(event.request, salinan));
        }
        return respon;
      })
      .catch(() => caches.match(event.request))
  );
});

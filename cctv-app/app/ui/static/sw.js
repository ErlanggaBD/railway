const CACHE = "railway-ai-v1.4.0";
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
  const jaringan = fetch(event.request)
    .then((respon) => {
      if (respon.ok && url.origin === location.origin) {
        const salinan = respon.clone();
        caches.open(CACHE).then((cache) => cache.put(event.request, salinan));
      }
      return respon;
    });

  if (event.request.mode === "navigate") {
    event.respondWith(jaringan.catch(() => caches.match(event.request)));
    return;
  }
  event.respondWith(caches.match(event.request).then((cached) => cached || jaringan));
});

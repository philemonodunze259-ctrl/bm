/* BibleMessage service worker: opens instantly, and keeps the last headlines for offline reading. */
const SHELL = "biblemessage-shell-v6";
const FILES = ["./", "index.html", "logo.svg", "logo-white.svg", "favicon.svg", "plane.svg", "manifest.webmanifest", "icons/biblemessage-192.png"];

self.addEventListener("install", e => {
  e.waitUntil(caches.open(SHELL).then(c => Promise.all(FILES.map(f => c.add(f).catch(() => {})))).then(() => self.skipWaiting()));
});
self.addEventListener("activate", e => {
  e.waitUntil(caches.keys().then(keys => Promise.all(keys.filter(k => k !== SHELL).map(k => caches.delete(k)))).then(() => self.clients.claim()));
});
self.addEventListener("fetch", e => {
  const req = e.request;
  if (req.method !== "GET" || new URL(req.url).origin !== location.origin) return;
  const fresh = /scripture\.json|feeds\/|index\.html|\/$/.test(req.url) || req.mode === "navigate";
  e.respondWith((async () => {
    const cache = await caches.open(SHELL);
    if (fresh) {                       // pages and verses: network first, cached copy when offline
      try { const res = await fetch(req); if (res.ok) cache.put(req, res.clone()); return res; }
      catch (err) { return (await cache.match(req)) || Response.error(); }
    }
    const hit = await cache.match(req);  // everything else: cached copy, refreshed in the background
    const net = fetch(req).then(res => { if (res.ok) cache.put(req, res.clone()); return res; }).catch(() => hit);
    return hit || net;
  })());
});

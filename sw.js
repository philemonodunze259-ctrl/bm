/* BibleMessage service worker: opens instantly, and keeps the last headlines for offline reading. */
const SHELL = "biblemessage-shell-v10";
const FILES = ["./", "index.html", "logo.svg", "logo-white.svg", "favicon.svg", "plane.svg", "manifest.webmanifest", "icons/biblemessage-192.png", "icons/notification-badge.png"];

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

/* ---------- push notifications ----------
   The Worker sends { title, body, url, tag }. The url is the exact post (#post=<id>),
   so tapping the notification opens that passage. */
self.addEventListener("push", e => {
  let d = {};
  try { d = e.data ? e.data.json() : {}; }
  catch (err) { d = { body: e.data ? e.data.text() : "" }; }
  e.waitUntil(self.registration.showNotification(d.title || "BibleMessage", {
    body: d.body || "",
    icon: "icons/biblemessage-192.png",
    badge: "icons/notification-badge.png",
    tag: d.tag || undefined,
    timestamp: d.timestamp || Date.now(),
    data: { url: d.url || "", postId: d.postId || "" }
  }));
});

self.addEventListener("notificationclick", e => {
  e.notification.close();
  const scope = self.registration.scope;
  let target = scope;
  try {
    const u = new URL((e.notification.data && e.notification.data.url) || scope, scope);
    if (u.origin === new URL(scope).origin) target = u.href;      // only ever open this site
  } catch (err) {}
  e.waitUntil((async () => {
    const wins = await self.clients.matchAll({ type: "window", includeUncontrolled: true });
    const open = wins.find(c => new URL(c.url).origin === new URL(scope).origin);
    if (open) {
      try { await open.focus(); } catch (err) {}
      const hash = new URL(target).hash;
      open.postMessage({ type: "bm-open", hash });               // the page jumps to the post
      if (open.navigate) { try { await open.navigate(target); } catch (err) {} }
      return;
    }
    return self.clients.openWindow(target);
  })());
});

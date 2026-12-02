// NammaPrayana offline support (service worker).
//
// Underground stations (KR Market, Chickpete, Majestic…) have poor signal, so the app must keep
// working without a connection:
//   * Online:  every request goes to the server first, so you always see the latest version.
//              A copy of each answer is kept on the phone.
//   * Offline: the saved copy is used: the app, the station list, the timetable and the last
//              crowd forecast all still open.
// Only this site's own GET requests are saved. Logins, reports and anything sent to the server
// are never cached. Bump VERSION to clear old copies after a big change.
const VERSION = "np-v2";
const SHELL = [
  "/app",
  "/static/app/app.js", "/static/app/store.js", "/static/app/icons.js", "/static/app/i18n.js",
  "/static/app/festivals.js", "/static/app/firebase-config.js", "/static/app/network.js", "/static/app/manifest.json",
  "/static/app/icon.svg", "/static/app/icon-192.png", "/static/app/icon-512.png",
  "/api/meta", "/api/net/timetable",
];
// never cache: dev tools, simulator controls, data posts, demo logins
const SKIP = ["/__dev/", "/api/sim/", "/api/feed/", "/api/demo/", "/api/staff/", "/api/app/version"];

self.addEventListener("install", e => {
  e.waitUntil(caches.open(VERSION).then(c =>
    Promise.all(SHELL.map(u => c.add(u).catch(() => null)))     // one missing file must not block install
  ).then(() => self.skipWaiting()));
});

self.addEventListener("activate", e => {
  e.waitUntil(caches.keys().then(keys => Promise.all(keys.filter(k => k !== VERSION).map(k => caches.delete(k))))
    .then(() => self.clients.claim()));
});

const TIMEOUT_MS = 6000;   // on a very weak signal, fall back to the saved copy after this long

self.addEventListener("fetch", e => {
  const req = e.request;
  if (req.method !== "GET") return;
  const url = new URL(req.url);
  if (url.origin !== location.origin || SKIP.some(p => url.pathname.startsWith(p))) return;
  e.respondWith(networkFirst(req, url));
});

async function networkFirst(req, url) {
  const cache = await caches.open(VERSION);
  // pages opened with a #hash or ?query share one saved copy of the page itself
  const key = req.mode === "navigate" ? url.pathname : req;
  try {
    const res = await withTimeout(fetch(req), TIMEOUT_MS);
    if (res.ok && res.type === "basic") cache.put(key, res.clone());
    return res;
  } catch (err) {
    const hit = await cache.match(key, {ignoreSearch: req.mode === "navigate"});
    if (hit) return hit;
    if (req.mode === "navigate") {
      const shell = await cache.match("/app");
      if (shell) return shell;
    }
    return new Response(JSON.stringify({detail: "offline"}), {status: 503, headers: {"Content-Type": "application/json"}});
  }
}

function withTimeout(p, ms) {
  return new Promise((resolve, reject) => {
    const t = setTimeout(() => reject(new Error("timeout")), ms);
    p.then(r => { clearTimeout(t); resolve(r); }, e => { clearTimeout(t); reject(e); });
  });
}

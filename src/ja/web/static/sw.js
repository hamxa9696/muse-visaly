// Visaly service worker: the app shell works offline-first; data (/api) always goes to Visaly on this computer.
// Bump SHELL whenever the shell changes, so an old cached shell is dropped on activate.
const SHELL = "visaly-shell-v3";
const ASSETS = "visaly-assets-v1";
const ASSET_LIMIT = 60;  // hashed chunks from old builds are pruned, not kept forever

async function pruneAssets() {
  const cache = await caches.open(ASSETS);
  const keys = await cache.keys();
  // Oldest first: each new build's chunks push the previous build's out.
  for (const key of keys.slice(0, Math.max(0, keys.length - ASSET_LIMIT))) {
    await cache.delete(key);
  }
}

self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(SHELL).then((c) => c.addAll(["/", "/manifest.webmanifest", "/icon.svg"])));
  self.skipWaiting();
});
self.addEventListener("activate", (e) => {
  e.waitUntil((async () => {
    const keys = await caches.keys();
    await Promise.all(keys.filter((k) => k !== SHELL && k !== ASSETS).map((k) => caches.delete(k)));
    await pruneAssets();
    await self.clients.claim();
  })());
});
self.addEventListener("fetch", (e) => {
  const url = new URL(e.request.url);
  if (e.request.method !== "GET" || url.origin !== location.origin || url.pathname.startsWith("/api")) return;
  if (url.pathname.startsWith("/assets/")) {
    // content-hashed files never change: cache first, prune as we go
    e.respondWith(caches.match(e.request).then((hit) => hit || fetch(e.request).then((res) => {
      if (res.ok) {
        const copy = res.clone();
        e.waitUntil(caches.open(ASSETS)
          .then((c) => c.put(e.request, copy))
          .then(pruneAssets));
      }
      return res;
    })));
    return;
  }
  // pages: network first, fall back to the cached shell when Visaly is not running
  e.respondWith(fetch(e.request).then((res) => {
    if (e.request.mode === "navigate" && res.ok) { const copy = res.clone(); caches.open(SHELL).then((c) => c.put("/", copy)); }
    return res;
  }).catch(() => caches.match(e.request).then((hit) => hit || caches.match("/"))));
});

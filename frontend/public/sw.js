// Cache only explicitly public static files. Never cache pages or API responses.
const cacheName = 'firstgear-static-3';
const publicFiles = ['/offline.html', '/manifest.webmanifest', '/mark.svg', '/icon-180.png', '/icon-192.png', '/icon-512.png'];
self.addEventListener('install', e => e.waitUntil(caches.open(cacheName).then(c => c.addAll(publicFiles))));
self.addEventListener('activate', e => e.waitUntil((async () => {
  for (const key of await caches.keys()) {
    if ((key.startsWith('firstgear-offline-') || key.startsWith('firstgear-static-')) && key !== cacheName) await caches.delete(key);
  }
  await self.clients.claim();
})()));
self.addEventListener('message', e => { if (e.data === 'activate') e.waitUntil(self.skipWaiting()); });
self.addEventListener('fetch', e => {
  const url = new URL(e.request.url);
  if (e.request.method !== 'GET' || url.origin !== location.origin) return;
  if (e.request.mode === 'navigate') {
    if (/^\/(api|health)(\/|$)/.test(url.pathname)) return;
    e.respondWith(fetch(e.request).catch(() => caches.match('/offline.html')));
    return;
  }
  if (url.search || !(publicFiles.includes(url.pathname) || /^\/assets\/[\w.-]+\.(js|css|woff2?|png|svg)$/.test(url.pathname))) return;
  e.respondWith(caches.open(cacheName).then(async cache => {
    const cached = await cache.match(e.request);
    if (cached) return cached;
    const response = await fetch(e.request);
    if (response.ok && response.type === 'basic') await cache.put(e.request, response.clone());
    return response;
  }));
});

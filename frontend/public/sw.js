// The only cached response is public, contains no executable code or account data.
const cacheName = 'firstgear-offline-2';
self.addEventListener('install', e => e.waitUntil(caches.open(cacheName).then(c => c.add('/offline.html'))));
self.addEventListener('activate', e => e.waitUntil((async () => {
  for (const key of await caches.keys()) {
    if (key.startsWith('firstgear-offline-') && key !== cacheName) await caches.delete(key);
  }
  await self.clients.claim();
})()));
self.addEventListener('message', e => {
  if (e.data === 'activate') e.waitUntil(self.skipWaiting());
});
self.addEventListener('fetch', e => {
  if (e.request.mode !== 'navigate' || e.request.method !== 'GET') return;
  const url = new URL(e.request.url);
  if (url.origin !== location.origin || /^\/(api|health)\//.test(url.pathname)) return;
  e.respondWith(fetch(e.request).catch(() => caches.match('/offline.html')));
});

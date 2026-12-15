const CACHE = 'campusmatch-offline-v1';
const OFFLINE = '/static/mobile-offline.html';
self.addEventListener('install', event => event.waitUntil(
  caches.open(CACHE).then(cache => cache.add(OFFLINE)).then(() => self.skipWaiting())
));
self.addEventListener('activate', event => event.waitUntil((async () => {
  for (const key of await caches.keys())
    if (key.startsWith('campusmatch-offline-') && key !== CACHE) await caches.delete(key);
  await self.clients.claim();
})()));
self.addEventListener('fetch', event => {
  const r = event.request;
  if (r.method !== 'GET' || r.mode !== 'navigate' || new URL(r.url).origin !== location.origin) return;
  event.respondWith(fetch(r).catch(async () =>
    (await caches.match(OFFLINE,{cacheName:CACHE})) || Response.error()));
});

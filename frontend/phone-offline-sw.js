// Only the data-free offline entry and its static files may be cached.
// All other requests, including authorization failures, go to the computer.
const cacheName = 'stella-phone-entry-v15';
const shell = '/phone-offline';
const files = [shell, '/static/color-theme.js?v=10', '/static/apex-design-tokens.css?v=4069aedb52d7d507',
  '/manifest.webmanifest?v=stella-phone-2', '/apple-touch-icon-180x180.png', '/apple-touch-icon.png',
  '/app-icon-192.png?v=stella-phone-2', '/app-icon-512.png?v=stella-phone-2',
  '/static/phone-offline-ui.js?v=7', '/static/phone-offline.css?v=3', '/static/phone-offline.js?v=9',
  '/static/phone-sync-refresh.js?v=8'];

self.addEventListener('install', event => event.waitUntil((async () => {
  const cache = await caches.open(cacheName);
  await cache.addAll(files.map(path => new Request(path, { cache: 'reload', credentials: 'same-origin' })));
  await self.skipWaiting();
})()));
self.addEventListener('activate', event => event.waitUntil((async () => {
  for (const name of await caches.keys()) {
    if (name.startsWith('stella-phone-entry-') && name !== cacheName) await caches.delete(name);
  }
  await self.clients.claim();
})()));
self.addEventListener('fetch', event => {
  const request = event.request;
  const url = new URL(request.url);
  if (url.origin !== self.location.origin || request.method !== 'GET') return;
  // A user-initiated check in a separate window must show the browser's
  // actual connection result, not a second copy of the cached workspace.
  if (url.pathname === '/' && url.search === '?phone-check=1') return;
  if (request.mode === 'navigate' && request.destination === 'document' &&
      ['/', '/case-manager', shell].includes(url.pathname)) {
    event.respondWith((async () => {
      const controller = new AbortController();
      const timer = setTimeout(() => controller.abort(), 5000);
      try {
        return await fetch(request, { signal: controller.signal });
      } catch {
        return (await caches.open(cacheName)).match(shell);
      } finally {
        clearTimeout(timer);
      }
    })());
  } else if (files.slice(1).includes(url.pathname + url.search)) {
    event.respondWith(caches.open(cacheName).then(async cache => (await cache.match(request)) || fetch(request)));
  }
});

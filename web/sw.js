// Built with a list of the versioned app assets. Model files live in IndexedDB.
const cacheName = 'splatcam-shell-' + '__BUILD_ID__'
const paths = new Set(__SHELL_FILES__)

self.addEventListener('install', event => {
  event.waitUntil(caches.open(cacheName).then(cache => cache.addAll([...paths])))
})

self.addEventListener('activate', event => {
  event.waitUntil((async () => {
    const keys = await caches.keys()
    await Promise.all(keys.filter(key => key.startsWith('splatcam-shell-') && key !== cacheName)
      .map(key => caches.delete(key)))
    await self.clients.claim()
  })())
})

self.addEventListener('fetch', event => {
  const request = event.request
  const url = new URL(request.url)
  if (request.method !== 'GET' || url.origin !== self.location.origin) return
  const page = request.mode === 'navigate' && /^\/(?:library|jobs\/[\w-]+(?:\/view)?)?$/.test(url.pathname)
  const path = page ? '/index.html' : url.pathname
  if (!paths.has(path)) return
  event.respondWith(caches.open(cacheName).then(async cache => (await cache.match(path)) || fetch(request)))
})

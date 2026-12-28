/* NSE Pulse service worker — the page itself comes from the network first (it names the
   current build's files); its assets are stale-while-revalidate.
   Never caches /api or /ws (live data). Hand-written (no build plugin). */
const CACHE = 'nsepulse-shell-v5'

self.addEventListener('install', () => self.skipWaiting())

self.addEventListener('activate', (e) => {
  e.waitUntil(
    (async () => {
      const keys = await caches.keys()
      const old = keys.filter((k) => k !== CACHE)
      await Promise.all(old.map((k) => caches.delete(k)))
      await self.clients.claim()
      // Tabs opened from an old cache may point at files that no longer exist.
      if (old.length) for (const tab of await self.clients.matchAll({ type: 'window' })) tab.navigate(tab.url)
    })(),
  )
})

const FONT_ORIGINS = ['https://fonts.googleapis.com', 'https://fonts.gstatic.com']

self.addEventListener('fetch', (e) => {
  const url = new URL(e.request.url)
  if (e.request.method !== 'GET' || url.pathname.startsWith('/api') || url.pathname.startsWith('/ws')) return
  if (url.origin !== self.location.origin && !FONT_ORIGINS.includes(url.origin)) return
  if (e.request.mode === 'navigate') {
    e.respondWith(
      caches.open(CACHE).then(async (cache) => {
        try {
          const res = await fetch(e.request, { cache: 'no-cache' })
          if (res.ok) cache.put(e.request, res.clone())
          return res
        } catch {
          return (await cache.match(e.request)) || Response.error()
        }
      }),
    )
    return
  }
  e.respondWith(
    caches.open(CACHE).then(async (cache) => {
      const cached = await cache.match(e.request)
      const network = fetch(e.request)
        .then((res) => {
          if (res && res.ok) cache.put(e.request, res.clone())
          return res
        })
        .catch(() => cached)
      return cached || network
    }),
  )
})

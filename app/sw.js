// Mitteilungen und Start ohne Netz. Die Oberfläche kommt immer zuerst frisch aus dem Netz.
const LAGER = 'afk-1'
self.addEventListener('install', () => self.skipWaiting())
self.addEventListener('activate', e => e.waitUntil(self.clients.claim()))
self.addEventListener('fetch', e => {
  const u = new URL(e.request.url)
  if (e.request.method !== 'GET' || u.origin !== location.origin || u.pathname.includes('/reels/')) return  // Videos laufen am Lager vorbei
  e.respondWith((async () => {
    const lager = await caches.open(LAGER)
    try {
      const r = await fetch(e.request, { cache: 'no-cache' })
      if (r.ok) await lager.put(u.pathname, r.clone())
      return r
    } catch (fehler) {
      const alt = await lager.match(u.pathname)
      if (alt) return alt
      throw fehler
    }
  })())
})
self.addEventListener('push', e => {
  let d = {}
  try { d = e.data.json() } catch {}
  const zahl = Number.isInteger(d.offen) && self.navigator.setAppBadge ? self.navigator.setAppBadge(d.offen).catch(() => {}) : null  // rote Zahl am App-Symbol
  e.waitUntil(Promise.all([zahl, self.registration.showNotification(d.titel || 'AFK App', { body: d.text || '', icon: 'icon-180.png', data: d.ziel || 'start' })]))
})
self.addEventListener('notificationclick', e => {
  e.notification.close()
  const ziel = ['start', 'plan', 'reels', 'zahlen'].includes(e.notification.data) ? e.notification.data : 'start'
  e.waitUntil((async () => {
    const offen = await self.clients.matchAll({ type: 'window' })
    if (offen[0]) { offen[0].postMessage({ ziel }); return offen[0].focus() }
    return self.clients.openWindow('./#' + ziel)
  })())
})

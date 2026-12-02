/* Nous Deux : fonctionnement hors-ligne. Les photos (d/*.bin) restent chiffrées dans le cache. */
const V = 'nd-v1';
const SHELL = ['./', 'index.html', 'manifest.webmanifest', 'kw.json',
  'icons/icon-192.png', 'icons/apple-touch-icon.png',
  'fonts/inter-tight-400.woff2', 'fonts/inter-tight-500.woff2', 'fonts/inter-tight-600.woff2',
  'fonts/space-grotesk-300.woff2', 'fonts/space-grotesk-400.woff2', 'fonts/space-grotesk-500.woff2'];
self.addEventListener('install', e => {
  e.waitUntil(caches.open(V).then(c => c.addAll(SHELL)).then(() => self.skipWaiting()));
});
self.addEventListener('activate', e => {
  e.waitUntil(caches.keys().then(ks => Promise.all(ks.filter(k => k !== V).map(k => caches.delete(k)))).then(() => self.clients.claim()));
});
function fresh(req) {
  return fetch(req).then(r => { if (r.ok) { const c = r.clone(); caches.open(V).then(x => x.put(req, c)); } return r; })
    .catch(() => caches.match(req, {ignoreSearch: true}).then(r => r || Response.error()));
}
self.addEventListener('fetch', e => {
  const req = e.request;
  if (req.method !== 'GET') return;
  const u = new URL(req.url);
  if (u.origin !== location.origin) return;
  const p = u.pathname;
  // page, liste des photos et clé : toujours la version la plus récente si on est en ligne
  if (req.mode === 'navigate' || p.endsWith('/') || p.endsWith('index.html') || p.endsWith('data.bin') || p.endsWith('kw.json') || p.endsWith('sw.js') || p.endsWith('.webmanifest')) {
    e.respondWith(fresh(req));
    return;
  }
  // photos chiffrées, polices, icônes : le cache d'abord
  e.respondWith(caches.match(req).then(r => r || fetch(req).then(res => {
    if (res.ok) { const c = res.clone(); caches.open(V).then(x => x.put(req, c)); }
    return res;
  })));
});

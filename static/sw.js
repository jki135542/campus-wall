/* ============================================================
   Service Worker
   策略：
     - /api/*  一律走网络，不缓存（数据必须实时）
     - 页面与静态资源：网络优先，失败回退缓存（断网仍可打开）
   ============================================================ */

const CACHE = 'campus-wall-v8';

const PRECACHE = [
  '/',
  '/static/css/style.css',
  '/static/js/app.js',
  '/static/icons/icon.svg',
  '/static/icons/icon-192.png',
  '/static/icons/icon-512.png',
  '/manifest.json',
];

self.addEventListener('install', (event) => {
  event.waitUntil(
    caches.open(CACHE).then((cache) => cache.addAll(PRECACHE)).catch(() => undefined)
  );
  self.skipWaiting();
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys().then((keys) =>
      Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k)))
    )
  );
  self.clients.claim();
});

self.addEventListener('fetch', (event) => {
  const req = event.request;

  if (req.method !== 'GET') return;

  const url = new URL(req.url);

  // 跨域请求（如字体 CDN）：不拦截，交给浏览器
  if (url.origin !== self.location.origin) return;

  // 接口：永远走网络，不缓存
  if (url.pathname.startsWith('/api/')) return;

  // 其余：网络优先，失败回退缓存
  event.respondWith(
    fetch(req)
      .then((resp) => {
        if (resp && resp.status === 200 && resp.type === 'basic') {
          const copy = resp.clone();
          caches.open(CACHE).then((cache) => cache.put(req, copy)).catch(() => undefined);
        }
        return resp;
      })
      .catch(() =>
        caches.match(req).then((cached) => cached || caches.match('/'))
      )
  );
});

/* StudySync PWA Service Worker（V1.2.4）
   策略刻意保守：
   - /api/* 一律走网络、绝不缓存（数据必须实时；离线就让它失败，前端有重试 UI）
   - 静态资源 stale-while-revalidate：先给缓存的壳（秒开），后台悄悄更新下一版
   版本号 bump（CACHE 前缀）= 强制换缓存。 */
const CACHE = "studysync-v146";  // 发版必改：改名 = 强制换掉所有旧缓存（V1.2.5~1.2.7 漏 bump，老用户一直被 v124 旧壳伺候）
const SHELL = ["/", "/center/", "/tasks/", "/focus/", "/manifest.webmanifest", "/theme-boot.js"];

self.addEventListener("install", (e) => {
  e.waitUntil(
    caches.open(CACHE).then((c) => c.addAll(SHELL).catch(() => {})).then(() => self.skipWaiting()),
  );
});

self.addEventListener("activate", (e) => {
  e.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k))))
      .then(() => self.clients.claim()),
  );
});

self.addEventListener("fetch", (e) => {
  const url = new URL(e.request.url);
  if (e.request.method !== "GET" || url.pathname.startsWith("/api/")) return;
  // 只管同源静态资源；跨域（学习通链接等）不碰
  if (url.origin !== self.location.origin) return;
  e.respondWith(
    caches.open(CACHE).then(async (cache) => {
      const cached = await cache.match(e.request, { ignoreSearch: true });
      const fresh = fetch(e.request)
        .then((r) => {
          if (r.ok) cache.put(e.request, r.clone());
          return r;
        })
        .catch(() => undefined);
      return cached || (await fresh) || caches.match("/") || Response.error();
    }),
  );
});

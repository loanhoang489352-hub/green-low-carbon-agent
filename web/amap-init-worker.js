/* No cache, no messages, and no arbitrary URL proxying. */
let inactive = false;
self.addEventListener('install', event => event.waitUntil(self.skipWaiting()));
self.addEventListener('activate', event => event.waitUntil(self.clients.claim()));
self.addEventListener('fetch', event => {
    const request = event.request, url = new URL(request.url);
    if (inactive || request.method !== 'GET' || url.origin !== 'https://jsapi.amap.com' ||
        url.pathname !== '/web/init' || url.username || url.password ||
        [...url.searchParams.keys()].some(key => key !== 'key')) return;
    event.respondWith((async () => {
        try {
            const response = await fetch(new URL('/api/map/sdk-init', self.location.origin), {
                credentials: 'omit', cache: 'no-store', redirect: 'error'
            });
            if (response.status === 404) {
                inactive = true;
                await self.registration.unregister();
            }
            if (response.ok) return response;
        } catch (_) { /* The original SDK path remains the fallback. */ }
        return fetch(request);
    })());
});

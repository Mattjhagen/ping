const CACHE = "ping-shell-v2";
const SHELL = ["/","/app.css","/app.js","/manifest.webmanifest","/icons/favicon.svg","/icons/favicon-32.png","/icons/ping-192.png","/icons/ping-512.png"];
self.addEventListener("install",(event) => {
  event.waitUntil(caches.open(CACHE).then((cache) => cache.addAll(SHELL)).then(() => self.skipWaiting()));
});
self.addEventListener("activate",(event) => {
  event.waitUntil(caches.keys().then((keys) => Promise.all(keys.filter((key) => key !== CACHE).map((key) => caches.delete(key)))).then(() => self.clients.claim()));
});
self.addEventListener("fetch",(event) => {
  const request = event.request;
  const url = new URL(request.url);
  if (request.method !== "GET" || url.origin !== self.location.origin) return;
  if (url.pathname.startsWith("/api/") || url.pathname.startsWith("/terminal/")) return;
  if (url.pathname === "/" || url.pathname === "/index.html") {
    event.respondWith(fetch(request).then((response) => {
      const copy = response.clone();
      caches.open(CACHE).then((cache) => cache.put("/",copy));
      return response;
    }).catch(() => caches.match("/")));
    return;
  }
  event.respondWith(caches.match(request).then((cached) => cached || fetch(request)));
});

self.addEventListener("push",(event) => {
  let data = {title:"R510 connection alert",body:"Speedtest ping has failed three times.",url:"/?view=telemetry"};
  if (event.data) {
    try { data = {...data,...event.data.json()}; }
    catch (_) { data.body = event.data.text(); }
  }
  event.waitUntil(self.registration.showNotification(data.title,{
    body:data.body,
    icon:"/icons/ping-192.png",
    badge:"/icons/favicon-32.png",
    tag:data.tag || "r510-speedtest-alert",
    data:{url:data.url || "/?view=telemetry"}
  }));
});
self.addEventListener("notificationclick",(event) => {
  event.notification.close();
  const target = new URL(event.notification.data && event.notification.data.url || "/?view=telemetry",self.location.origin).href;
  event.waitUntil(self.clients.matchAll({type:"window",includeUncontrolled:true}).then((clients) => {
    const current = clients.find((client) => client.url.startsWith(self.location.origin));
    return current ? current.navigate(target).then(() => current.focus()) : self.clients.openWindow(target);
  }));
});

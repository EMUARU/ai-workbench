// Keeps the page itself (never the data) so that it opens at once, also while the laptop
// sleeps. The server puts a digest of all files in the name below: any change makes a new
// complete set, and the page (app.js, keepPage) switches to it in one step.
const CACHE = "panel-shell-__VERSION__";
const SHELL = ["./", "app.css", "app.js", "chat.js", "photos.js", "voice.js", "find.js", "kept.js", "files.js", "model.js", "draw.js", "private", "private.js", "manifest.webmanifest", "icon.svg", "icon-192.png"];

self.addEventListener("install", (e) => {
  const fresh = SHELL.map((name) => new Request(name, { cache: "reload" }));
  e.waitUntil(caches.open(CACHE).then((c) => c.addAll(fresh))); // all of them or none
});

self.addEventListener("message", (e) => {
  if (e.data === "use-new-version") self.skipWaiting();
});

self.addEventListener("activate", (e) => {
  e.waitUntil(caches.keys().then((all) => Promise.all(all.filter((k) => k.startsWith("panel-shell-") && k !== CACHE).map((k) => caches.delete(k)))).then(() => self.clients.claim()));
});

self.addEventListener("fetch", (e) => {
  const url = new URL(e.request.url);
  if (e.request.method === "POST" && url.origin === location.origin && url.href === new URL("share", self.registration.scope).href) return e.respondWith(take(e.request));
  if (e.request.method !== "GET" || url.origin !== location.origin || url.pathname.includes("/api/")) return;
  e.respondWith(caches.open(CACHE).then((c) => c.match(e.request, { ignoreSearch: true })).then((kept) => kept ?? fetch(e.request)));
});

/** Something shared from another app waits here until the page puts it in the text box.
 *  Nothing is sent by itself: any web page could post to this address too. */
async function take(request) {
  try {
    const kept = await caches.open("panel-shared");
    const all = await request.blob();
    // Far more than can be sent would only fill the phone: without it the page says that it cannot be read.
    await kept.put(`shared/${Date.now()}-${Math.random()}`, new Response(all.size > 100_000_000 ? "" : all, { headers: { "Content-Type": request.headers.get("Content-Type") } }));
  } catch {
    /* open the chat anyway */
  }
  return Response.redirect("./#chat", 303);
}

// SANDBOX SPIKE ONLY (offline facts, course-and-lab-shared issue 46).
// Option C: the runtime's own service worker, scoped to its version folder.
// It answers requests for this folder from the runtime's saved copy, if one
// exists, and sends everything else to the network. Saving is done by the
// runtime's frame page (frame.mjs), never by a course.
const REV = 'runtime-sw-1';
const SCOPE = new URL('./', self.location).href;
const VERSION = new URL(SCOPE).pathname.split('/').at(-2);
const CACHE = 'runtime-' + VERSION;
let stats;
const reset = () => { stats = {rev: REV, scope: SCOPE, fromCache: 0, toNetwork: 0, outsideScope: 0, fresh: 0, examples: []}; };
reset();

self.addEventListener('install', () => self.skipWaiting());
self.addEventListener('activate', (event) => event.waitUntil(self.clients.claim()));

self.addEventListener('fetch', (event) => {
  const url = new URL(event.request.url);
  const note = (kind) => { stats[kind]++; if (stats.examples.length < 12) stats.examples.push(kind + ' ' + url.pathname); };
  if (event.request.method !== 'GET' || !url.href.startsWith(SCOPE)) return note('outsideScope');
  if (url.searchParams.has('fresh')) return note('fresh');
  event.respondWith((async () => {
    const hit = await (await caches.open(CACHE)).match(url.origin + url.pathname);
    if (hit) { note('fromCache'); return hit; }
    note('toNetwork');
    return fetch(event.request);
  })());
});

self.addEventListener('message', (event) => {
  if (event.data?.cmd !== 'stats') return;
  event.ports[0]?.postMessage(stats);
  if (event.data.reset) reset();
});

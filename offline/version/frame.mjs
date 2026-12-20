// SANDBOX SPIKE ONLY (offline facts, course-and-lab-shared issue 46).
// Option C, route (a): the runtime runs in a same-origin frame at its own
// version path, so its own service worker sees every runtime fetch. The page
// that embeds the frame talks to it over a MessageChannel.
import * as lib from './offline-lib.mjs';

const base = new URL('./', import.meta.url).href;
const version = new URL(base).pathname.split('/').at(-2);
const CACHE = 'runtime-' + version;
const registration = navigator.serviceWorker.register('sw.js', {scope: './'})
  .then(() => navigator.serviceWorker.ready);
let files;
const list = async () => (files ??= (await lib.manifest(base)).files);

const handlers = {
  async hello() {
    let error = null;
    try { await Promise.race([registration, new Promise((_, r) => setTimeout(() => r(Error('ready timeout')), 8000))]); }
    catch (e) { error = String(e); }
    return {version, base, isolated: crossOriginIsolated, registrationError: error,
      controller: navigator.serviceWorker.controller?.scriptURL || null};
  },
  async save(args, progress) {
    const m = await lib.manifest(base);
    files = m.files;
    return {manifestSha256: m.sha256, ...await lib.save(CACHE, base, m.files, {by: 'runtime', progress})};
  },
  verify: async () => lib.verify(CACHE, base, await list()),
  tamper: async ({path}) => lib.tamper(CACHE, base, path),
  boot: () => lib.exercise(base),
  estimate: () => lib.estimate(),
  persist: () => lib.persist(),
  caches: () => lib.cacheSummary(),
  stats: ({reset} = {}) => lib.workerStats(navigator.serviceWorker.controller, reset),
  remove: () => caches.delete(CACHE),
  async status() {
    try {
      const response = await fetch(new URL('../status.json?fresh=1', base), {cache: 'no-store'});
      if (!response.ok) return {reachable: true, http: response.status};
      const all = await response.json();
      return {reachable: true, entry: all.versions?.[version] ?? null};
    } catch (error) {
      return {reachable: false, error: String(error)};
    }
  },
};

addEventListener('message', (event) => {
  if (event.origin !== location.origin || event.data?.type !== 'connect' || !event.ports[0]) return;
  const port = event.ports[0];
  port.onmessage = async ({data: {id, cmd, args}}) => {
    try {
      const result = await handlers[cmd](args || {}, (done, total) => port.postMessage({id, progress: [done, total]}));
      port.postMessage({id, ok: true, result});
    } catch (error) {
      port.postMessage({id, ok: false, error: String(error?.stack || error)});
    }
  };
  port.postMessage({id: 0, ok: true, result: 'connected'});
});
parent.postMessage({type: 'runtime-frame-ready', version}, location.origin);

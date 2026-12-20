// SANDBOX SPIKE ONLY (offline facts, course-and-lab-shared issue 46).
// Save, verify and boot helpers. The same file is served by the runtime
// sandbox (in each version folder) and by the course sandbox (per course).

const hex = (buffer) => Array.from(new Uint8Array(buffer), (b) => b.toString(16).padStart(2, '0')).join('');
export const sha256 = async (buffer) => hex(await crypto.subtle.digest('SHA-256', buffer));
const now = () => Math.round(performance.now());
performance.setResourceTimingBufferSize?.(10000);

// The manifest lists every file of the version folder: {path, bytes, sha256}.
export async function manifest(base) {
  const response = await fetch(new URL('offline-manifest.json?fresh=1', base), {cache: 'no-store'});
  if (!response.ok) throw Error('Manifest ' + response.status);
  const bytes = await response.arrayBuffer();
  return {sha256: await sha256(bytes), ...JSON.parse(new TextDecoder().decode(bytes))};
}

async function check(entry, buffer) {
  return buffer.byteLength === entry.bytes && await sha256(buffer) === entry.sha256;
}

// Save every file into one cache. A file already saved is reused only if it
// still verifies. Files are fetched with ?fresh=1 so that no service worker
// answers from a cache, and stored as decoded bytes with a marker header.
export async function save(cacheName, base, files, {by, concurrency = 6, progress} = {}) {
  const started = now();
  const cache = await caches.open(cacheName);
  const stats = {reused: 0, fetched: 0, refetchedBad: 0, decodedBytes: 0, encodedBytes: 0, errors: [], retries: []};
  let next = 0, done = 0;
  globalThis.__saveProgress = 0;
  async function one(entry) {
    const url = new URL(entry.path, base).href;
    const old = await cache.match(url);
    if (old) {
      if (await check(entry, await old.arrayBuffer())) { stats.reused++; return; }
      stats.refetchedBad++;
    }
    const fresh = url + '?fresh=1';
    let response;
    // Pages sometimes answers 503 under load: retry a few times before giving up.
    for (let attempt = 1; ; attempt++) {
      try {
        response = await fetch(fresh, {cache: 'no-store'});
        if (response.ok || response.status < 500 || attempt === 5) break;
        stats.retries.push(entry.path + ' ' + response.status);
      } catch (error) {
        if (attempt === 5) throw error;
        stats.retries.push(entry.path + ' ' + String(error.message || error).slice(0, 60));
      }
      await new Promise((resolve) => setTimeout(resolve, 500 * attempt));
    }
    if (!response.ok) throw Error(entry.path + ' ' + response.status);
    const buffer = await response.arrayBuffer();
    if (!await check(entry, buffer)) throw Error('Verification failed ' + entry.path);
    const timing = performance.getEntriesByName(fresh).at(-1);
    stats.encodedBytes += timing?.encodedBodySize || 0;
    stats.decodedBytes += buffer.byteLength;
    await cache.put(url, new Response(buffer, {headers: {
      'content-type': response.headers.get('content-type') || 'application/octet-stream',
      'x-saved-by': by, 'x-sha256': entry.sha256}}));
    stats.fetched++;
  }
  async function lane() {
    while (next < files.length) {
      const entry = files[next++];
      try { await one(entry); } catch (error) { stats.errors.push(String(error.message || error)); }
      globalThis.__saveProgress = ++done;
      progress?.(done, files.length);
    }
  }
  await Promise.all(Array.from({length: concurrency}, lane));
  return {...stats, errorCount: stats.errors.length, errors: stats.errors.slice(0, 8),
    retryCount: stats.retries.length, retries: stats.retries.slice(0, 8), files: files.length, ms: now() - started};
}

// Read every saved file back and check bytes and SHA-256 against the manifest.
export async function verify(cacheName, base, files) {
  const started = now();
  const cache = await caches.open(cacheName);
  const result = {ok: 0, missing: [], bad: [], bytes: 0};
  for (const entry of files) {
    const hit = await cache.match(new URL(entry.path, base).href);
    if (!hit) { result.missing.push(entry.path); continue; }
    const buffer = await hit.arrayBuffer();
    if (await check(entry, buffer)) { result.ok++; result.bytes += buffer.byteLength; } else result.bad.push(entry.path);
  }
  return {...result, missing: result.missing.slice(0, 5), missingCount: result.missing.length,
    badCount: result.bad.length, ms: now() - started};
}

// Change one byte of a saved file in place.
export async function tamper(cacheName, base, path) {
  const cache = await caches.open(cacheName);
  const url = new URL(path, base).href;
  const hit = await cache.match(url);
  if (!hit) throw Error('Not saved ' + path);
  const bytes = new Uint8Array(await hit.arrayBuffer());
  bytes[bytes.length >> 1] ^= 0xff;
  await cache.put(url, new Response(bytes, {headers: hit.headers}));
  return {path, bytes: bytes.length};
}

export async function estimate() {
  const {usage, quota} = await navigator.storage.estimate();
  let persisted = null;
  try { persisted = await navigator.storage.persisted(); } catch {}
  return {usage, quota, persisted};
}

export async function persist() {
  const timeout = new Promise((resolve) => setTimeout(() => resolve('no answer in 10 s'), 10000));
  try { return await Promise.race([navigator.storage.persist(), timeout]); } catch (error) { return 'error ' + error; }
}

export async function cacheSummary() {
  const out = {};
  for (const name of await caches.keys()) out[name] = (await (await caches.open(name)).keys()).length;
  return out;
}

// Start the runtime from root, restore the snapshot if the loader accepts it,
// then compile and run C with GCC.
export async function exercise(root) {
  const started = now();
  const result = {root, isolated: globalThis.crossOriginIsolated, failure: null};
  let vm, guest;
  try {
    const runtime = await import(root + 'runtime.mjs');
    const owner = new AbortController();
    ({vm, guest, restored: result.restored} = await runtime.launch(owner.signal, (e) => { result.failure = String(e); }));
    result.ready_ms = now() - started;
    result.nproc = (await guest.run('nproc')).out.trim();
    const t = now();
    await vm.prepareCompiler();
    const gcc = await guest.run('gcc -std=c17 -Wall -Wextra -x c -o /tmp/gcc-hello - && /tmp/gcc-hello',
      '#include <stdio.h>\nint main(void){int s=0;for(int i=1;i<=10;i++)s+=i;printf("GCC sum %d\\n",s);return 0;}\n');
    result.gcc = {status: gcc.status, out: gcc.out, err: gcc.err.slice(0, 300), ms: now() - t};
  } catch (error) {
    result.error = String(error?.message || error);
  } finally {
    try { await guest?.close(); } catch {}
    try { await vm?.destroy(); } catch {}
  }
  result.total_ms = now() - started;
  return result;
}

// Ask a service worker for its request counts.
export function workerStats(worker, reset = false) {
  if (!worker) return Promise.resolve(null);
  return new Promise((resolve) => {
    const channel = new MessageChannel();
    const timer = setTimeout(() => resolve('no answer'), 5000);
    channel.port1.onmessage = (e) => { clearTimeout(timer); resolve(e.data); };
    worker.postMessage({cmd: 'stats', reset}, [channel.port2]);
  });
}

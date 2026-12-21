// Measure a runtime-linux version folder in headless Chrome. Test use only.
//
// Usage: node measure.cjs CHECKOUT SITE VERSION [REPS]
//   CHECKOUT  a runtime-linux checkout with tools/capture/node_modules and
//             release/sets.json
//   SITE      a folder holding runtime-linux/<VERSION>/
// Set CHROMIUM to the browser. Prints one JSON line per measurement, and
// lines starting with "## " as a summary.
//
// The server answers on 127.0.0.1 and gzips every file but .gz files, as
// Pages does. Chrome's own throttle sets the rate, with 40 ms latency.
// "Core alone" refuses every c-dev block outside core and every pack, by
// closing the connection, as an offline browser with only core saved would
// fail to fetch them.
const fs = require('node:fs');
const http = require('node:http');
const path = require('node:path');
const {createRequire} = require('node:module');
const {gzipSync} = require('node:zlib');

const [checkout, site, version, repsText] = process.argv.slice(2);
const reps = Number(repsText || 1);
const {chromium} = createRequire(path.join(checkout, 'tools/capture/package.json'))('playwright');
const folder = '/runtime-linux/' + version + '/';
const root = path.resolve(site);

function expand(text) {
  const out = new Set();
  for (const part of text.split(',')) {
    const [a, b] = part.split('-').map(Number);
    for (let i = a; i <= (b ?? a); i++) out.add(i);
  }
  return out;
}
const sets = JSON.parse(fs.readFileSync(path.join(checkout, 'release/sets.json'), 'utf8'));
const core = expand(sets.sets.core.blocks);

const TYPES = {'.html': 'text/html; charset=utf-8', '.mjs': 'text/javascript', '.js': 'text/javascript',
  '.json': 'application/json', '.wasm': 'application/wasm', '.gz': 'application/gzip'};
const zipped = new Map();
const state = {coreOnly: false, sent: 0, refused: 0};
const server = http.createServer((req, res) => {
  const name = decodeURIComponent(new URL(req.url, 'http://local').pathname);
  if (name === '/blank.html') {
    res.writeHead(200, {'Content-Type': 'text/html'});
    return res.end('<!doctype html><meta charset="utf-8"><title>measure</title>');
  }
  const rel = name.startsWith(folder) ? name.slice(folder.length) : null;
  if (state.coreOnly && rel && (rel.startsWith('packs/') ||
      (/^c-dev\/\d+\.bin$/.test(rel) && !core.has(Number(rel.slice(6, -4)))))) {
    state.refused++;
    return req.socket.destroy();
  }
  const file = path.join(root, name);
  if (!file.startsWith(root + path.sep) || !fs.existsSync(file) || !fs.statSync(file).isFile())
    return res.writeHead(404).end();
  let body = fs.readFileSync(file);
  const headers = {'Content-Type': TYPES[path.extname(name)] || 'application/octet-stream'};
  if (!name.endsWith('.gz') && /\bgzip\b/.test(req.headers['accept-encoding'] ?? '')) {
    if (!zipped.has(file)) zipped.set(file, gzipSync(body));
    body = zipped.get(file);
    headers['Content-Encoding'] = 'gzip';
  }
  headers['Content-Length'] = body.length;
  state.sent += body.length;
  res.writeHead(200, headers).end(body);
});

// Runs in the page.
async function exercise({folder, steps, prepared}) {
  const runtime = await import(folder + 'runtime.mjs');
  const owner = new AbortController();
  let failure = null;
  let t = performance.now();
  const out = [];
  let vm, guest, restored;
  try {
    ({vm, guest, restored} = await runtime.launch(owner.signal, (e) => { failure = String(e); }, {prepared}));
  } catch (e) {
    return [{step: 'start', error: String(e), ms: Math.round(performance.now() - t)}];
  }
  out.push({step: 'start', restored, ms: Math.round(performance.now() - t)});
  const tiny = runtime.tinycc.command + ' -o /tmp/t -' + runtime.tinycc.libraries + ' && /tmp/t';
  const scripts = {
    gcc: ['cd /tmp && gcc -std=c17 -Wall -x c -o g - && ./g',
      '#include <stdio.h>\nint main(void){int s=0;for(int i=1;i<=10;i++)s+=i;printf("sum %d\\n",s);return 0;}\n'],
    gcc2: ['cd /tmp && gcc -std=c17 -Wall -x c -o g2 - && ./g2',
      '#include <stdio.h>\nint main(void){printf("again\\n");return 0;}\n'],
    tinycc: [tiny, '#include <stdio.h>\nint main(void){puts("tiny");return 0;}\n'],
    ar: ['cd /tmp && gcc -c -x c -o add.o - && ar rcs libadd.a add.o && ranlib libadd.a && nm libadd.a',
      'int add(int a, int b) { return a + b; }\n'],
    make: ['mkdir -p /tmp/mk && cd /tmp/mk && printf \'all:\\n\\t@echo made\\n\' > Makefile && make'],
    plugins: ['ls -A /usr/lib/bfd-plugins'],
    python: ['python3 -c "import enum, json, re; print(2 + 2)"'],
    gdb_python: ["gdb -q -batch -ex 'python print(2 + 2)'"],
  };
  for (const step of steps) {
    if (failure) break;
    t = performance.now();
    const [script, input] = scripts[step.replace(/#\d+$/, '')];
    const r = await Promise.race([guest.run(script, input || '').catch((e) => ({error: String(e)})),
      new Promise((resolve) => setTimeout(() => resolve({error: 'timeout'}), 180000))]);
    out.push({step, status: r.status, out: (r.out || '').slice(0, 200), err: (r.err || r.error || '').slice(0, 300),
      ms: Math.round(performance.now() - t)});
  }
  if (failure) out.push({step: 'failure', error: failure});
  try { await guest.close(); } catch {}
  return out;
}

async function once(browser, {name, rate, coreOnly = false, prepared = true, steps}) {
  const context = await browser.newContext({serviceWorkers: 'block'});
  const page = await context.newPage();
  page.setDefaultTimeout(900000);
  if (rate) {
    const cdp = await context.newCDPSession(page);
    await cdp.send('Network.enable');
    await cdp.send('Network.emulateNetworkConditions', {offline: false, latency: 40,
      downloadThroughput: rate * 1e6 / 8, uploadThroughput: rate * 1e6 / 8});
  }
  await page.goto('http://127.0.0.1:' + server.address().port + '/blank.html');
  state.coreOnly = coreOnly;
  state.sent = 0;
  state.refused = 0;
  try {
    const steps_ = await page.evaluate(exercise, {folder, steps, prepared});
    return {name, rate: rate || null, coreOnly, prepared, sent: state.sent, refused: state.refused, steps: steps_};
  } finally {
    state.coreOnly = false;
    await context.close();
  }
}

(async () => {
  await new Promise((resolve) => server.listen(0, '127.0.0.1', resolve));
  const browser = await chromium.launch({executablePath: process.env.CHROMIUM || undefined, headless: true,
    args: ['--no-proxy-server']});
  const cases = [];
  for (let i = 0; i < reps; i++) {
    for (const rate of [null, 40, 20, 10])
      cases.push({name: 'restore', rate, steps: ['gcc', 'gcc2', 'tinycc']});
  }
  cases.push({name: 'core alone, restored', coreOnly: true, steps: ['plugins', 'ar', 'gcc', 'tinycc', 'make']});
  cases.push({name: 'core alone, normal boot', coreOnly: true, prepared: false, steps: ['plugins', 'ar', 'gcc', 'make']});
  cases.push({name: 'python', steps: ['python', 'python#2', 'gdb_python', 'python#3']});
  // ONLY: run only the cases whose "name rate" matches this pattern.
  const only = process.env.ONLY ? new RegExp(process.env.ONLY) : null;
  try {
    for (const c of cases.filter((c) => !only || only.test(c.name + ' ' + (c.rate ?? '')))) {
      const r = await once(browser, c);
      console.log(JSON.stringify(r));
      const ms = Object.fromEntries(r.steps.map((s) => [s.step, s.ms]));
      const bad = r.steps.filter((s) => s.error || (s.status !== undefined && s.status !== 0));
      console.log('## ' + c.name + (c.rate ? ' ' + c.rate + ' Mbit/s' : '') + ': restored ' +
        r.steps[0].restored + ', ' + Object.entries(ms).map(([k, v]) => k + ' ' + (v / 1000).toFixed(1) + ' s').join(', ') +
        ', ' + (r.sent / 1e6).toFixed(1) + ' MB sent' + (bad.length ? ', FAILED: ' + JSON.stringify(bad).slice(0, 400) : ''));
    }
  } finally {
    await browser.close();
    server.close();
  }
})().catch((e) => { console.error(e); server.close(); process.exit(1); });

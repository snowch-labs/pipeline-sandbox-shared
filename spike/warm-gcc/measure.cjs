// SANDBOX SPIKE. Not part of any code under test.
// Compare a normal capture with a warm-GCC capture of runtime-linux: restore
// time, the first and second GCC build, what the first GCC build fetches,
// and the first TinyCC build. Every request is answered on 127.0.0.1.
// Runs from runtime-linux's tools/capture folder (serve.cjs, stage.cjs, playwright).
//
// Usage: node measure.cjs NORMAL_OUTPUT WARM_OUTPUT
// Env: REPS (default 5), CHROMIUM
const fs = require('node:fs');
const path = require('node:path');
const {chromium} = require('playwright');
const {serve} = require('./serve.cjs');
const stage = require('./stage.cjs');

const REPS = Number(process.env.REPS || 5);
// loopback: no throttle. limited: 100 Mbit/s, 40 ms. slow: 20 Mbit/s, 80 ms.
const NETWORKS = (process.env.NETWORKS || 'loopback,limited').split(',');
const THROTTLE = {limited: {latency: 40, down: 100e6, up: 20e6}, slow: {latency: 80, down: 20e6, up: 5e6}};
const BLANK = Buffer.from('<!doctype html><meta charset="utf-8"><title>spike</title>');
const HELLO = '#include <stdio.h>\nint main(void){printf("hello %d\\n", 42);return 0;}\n';
const median = (a) => { const s = a.filter((x) => x != null).sort((x, y) => x - y); const n = s.length; return n ? (n % 2 ? s[(n - 1) / 2] : (s[n / 2 - 1] + s[n / 2]) / 2) : null; };
const r0 = (x) => x == null ? null : Math.round(x);
const emit = (o) => console.log('@@ ' + JSON.stringify(o));

function script(cc) {
  return ['rm -rf /tmp/m && mkdir /tmp/m && cd /tmp/m && cat > main.c || exit 1', 's=$(date +%s%N)',
    cc + ' main.c -o next', 'r=$?', 'e=$(date +%s%N)', '[ $r = 0 ] && ./next', 'echo "@us $(( (e-s)/1000 ))" >&2', 'exit $r'].join('\n');
}

async function pageBoot(folder) {
  const runtime = await import(folder + 'runtime.mjs');
  const t0 = performance.now();
  const s = await runtime.launch(new AbortController().signal, (e) => { window.__fail = String(e); });
  window.__s = s;
  window.__tcc = runtime.tinycc;
  return {restored: s.restored, ready_ms: performance.now() - t0};
}
async function pageRun({script, input, tcc}) {
  if (tcc) script = script.replace('@CC@', window.__tcc.command).replace(' -o next', ' -o next' + window.__tcc.libraries);
  const t0 = performance.now();
  const r = await window.__s.guest.run(script, input);
  return {...r, ms: performance.now() - t0};
}

async function session(server, folder, network, compilers) {
  const browser = await chromium.launch({executablePath: process.env.CHROMIUM || undefined, headless: true,
    args: ['--no-proxy-server', '--host-resolver-rules=MAP * ~NOTFOUND,EXCLUDE 127.0.0.1']});
  try {
    const context = await browser.newContext({serviceWorkers: 'block'});
    const page = await context.newPage();
    page.setDefaultTimeout(600000);
    const t = THROTTLE[network];
    if (t) {
      const cdp = await context.newCDPSession(page);
      await cdp.send('Network.enable');
      await cdp.send('Network.emulateNetworkConditions', {offline: false, latency: t.latency,
        downloadThroughput: t.down / 8, uploadThroughput: t.up / 8});
    }
    const origin = 'http://127.0.0.1:' + server.port;
    await page.goto(origin + '/check/');
    const boot = await page.evaluate(pageBoot, origin + folder);
    const row = {...boot, builds: []};
    for (const cc of compilers) {
      const from = server.log.length;
      const tcc = cc === 'tcc';
      const r = await page.evaluate(pageRun, {script: script(tcc ? '@CC@' : 'gcc -std=c17 -Wall -Wextra'), input: HELLO, tcc});
      const m = /@us (\d+)/.exec(r.err);
      const served = server.log.slice(from).map((x) => x.path.slice(folder.length));
      const blocks = served.filter((p) => /^(base|c-dev)\/\d+\.bin$/.test(p));
      const packs = served.filter((p) => p.startsWith('packs/'));
      row.builds.push({cc, status: r.status, out: r.out, page_ms: r.ms, guest_ms: m ? Number(m[1]) / 1000 : null,
        requests: served.length, blocks: blocks.length, packs: packs.length,
        bytes: served.reduce((n, p) => n + (fs.existsSync(path.join(server.tree, p)) ? fs.statSync(path.join(server.tree, p)).size : 0), 0),
        block_names: blocks});
      if (r.status || r.out !== 'hello 42\n') throw Error(cc + ' build failed ' + JSON.stringify(r).slice(0, 500));
    }
    return row;
  } finally {
    await browser.close();
  }
}

async function main([normalOut, warmOut]) {
  const outputs = {normal: normalOut, warm: warmOut};
  const servers = {};
  for (const [name, out] of Object.entries(outputs)) {
    const parent = path.dirname(stage.treePath(out, 'v0.0.0'));
    const [version] = fs.readdirSync(parent);
    const tree = stage.treePath(out, version);
    const folder = stage.folderPath(version);
    const report = JSON.parse(fs.readFileSync(path.join(out, 'snapshot/capture.json')));
    emit({part: 'capture', variant: name, method: report.method, gzip: report.digest['prepared.gz'],
      expanded: report.digest.expanded, tree: report.digest.tree, second: report.digest.second_capture,
      capture_ms: report.captures.map((c) => c.ms)});
    const server = await serve({tree, prefixes: [folder], pages: new Map([['/check/', BLANK]])});
    server.tree = tree;
    servers[name] = {server, folder};
  }
  const results = [];
  try {
    for (const network of NETWORKS) {
      for (let i = 0; i < REPS; i++) {
        for (const name of ['normal', 'warm']) {
          const {server, folder} = servers[name];
          for (const [kind, compilers] of [['gcc', ['gcc', 'gcc']], ['tcc', ['tcc', 'gcc']]]) {
            const row = await session(server, folder, network, compilers);
            const out = {variant: name, network, kind, rep: i, restored: row.restored, ready_ms: r0(row.ready_ms),
              builds: row.builds.map((b) => ({...b, page_ms: r0(b.page_ms), guest_ms: r0(b.guest_ms),
                block_names: i === 0 ? b.block_names : undefined}))};
            emit(out);
            results.push(out);
          }
        }
      }
    }
  } finally {
    for (const {server} of Object.values(servers)) await server.close();
  }
  console.log('## variant | network | start | n | restored | ready ms | 1st build page ms | 1st guest ms | 1st blocks | 1st MB | 2nd build page ms | 2nd guest ms');
  for (const network of NETWORKS) for (const name of ['normal', 'warm']) for (const kind of ['gcc', 'tcc']) {
    const rows = results.filter((r) => r.variant === name && r.network === network && r.kind === kind);
    const b = (j, k) => r0(median(rows.map((r) => r.builds[j][k])));
    console.log('## ' + [name, network, kind === 'gcc' ? 'GCC then GCC' : 'TinyCC then GCC', rows.length,
      rows.every((r) => r.restored), r0(median(rows.map((r) => r.ready_ms))), b(0, 'page_ms'), b(0, 'guest_ms'),
      b(0, 'blocks'), (median(rows.map((r) => r.builds[0].bytes)) / 1e6).toFixed(1), b(1, 'page_ms'), b(1, 'guest_ms')].join(' | '));
  }
}

main(process.argv.slice(2)).catch((e) => { console.error(e); process.exitCode = 1; });

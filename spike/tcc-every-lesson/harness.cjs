// SANDBOX SPIKE. Not part of any code under test.
// Feasibility test: can the snapshot's TinyCC build every C Foundry lesson
// program, and how do GCC and TinyCC compare in the guest?
// Runs from runtime-linux's tools/capture folder (for serve.cjs and the
// locked playwright). Every request is answered on 127.0.0.1.
//
// Usage: node harness.cjs OUTPUT PROGRAMS.json BIG.json [TCCSRC]
//   OUTPUT  capture.cjs output folder (runtime-linux/<version>/), or a tree
//           without a snapshot (cold boot only, GCC only)
//   TCCSRC  the supplement's src folder (TinyCC source with include/, lib/)
// Env: PARTS=lessons,starts  REPS=5  CHROMIUM
// Prints one '@@ ' JSON line per measurement and '## ' summary lines.
const fs = require('node:fs');
const path = require('node:path');
const {chromium} = require('playwright');
const {serve} = require('./serve.cjs');

const REPS = Number(process.env.REPS || 5);
const PARTS = (process.env.PARTS || 'lessons,starts').split(',');
const LIB = '/usr/lib/x86_64-linux-gnu';
const BLANK = Buffer.from('<!doctype html><meta charset="utf-8"><title>spike</title>');
const emit = (o) => console.log('@@ ' + JSON.stringify(o));
const median = (a) => { const s = [...a].sort((x, y) => x - y); const n = s.length; return n ? (n % 2 ? s[(n - 1) / 2] : (s[n / 2 - 1] + s[n / 2]) / 2) : null; };
const r1 = (x) => x == null ? null : Math.round(x);

// Compilers. Each reads main.c and writes next, as the course runner does.
const GCC = 'gcc -std=c17 -Wall -Wextra main.c -o next';
const TINY_ONE = '/tmp/tiny/tcc -B/tmp/tiny -Wall -nostdlib -nostdinc -I/tmp/tiny/include ' +
  LIB + '/crt1.o ' + LIB + '/crti.o main.c -o next -lc ' + LIB + '/crtn.o';
// TinyCC's own headers first, then the guest's glibc headers.
const TINY_FULL = '/tmp/tiny/tcc -B/tmp/tccfull -Wall -nostdlib -nostdinc -I/tmp/tccfull/include ' +
  '-I/usr/include/x86_64-linux-gnu -I/usr/include ' +
  LIB + '/crt1.o ' + LIB + '/crti.o main.c -o next -lc ' + LIB + '/crtn.o';
// TCC_SNAPSHOT=1: the snapshot was captured with headers.patch, so its own
// TinyCC command already has TinyCC's headers and the glibc include paths.
const SNAP = process.env.TCC_SNAPSHOT === '1';
const TINY_SNAP = '/tmp/tiny/tcc -B/tmp/tiny -Wall -nostdlib -nostdinc -I/tmp/tiny/include ' +
  '-I/usr/include/x86_64-linux-gnu -I/usr/include ' +
  LIB + '/crt1.o ' + LIB + '/crti.o main.c -o next -lc ' + LIB + '/crtn.o';
const COMPILERS = SNAP ? {gcc: GCC, tcc: TINY_SNAP} : {gcc: GCC, tcc: TINY_FULL, tcc1line: TINY_ONE};

// The course runner's compile step, with an in-guest clock around the compiler.
function compileScript(id, cc) {
  return ['mkdir -p /tmp/spike/' + id + ' && cd /tmp/spike/' + id + ' || exit 1',
    'rm -f program next; cat > main.c || exit 1',
    's=$(date +%s%N)',
    '(ulimit -f 2048 2>/dev/null; timeout -s TERM -k 5 120 ' + cc + ') && mv -f next program',
    'r=$?', 'e=$(date +%s%N)', 'echo "@us $(( (e-s)/1000 ))"', 'exit $r'].join('\n');
}
function runScript(id, timeout = 30) {
  return ['cd /tmp/spike/' + id + ' || exit 1', 's=$(date +%s%N)',
    'timeout -s TERM -k 5 ' + timeout + ' ./program', 'r=$?', 'e=$(date +%s%N)',
    'echo "@us $(( (e-s)/1000 ))" >&2', 'exit $r'].join('\n');
}
function strip(r) {
  const m = /@us (\d+)\n?$/.exec(r.out) || /@us (\d+)\n?$/.exec(r.err);
  const us = m ? Number(m[1]) : null;
  return {status: r.status, expired: r.expired, out: r.out.replace(/@us \d+\n?$/, ''),
    err: r.err.replace(/@us \d+\n?$/, ''), page_ms: r.ms, guest_ms: us == null ? null : us / 1000};
}

// In-page helpers.
async function pageBoot({folder, prepared}) {
  const runtime = await import(folder + 'runtime.mjs');
  window.__fail = null;
  const owner = new AbortController();
  const t0 = performance.now();
  const s = await runtime.launch(owner.signal, (e) => { window.__fail = String(e); }, {prepared});
  window.__s = s;
  return {restored: s.restored, ready_ms: performance.now() - t0};
}
async function pageRun({script, input}) {
  const t0 = performance.now();
  const r = await window.__s.guest.run(script, input || '');
  return {...r, ms: performance.now() - t0};
}
async function pagePrepare() {
  const t0 = performance.now();
  await window.__s.vm.prepareCompiler();
  return performance.now() - t0;
}
async function pagePut(files) {
  for (const [name, b64] of files) await window.__s.vm.create_file('/' + name, Uint8Array.fromBase64(b64));
}
async function pageClose() { await window.__s.guest.close(); return window.__fail; }

async function session(origin, folder, {prepared = true, network = 'loopback'} = {}) {
  const browser = await chromium.launch({executablePath: process.env.CHROMIUM || undefined, headless: true,
    args: ['--no-proxy-server', '--host-resolver-rules=MAP * ~NOTFOUND,EXCLUDE 127.0.0.1']});
  const context = await browser.newContext({serviceWorkers: 'block'});
  const page = await context.newPage();
  page.setDefaultTimeout(900000);
  const errors = [];
  page.on('pageerror', (e) => errors.push(e.message));
  if (network === 'limited') {
    const cdp = await context.newCDPSession(page);
    await cdp.send('Network.enable');
    await cdp.send('Network.emulateNetworkConditions', {offline: false, latency: 40,
      downloadThroughput: 100e6 / 8, uploadThroughput: 20e6 / 8});
  }
  await page.goto(origin + '/check/');
  const boot = await page.evaluate(pageBoot, {folder: origin + folder, prepared});
  const s = {
    boot, errors,
    run: (script, input) => page.evaluate(pageRun, {script, input}),
    prepare: () => page.evaluate(pagePrepare),
    put: (files) => page.evaluate(pagePut, files),
    async compile(id, cc, source) { return strip(await s.run(compileScript(id, cc), source)); },
    async exec(id, timeout) { return strip(await s.run(runScript(id, timeout))); },
    async close() {
      let fail = null;
      try { fail = await page.evaluate(pageClose); } catch (e) { fail = String(e); }
      await browser.close();
      return {fail, errors};
    },
  };
  return s;
}

// Copy TinyCC's headers (and the libtcc1 sources) into the guest.
async function installTcc(s, tccsrc) {
  const files = [];
  const inc = path.join(tccsrc, 'include');
  const headers = fs.readdirSync(inc).filter((n) => n.endsWith('.h')).sort();
  for (const n of headers) files.push(['tcch-' + n, fs.readFileSync(path.join(inc, n)).toString('base64')]);
  const lib = path.join(tccsrc, 'lib');
  const libs = fs.readdirSync(lib).filter((n) => /^(libtcc1\.c|va_list\.c|alloca86_64(-bt)?\.S|stdatomic\.c|atomic\.S)$/.test(n)).sort();
  for (const n of libs) files.push(['tccl-' + n, fs.readFileSync(path.join(lib, n)).toString('base64')]);
  await s.put(files);
  const r = await s.run('mkdir -p /tmp/tccfull/include /tmp/tccfull/lib && cd /mnt/host && ' +
    'for f in tcch-*; do cp "$f" /tmp/tccfull/include/"${f#tcch-}"; done && ' +
    'for f in tccl-*; do cp "$f" /tmp/tccfull/lib/"${f#tccl-}"; done && rm -f tcch-* tccl-* && ' +
    'ls -l /tmp/tccfull/include /tmp/tccfull/lib');
  emit({part: 'install', headers: headers.map((n) => [n, fs.statSync(path.join(inc, n)).size]),
    lib: libs.map((n) => [n, fs.statSync(path.join(lib, n)).size]), status: r.status, out: r.out, err: r.err});
  if (r.status) throw Error('install failed');
}

const PROBES = {
  variadic: '#include <stdio.h>\n#include <stdarg.h>\nstatic double avg(int n, ...) { va_list ap; va_start(ap, n); double s = 0; for (int i = 0; i < n; i++) s += va_arg(ap, double); va_end(ap); return s / n; }\nstatic int sum(int n, ...) { va_list ap; va_start(ap, n); int s = 0; while (n--) s += va_arg(ap, int); va_end(ap); return s; }\nint main(void) { printf("%.2f %d\\n", avg(3, 1.0, 2.0, 4.5), sum(4, 1, 2, 3, 4)); return 0; }\n',
  ull_double: '#include <stdio.h>\nint main(void) { volatile unsigned long long u = 18000000000000000000ull; volatile double d = 1.7e19; volatile float f = 3.9e9f; unsigned long long a = (unsigned long long)d; double b = (double)u; unsigned int c = (unsigned int)f; long long e = (long long)-2.5e18; printf("%llu %.0f %u %lld\\n", a, b, c, e); return 0; }\n',
  long_double: '#include <stdio.h>\nint main(void) { volatile long double x = 1.0L / 3.0L; printf("%.15Lf %d\\n", x * 3.0L, (int)(x * 300.0L)); return 0; }\n',
  div64: '#include <stdio.h>\n#include <limits.h>\nint main(void) { volatile long long a = LLONG_MAX; volatile long long b = -7; volatile unsigned long long c = ULLONG_MAX; printf("%lld %lld %llu %llu\\n", a / b, a % b, c / 10u, c % 10u); return 0; }\n',
  alloca: '#include <stdio.h>\n#include <alloca.h>\n#include <string.h>\nint main(void) { char *p = alloca(64); strcpy(p, "on the stack"); puts(p); return 0; }\n',
  math: '#include <stdio.h>\n#include <math.h>\nint main(void) { volatile double x = 2.0; printf("%.6f %.6f\\n", sqrt(x), pow(x, 0.5)); return 0; }\n',
  stdlib_string_ctype: '#include <stdio.h>\n#include <stdlib.h>\n#include <string.h>\n#include <ctype.h>\n#include <stdint.h>\n#include <inttypes.h>\n#include <errno.h>\nint main(void) { char b[32]; snprintf(b, sizeof b, "%s-%d", "abc", 42); for (char *p = b; *p; p++) *p = (char)toupper((unsigned char)*p); int64_t v = INT64_MAX; printf("%s %zu %" PRId64 " %d %ld\\n", b, strlen(b), v, abs(-5), strtol("123", NULL, 10)); return 0; }\n',
  struct_float_args: '#include <stdio.h>\nstruct P { double x, y; char c; };\nstatic struct P mid(struct P a, struct P b) { struct P m = {(a.x + b.x) / 2, (a.y + b.y) / 2, a.c}; return m; }\nint main(void) { struct P m = mid((struct P){1, 2, \'a\'}, (struct P){3, 6, \'b\'}); float f = 2.5f; printf("%.1f %.1f %c %f %e %g\\n", m.x, m.y, m.c, f, 12345.678, 0.0001); return 0; }\n',
};

function diagnostics(byId) {
  const fp1 = byId['first-program-1'].source, fp4 = byId['first-program-4'].source, v1 = byId['values-1'].source;
  const main = (body) => '#include <stdio.h>\n\nint main(void) {\n' + body + '\n    return 0;\n}\n';
  const rows = ['#define R1 1,2,3,4,5,6,7,8,9,10'];
  for (let level = 2; level <= 5; level += 1) rows.push('#define R' + level + ' ' + Array(10).fill('R' + (level - 1)).join(','));
  return {
    'fp4-missing-semicolon': fp4.replace(';', ''),
    'fp4-missing-quote': fp4.replace('\\n");', '\\n);'),
    'fp4-quiz': '#include <stdio.h>\n\nint main(void) {\n    printf("Score: 90%%\\n")\n    printf("Done\\n");\n    return 0;\n}\n',
    'v1-percent-d-double': v1.replace('    return 0;', '    printf("%d\\n", distance);\n    return 0;'),
    'fp1-unused-variable': fp1.replace('Hello, C!', 'Hello, Ada!').replace('    return 0;', '    int unused;\n    return 0;'),
    'uninitialised': main('    int total;\n    printf("%d\\n", total);'),
    'no-main': '',
    'curly-quotes': main('    printf(\u201cHi\\n\u201d);'),
    'implicit-printf': 'int main(void) {\n    printf("Hi\\n");\n    return 0;\n}\n',
    'missing-argument': main('    printf("%d %d\\n", 1);'),
    'string-to-int': main('    int x = "hi";\n    printf("%d\\n", x);'),
    'undeclared': main('    printf("%d\\n", count);'),
    'percent-d-unsigned-max': '#include <stdio.h>\n#include <limits.h>\n\nint main(void) {\n    printf("%d\\n", UINT_MAX);\n    return 0;\n}\n',
    'missing-brace': '#include <stdio.h>\n\nint main(void) {\n    printf("Hi\\n");\n    return 0;\n',
    'integer-divide-by-zero': main('    printf("%d\\n", 7 / 0);'),
    'too-large-table': '#include <stdio.h>\n' + rows.join('\n') + '\nstatic const int table[] = {R5, R5, R5};\n\nint main(void) {\n    printf("%d\\n", table[7]);\n    return 0;\n}\n',
  };
}

async function lessons(origin, folder, tccsrc, programs, big) {
  const s = await session(origin, folder);
  emit({part: 'lessons-session', boot: s.boot});
  const restored = s.boot.restored;
  const have = restored && tccsrc;
  if (have) await installTcc(s, tccsrc);
  const t = await s.prepare();
  emit({part: 'lessons-prepare', ms: t});
  const compilers = have ? Object.keys(COMPILERS) : ['gcc'];
  // Configuration probes.
  if (have) {
    const probes = {
      config_full: '/tmp/tiny/tcc -B/tmp/tccfull -vv',
      config_default: '/tmp/tiny/tcc -vv',
      version: '/tmp/tiny/tcc -v',
      macros: 'echo | /tmp/tiny/tcc -B/tmp/tccfull -nostdinc -I/tmp/tccfull/include -dM -E - | sort | grep -E "__GNUC__|__STDC_VERSION__|__TINYC__|__x86_64__|__SIZE_TYPE__|__CHAR_UNSIGNED__|__STDC__ |__OPTIMIZE__|__linux__|__LP64__|__GNUC_MINOR__"',
      tccdefs_compiled_in: 'grep -c __SIZEOF_POINTER__ /tmp/tiny/tcc; ls -l /tmp/tiny /tmp/tiny/include; ls -A /mnt/host',
      glibc_headers: 'ls /usr/include/stdio.h /usr/include/limits.h /usr/include/x86_64-linux-gnu/bits/libc-header-start.h /usr/lib/gcc/x86_64-linux-gnu/12/include/stdbool.h 2>&1; ls /usr/lib/x86_64-linux-gnu/crt1.o /usr/lib/x86_64-linux-gnu/libc.so /usr/lib/x86_64-linux-gnu/libc_nonshared.a 2>&1; cat /usr/lib/x86_64-linux-gnu/libc.so | tail -2; dpkg -S /usr/include/stdio.h 2>&1 | head -2',
      gcc_version: 'gcc --version | head -1; ldd --version | head -1; uname -m',
    };
    for (const [name, cmd] of Object.entries(probes)) {
      const r = await s.run(cmd);
      emit({part: 'probe', name, status: r.status, out: r.out.slice(0, 4000), err: r.err.slice(0, 2000)});
    }
    // Flags the course passes to GCC, given to TinyCC.
    for (const [name, cc] of Object.entries({
      std_c17: TINY_FULL.replace('-Wall', '-std=c17 -Wall'),
      wextra: TINY_FULL.replace('-Wall', '-Wall -Wextra'),
      no_nostdlib: TINY_FULL.replace(' -nostdlib', '').replace(LIB + '/crt1.o ' + LIB + '/crti.o ', '').replace(' -lc ' + LIB + '/crtn.o', ''),
      vv_trace_values1: TINY_FULL + ' -vv',
    })) {
      const src = name.startsWith('vv') ? programs.find((p) => p.id === 'values-5').source.replace('#include <stdio.h>', '#include <stdio.h>\n#include <stdbool.h>') : programs[0].source;
      const c = await s.compile('flag-' + name, cc, src);
      const x = c.status ? null : await s.exec('flag-' + name);
      emit({part: 'flag', name, compile: {status: c.status, err: c.err.slice(0, 6000), out: c.out.slice(0, 6000)}, run: x && {status: x.status, out: x.out}});
    }
    // Constructs that may need TinyCC's runtime library.
    let libtcc1 = null;
    for (const [name, src] of Object.entries(PROBES)) {
      const row = {part: 'libprobe', name};
      for (const cc of ['gcc', 'tcc']) {
        const c = await s.compile('probe-' + name + '-' + cc, cc === 'gcc' ? GCC + ' -lm' : TINY_FULL + ' -lm', src);
        const x = c.status ? null : await s.exec('probe-' + name + '-' + cc);
        row[cc] = {status: c.status, err: c.err.slice(0, 1500), run: x && {status: x.status, out: x.out, err: x.err.slice(0, 300)}};
      }
      if (row.tcc.status) {
        if (!libtcc1) {
          const b = await s.run('cd /tmp/tccfull/lib && T="/tmp/tiny/tcc -B/tmp/tccfull -nostdinc -I/tmp/tccfull/include -I/usr/include/x86_64-linux-gnu -I/usr/include" && ' +
            'for f in *.c *.S; do $T -c "$f" -o "${f%.*}.o" || echo "FAILED $f"; done; /tmp/tiny/tcc -ar rcs libtcc1.a *.o && ls -l');
          libtcc1 = {status: b.status, out: b.out, err: b.err.slice(0, 3000)};
          emit({part: 'libtcc1-build', ...libtcc1});
        }
        const c = await s.compile('probe-' + name + '-tcclib', TINY_FULL + ' -lm /tmp/tccfull/lib/libtcc1.a', src);
        const x = c.status ? null : await s.exec('probe-' + name + '-tcclib');
        row.tcc_with_libtcc1 = {status: c.status, err: c.err.slice(0, 1500), run: x && {status: x.status, out: x.out}};
      }
      emit(row);
    }
  }
  // Every lesson program, then the generated programs: compile REPS times
  // with each compiler, run the result REPS times.
  const summary = [];
  for (const p of [...programs, ...big]) {
    const row = {part: 'program', id: p.id, kind: p.kind, lines: p.source.split('\n').length - 1, bytes: Buffer.byteLength(p.source), expected: p.expected, expected_status: p.status};
    for (const cc of compilers) {
      const reps = cc === 'tcc1line' ? 1 : REPS;
      const compiles = [];
      for (let i = 0; i < reps; i++) compiles.push(await s.compile(p.id.replace(/\W/g, '_') + '_' + cc, COMPILERS[cc], p.source));
      const ok = compiles.every((c) => !c.status && !c.expired);
      const first = compiles[0];
      const entry = {compile_status: first.status, err: first.err.slice(0, 2000),
        compile_guest_ms: compiles.map((c) => c.guest_ms), compile_page_ms: compiles.map((c) => r1(c.page_ms))};
      if (ok) {
        const runs = [];
        for (let i = 0; i < reps; i++) runs.push(await s.exec(p.id.replace(/\W/g, '_') + '_' + cc, 60));
        entry.run_status = runs[0].status;
        entry.out = runs[0].out;
        entry.run_err = runs[0].err.slice(0, 300);
        entry.run_guest_ms = runs.map((x) => x.guest_ms);
        entry.run_page_ms = runs.map((x) => r1(x.page_ms));
        if (p.id === 'big/40KB' || p.id === 'first-program-1') {
          const size = await s.run('cd /tmp/spike/' + p.id.replace(/\W/g, '_') + '_' + cc + ' && stat -c %s program');
          entry.program_bytes = Number(size.out.trim());
        }
      }
      row[cc] = entry;
    }
    if (row.tcc) row.same_as_gcc = row.tcc.out === row.gcc.out && row.tcc.run_status === row.gcc.run_status;
    if (row.gcc && p.expected != null) row.gcc_matches_lesson = row.gcc.out === p.expected + '\n' && row.gcc.run_status === p.status;
    if (row.tcc && p.expected != null) row.tcc_matches_lesson = row.tcc.out === p.expected + '\n' && row.tcc.run_status === p.status;
    emit(row);
    summary.push(row);
  }
  // Diagnostics, once each.
  const byId = Object.fromEntries(programs.map((p) => [p.id, p]));
  for (const [name, src] of Object.entries(diagnostics(byId))) {
    const row = {part: 'diag', name, source: src.slice(0, 400)};
    for (const cc of compilers.filter((c) => c !== 'tcc1line')) {
      const c = await s.compile('diag-' + name + '-' + cc, COMPILERS[cc], src);
      const x = c.status ? null : await s.exec('diag-' + name + '-' + cc, 10);
      row[cc] = {status: c.status, err: c.err.slice(0, 3000), run: x && {status: x.status, out: x.out.slice(0, 200), err: x.err.slice(0, 200)}};
    }
    emit(row);
  }
  emit({part: 'lessons-end', ...(await s.close())});
  console.log('## program | gcc compile ms (guest median) | tcc compile ms | gcc run ms | tcc run ms | tcc same as gcc | tcc matches lesson | 1-line header');
  for (const r of summary) {
    const m = (e, k) => e && e[k] ? r1(median(e[k].filter((v) => v != null))) : '-';
    console.log('## ' + [r.id, m(r.gcc, 'compile_guest_ms'), m(r.tcc, 'compile_guest_ms'), m(r.gcc, 'run_guest_ms'), m(r.tcc, 'run_guest_ms'),
      r.same_as_gcc, r.tcc_matches_lesson, r.tcc1line ? (r.tcc1line.compile_status ? 'fails' : 'builds') : '-'].join(' | '));
  }
}

const HELLO = '#include <stdio.h>\n\nint main(void) {\n    printf("Hello, C!\\n");\n    return 0;\n}\n';

// Start-up trials, each in a fresh browser.
async function starts(origin, folder, tccsrc, snapshot) {
  const kinds = ['cold', ...(snapshot ? ['restore-gcc-demand', 'restore-gcc-packs', 'restore-tcc-full', ...(SNAP ? [] : ['restore-tcc-1line'])] : [])];
  const results = {};
  for (const network of ['loopback', 'limited']) {
    for (let i = 0; i < REPS; i++) {
      for (const kind of kinds) {
        const s = await session(origin, folder, {prepared: kind !== 'cold', network});
        const row = {part: 'start', kind, network, trial: i, restored: s.boot.restored, ready_ms: r1(s.boot.ready_ms)};
        try {
          if (kind === 'cold' || kind === 'restore-gcc-packs') row.prepare_ms = r1(await s.prepare());
          if (kind === 'restore-tcc-full' && !SNAP) await installTcc(s, tccsrc);
          const cc = kind.startsWith('restore-tcc-full') ? (SNAP ? TINY_SNAP : TINY_FULL) : kind === 'restore-tcc-1line' ? TINY_ONE : GCC;
          const src = kind === 'restore-tcc-1line' ? '#include <stdio.h>\n\nint main(void)\n{\n    puts("North");\n    return 0;\n}\n' : HELLO;
          row.compiles = [];
          for (let k = 0; k < 4; k++) {
            const c = await s.compile('start' + k, cc, src);
            row.compiles.push({status: c.status, page_ms: r1(c.page_ms), guest_ms: r1(c.guest_ms), err: c.err.slice(0, 200)});
          }
          if (kind === 'restore-tcc-full' || kind === 'restore-tcc-1line') {
            // GCC after TinyCC in the same session, without loading packs.
            const g = await s.compile('start-gcc', GCC, HELLO);
            row.gcc_after = {status: g.status, page_ms: r1(g.page_ms), guest_ms: r1(g.guest_ms)};
          }
          const x = await s.exec('start0');
          row.run = {status: x.status, out: x.out};
        } catch (e) {
          row.error = String(e);
        }
        Object.assign(row, await s.close());
        emit(row);
        const key = kind + ' / ' + network;
        (results[key] ??= []).push(row);
      }
    }
  }
  console.log('## start | n | ready ms | packs ms | 1st compile page ms | 2nd | 4th | gcc after');
  for (const [key, rows] of Object.entries(results)) {
    const col = (f) => r1(median(rows.map(f).filter((v) => v != null)));
    console.log('## ' + [key, rows.length, col((r) => r.ready_ms), col((r) => r.prepare_ms),
      col((r) => r.compiles?.[0]?.page_ms), col((r) => r.compiles?.[1]?.page_ms), col((r) => r.compiles?.[3]?.page_ms),
      col((r) => r.gcc_after?.page_ms)].join(' | '));
  }
}

async function main([output, programsFile, bigFile, tccsrc]) {
  const [version] = fs.readdirSync(path.join(output, 'runtime-linux'));
  const tree = path.join(output, 'runtime-linux', version);
  const snapshot = fs.existsSync(path.join(tree, 'prepared.gz'));
  const folder = '/runtime-linux/' + version + '/';
  const server = await serve({tree, prefixes: [folder], pages: new Map([['/check/', BLANK]])});
  const origin = 'http://127.0.0.1:' + server.port;
  emit({part: 'setup', version, snapshot, reps: REPS, parts: PARTS});
  try {
    const programs = JSON.parse(fs.readFileSync(programsFile, 'utf8'));
    const big = JSON.parse(fs.readFileSync(bigFile, 'utf8'));
    if (PARTS.includes('lessons')) await lessons(origin, folder, tccsrc, programs, big);
    if (PARTS.includes('starts')) await starts(origin, folder, tccsrc, snapshot);
  } finally {
    await server.close();
  }
}

main(process.argv.slice(2)).catch((e) => { console.error(e); process.exitCode = 1; });

// SANDBOX SPIKE ONLY (offline facts, course-and-lab-shared issue 46).
// Fact 7: boot the runtime from an unpacked archive on 127.0.0.1 with no other
// network, and check what a page on HTTPS Pages may load from 127.0.0.1.
// Fact 8: can a page on Pages read a GitHub release asset with fetch?
// Env: PLAIN_PORT (plain static server), CORS_PORT (same files, CORS headers),
//      FOLDER (version folder), CHROMIUM (optional browser binary).
const pw = require('playwright');

const PLAIN = process.env.PLAIN_PORT || '8123';
const CORS = process.env.CORS_PORT || '8124';
const FOLDER = process.env.FOLDER || 'v0.2.0-rc.1';
const PROBE = 'https://snowch-labs.github.io/pipeline-sandbox-course/probe/';
const SMALL = 'https://github.com/snowch-labs/course-and-lab-shared/releases/download/v0.1.0-rc.1/SHA256SUMS';
const LARGE = 'https://github.com/snowch-labs/course-and-lab-shared/releases/download/v0.1.0-rc.7/c-foundry-source.tar';
const out = (r) => console.log(JSON.stringify(r));

async function browser(name, options = {}) {
  const launch = {headless: true, ...options};
  if (name === 'chromium' && process.env.CHROMIUM) launch.executablePath = process.env.CHROMIUM;
  return pw[name].launch(launch);
}

async function withPage(b, contextOptions, fn) {
  const context = await b.newContext(contextOptions);
  const page = await context.newPage();
  const consoleLines = [], outside = [];
  page.on('console', (m) => consoleLines.push(m.type() + ': ' + m.text().slice(0, 300)));
  page.on('pageerror', (e) => consoleLines.push('pageerror: ' + e.message.slice(0, 300)));
  context.on('request', (r) => { if (!/^(http:\/\/127\.0\.0\.1|blob:|data:)/.test(r.url())) outside.push(r.url()); });
  try {
    return {result: await fn(page), console: consoleLines.slice(0, 25), requestsOffLoopback: outside.slice(0, 10)};
  } catch (error) {
    return {driverError: String(error.message || error).slice(0, 400), console: consoleLines.slice(0, 25)};
  } finally {
    await context.close();
  }
}

async function main() {
  for (const name of (process.env.BROWSERS || 'chromium,firefox,webkit').split(',')) {
    // 1. Offline archive: every request except loopback goes to a dead proxy.
    // (Playwright sends loopback through the proxy too unless it is listed in bypass.)
    let b = await browser(name, {proxy: {server: 'http://127.0.0.1:9', bypass: '127.0.0.1'}});
    out({browser: name, version: b.version(), test: 'archive boot from 127.0.0.1, no other network',
      ...await withPage(b, {}, async (page) => {
        const t = Date.now();
        await page.goto(`http://127.0.0.1:${PLAIN}/${FOLDER}/start.html`);
        await page.waitForFunction(() => window.__result, null, {timeout: 400000});
        const result = await page.evaluate(() => window.__result);
        const other = await page.context().newPage();
        const offLoopback = await other.goto('https://snowch-labs.github.io/', {timeout: 20000})
          .then((r) => 'reachable ' + r.status(), (e) => 'blocked: ' + e.message.split('\n')[0]);
        await other.close();
        return {wall_ms: Date.now() - t, ...result, pagesHostFromSameBrowser: offLoopback};
      })});
    await b.close();

    // 2. A page on HTTPS Pages reaching 127.0.0.1, and 3. release assets.
    b = await browser(name);
    const variants = [{label: 'default', options: {}}];
    variants.push({label: 'local-network-access granted', grant: ['local-network-access']});
    for (const v of variants) {
      out({browser: name, test: 'Pages page loading from 127.0.0.1 (' + v.label + ')',
        ...await withPage(b, v.options, async (page) => {
          let grant = null;
          if (v.grant) {
            try { await page.context().grantPermissions(v.grant, {origin: 'https://snowch-labs.github.io'}); grant = 'granted'; }
            catch (e) { grant = 'grant failed: ' + String(e.message).slice(0, 200); }
          }
          await page.goto(PROBE);
          await page.waitForFunction(() => window.__ready === true);
          return {grant,
            plainServer: await page.evaluate(([p, f]) => window.probe.local(p, f), [PLAIN, FOLDER]),
            corsServer: await page.evaluate(([p, f]) => window.probe.local(p, f, {boot: true}), [CORS, FOLDER]),
          };
        })});
    }
    out({browser: name, test: 'release asset fetch from a Pages page',
      ...await withPage(b, {}, async (page) => {
        await page.goto(PROBE);
        await page.waitForFunction(() => window.__ready === true);
        return {
          small: await page.evaluate((u) => window.probe.asset(u, true), SMALL),
          large: await page.evaluate((u) => window.probe.asset(u, false), LARGE),
        };
      })});
    await b.close();
  }
}

main().catch((e) => { out({fatal: String(e.stack || e)}); process.exitCode = 1; });

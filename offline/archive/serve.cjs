// SANDBOX SPIKE ONLY (offline facts, course-and-lab-shared issue 46).
// A small static server on 127.0.0.1 for local runs and the archive test.
// Usage: node serve.cjs PORT [--map /url/prefix/=DIR ...] [--gzip] [--cors] [--log]
//   --gzip  gzip responses as Pages does for browsers (Content-Length is the compressed size)
//   --cors  add Access-Control-Allow-Origin: * and Access-Control-Allow-Private-Network: true
const fs = require('node:fs');
const http = require('node:http');
const path = require('node:path');
const zlib = require('node:zlib');

const args = process.argv.slice(2);
const port = Number(args[0]);
const maps = [];
for (let i = 1; i < args.length; i++) if (args[i] === '--map') {
  const [prefix, dir] = args[++i].split('=');
  maps.push([prefix, path.resolve(dir)]);
}
const gzip = args.includes('--gzip'), cors = args.includes('--cors'), verbose = args.includes('--log');
const TYPES = {'.html': 'text/html; charset=utf-8', '.mjs': 'text/javascript; charset=utf-8',
  '.js': 'text/javascript; charset=utf-8', '.json': 'application/json; charset=utf-8',
  '.wasm': 'application/wasm', '.txt': 'text/plain; charset=utf-8', '.gz': 'application/gzip'};

http.createServer((req, res) => {
  const url = new URL(req.url, 'http://127.0.0.1');
  if (verbose) console.error(req.method, url.pathname, req.headers.origin || '');
  const extra = cors ? {'access-control-allow-origin': '*', 'access-control-allow-private-network': 'true',
    'access-control-allow-headers': '*'} : {};
  if (req.method === 'OPTIONS') { res.writeHead(204, extra); return res.end(); }
  const map = maps.filter(([p]) => url.pathname.startsWith(p)).sort((a, b) => b[0].length - a[0].length)[0];
  let file = map && path.join(map[1], decodeURIComponent(url.pathname.slice(map[0].length)));
  if (file && file.endsWith(path.sep)) file += 'index.html';
  if (!file || !file.startsWith(map[1]) || !fs.existsSync(file) || !fs.statSync(file).isFile()) {
    res.writeHead(404, {'content-type': 'text/plain', ...extra});
    return res.end('not found');
  }
  let body = fs.readFileSync(file);
  const headers = {'content-type': TYPES[path.extname(file)] || 'application/octet-stream',
    'cache-control': 'max-age=600', ...extra};
  if (gzip && !file.endsWith('.gz') && /gzip/.test(req.headers['accept-encoding'] || '')) {
    body = zlib.gzipSync(body, {level: 1});
    headers['content-encoding'] = 'gzip';
  }
  headers['content-length'] = body.length;
  res.writeHead(200, headers);
  res.end(req.method === 'HEAD' ? undefined : body);
}).listen(port, '127.0.0.1', () => console.error('serving on', port, JSON.stringify(maps)));

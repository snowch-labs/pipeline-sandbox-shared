"""SANDBOX SPIKE ONLY. Poll the test runtime site while a Pages deploy runs.

Prints one line per change of (status, length, body) for each probe, with a UTC
timestamp, and a summary of every status seen. Stops eleven minutes after the
deploy job of the same run completes (Pages sends max-age=600).
"""
import json
import os
import time
import urllib.error
import urllib.request

SITE = 'https://snowch-labs.github.io/pipeline-sandbox-shared/'
PROBES = [
    ('marker', 'GET', 'spike-marker.txt', False),
    ('marker-busted', 'GET', 'spike-marker.txt', True),
    ('v0-wasm', 'HEAD', 'v0/site/v86.wasm', True),
    ('v1-wasm', 'HEAD', 'v1/site/v86.wasm', True),
    ('pad', 'HEAD', 'pad/00.bin', True),
    ('index', 'HEAD', 'index.html', True),
]
AFTER = 660


def now():
    return time.strftime('%H:%M:%S', time.gmtime()) + f'.{int(time.time() * 1000) % 1000:03d}'


def probe(method, path, bust):
    url = SITE + path + (f'?t={time.time_ns()}' if bust else '')
    req = urllib.request.Request(url, method=method, headers={'Cache-Control': 'no-cache'} if bust else {})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            body = r.read(200).decode('latin-1').strip() if method == 'GET' else ''
            return (r.status, r.headers.get('Content-Length'), body), r.headers
    except urllib.error.HTTPError as e:
        return (e.code, e.headers.get('Content-Length'), ''), e.headers
    except Exception as e:  # noqa: BLE001
        return ('error', None, type(e).__name__), {}


def deploy_state():
    req = urllib.request.Request(
        f"https://api.github.com/repos/{os.environ['REPO']}/actions/runs/{os.environ['RUN']}/jobs",
        headers={'Authorization': 'Bearer ' + os.environ['GH_TOKEN'], 'Accept': 'application/vnd.github+json'})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            jobs = json.load(r)['jobs']
    except Exception:  # noqa: BLE001
        return None
    for job in jobs:
        if job['name'] == 'deploy':
            return job['status'], job.get('completed_at'), job.get('conclusion')
    return None


def main():
    last, seen, counts = {}, {}, {}
    ended, cycles, next_check = None, 0, 0
    start = time.time()
    while True:
        for name, method, path, bust in PROBES:
            state, headers = probe(method, path, bust)
            key = (name, state[0])
            counts[key] = counts.get(key, 0) + 1
            if last.get(name) != state:
                extra = {h: headers.get(h) for h in ('Age', 'X-Cache', 'X-Served-By', 'Last-Modified', 'ETag')
                         if headers and headers.get(h)}
                print(now(), name, state, extra, flush=True)
                last[name] = state
        cycles += 1
        if time.time() >= next_check:
            next_check = time.time() + 10
            state = deploy_state()
            if state and state[0] == 'completed' and ended is None:
                ended = time.time()
                print(now(), 'deploy job completed', state, flush=True)
        if ended and time.time() - ended > AFTER:
            break
        if time.time() - start > 40 * 60:
            print(now(), 'giving up after 40 minutes', flush=True)
            break
        time.sleep(0.5)
    print('cycles', cycles)
    for (name, status), n in sorted(counts.items(), key=str):
        print('count', name, status, n)


if __name__ == '__main__':
    main()

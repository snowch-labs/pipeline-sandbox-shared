"""SANDBOX SPIKE ONLY. Fetch every file of a spike layout from Pages and compare.

Usage: python3 -I spike/check.py LAYOUT
Rebuilds the expected tree with stage.py (pad files are random, so for them
only status and total size are compared), then GETs every file with identity
encoding and compares size and SHA-256.
"""
import hashlib
import sys
import tempfile
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import stage  # noqa: E402

SITE = 'https://snowch-labs.github.io/pipeline-sandbox-shared/'


def get(rel):
    req = urllib.request.Request(SITE + rel, headers={'Accept-Encoding': 'identity'})
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                if r.geturl() != SITE + rel:
                    return 'redirected', None, None
                h = hashlib.sha256()
                n = 0
                for block in iter(lambda: r.read(1 << 20), b''):
                    h.update(block)
                    n += len(block)
                return r.status, n, h.hexdigest()
        except urllib.error.HTTPError as e:
            return e.code, None, None
        except Exception as e:  # noqa: BLE001
            last = type(e).__name__
            time.sleep(2)
    return 'error ' + last, None, None


def main(layout):
    with tempfile.TemporaryDirectory() as temp:
        out = Path(temp)/'site'
        stage.main(layout, str(out))
        files = sorted(p for p in out.rglob('*') if p.is_file())
        expected = {}
        for p in files:
            rel = p.relative_to(out).as_posix()
            expected[rel] = (p.stat().st_size, None if rel.startswith('pad/') or rel == 'spike-marker.txt'
                             else stage.sha256(p))
    start = time.time()
    with ThreadPoolExecutor(8) as pool:
        results = dict(zip(expected, pool.map(get, expected)))
    bad, pad_bytes, pad_expected, served = [], 0, 0, 0
    for rel, (size, digest) in expected.items():
        status, n, got = results[rel]
        if status != 200:
            bad.append((rel, status))
            continue
        served += n
        if rel.startswith('pad/'):
            pad_bytes += n
            pad_expected += size
        elif digest and (n != size or got != digest):
            bad.append((rel, 'differs', n, size))
    print(f'checked {len(expected)} files in {time.time() - start:.1f}s, served bytes {served}')
    print(f'pad files: served {pad_bytes} bytes, built {pad_expected} bytes (random content, size only)')
    print('problems:', len(bad))
    for row in bad[:40]:
        print('  ', row)
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1]))

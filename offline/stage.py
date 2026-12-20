"""SANDBOX SPIKE ONLY (offline facts, course-and-lab-shared issue 46).

Build the runtime sandbox's Pages site for the offline tests.

Usage: python3 -I offline/stage.py LAYOUT TREE OUTDIR
  LAYOUT  full       the version folder is hosted; status.json says hosted
          retired    the version folder is removed; status.json says retired
          suspended  the version folder is removed; status.json says suspended
  TREE    the runtime tree that tools/capture/capture.cjs wrote, <out>/runtime-linux/<version>
          (not read for retired or suspended, but its name gives the version)
"""
import hashlib
import json
import os
import shutil
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
SITE = 'https://snowch-labs.github.io/'


def sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for block in iter(lambda: f.read(1 << 20), b''):
            h.update(block)
    return h.hexdigest()


def files(root):
    return sorted(p.relative_to(root).as_posix() for p in root.rglob('*') if p.is_file())


def main(layout, tree, out):
    assert layout in ('full', 'retired', 'suspended'), layout
    tree, out = Path(tree), Path(out)
    version = tree.name
    assert version.startswith('v'), version
    shutil.copytree(HERE.parent / 'pages', out)
    if layout == 'full':
        dest = out / version
        shutil.copytree(tree, dest)
        data = dest / 'profile-data.mjs'
        text = data.read_text()
        old, new = SITE + 'runtime-linux/' + version + '/', SITE + 'pipeline-sandbox-shared/' + version + '/'
        assert text.count(old) == 1, text.count(old)
        data.write_text(text.replace(old, new))
        for item in (HERE / 'version').iterdir():
            shutil.copy(item, dest / item.name)
        rows = [f for f in files(dest) if f != 'SHA256SUMS']
        (dest / 'SHA256SUMS').write_text(''.join(f'{sha256(dest / f)}  {f}\n' for f in rows))
        entries = [{'path': f, 'bytes': (dest / f).stat().st_size, 'sha256': sha256(dest / f)}
                   for f in files(dest)]
        manifest = {'version': version, 'files': entries,
                    'bytes': sum(e['bytes'] for e in entries), 'count': len(entries)}
        (dest / 'offline-manifest.json').write_text(json.dumps(manifest, separators=(',', ':')))
        print(f'version={version} files={manifest["count"]} bytes={manifest["bytes"]} '
              f'manifest_sha256={sha256(dest / "offline-manifest.json")}')
    state = {'full': 'hosted'}.get(layout, layout)
    status = {'schema': 'spike-1', 'versions': {version: {
        'state': state,
        'notice': {'hosted': 'This version is offered.',
                   'retired': 'This Linux version is no longer offered. Your saved copy still works.',
                   'suspended': 'This Linux version is suspended. See the incident notice.'}[state],
        'source': 'https://github.com/snowch-labs/runtime-linux/releases'}}}
    (out / 'status.json').write_text(json.dumps(status, indent=1) + '\n')
    (out / 'offline-marker.txt').write_text(
        f"{layout} {os.environ.get('GITHUB_RUN_ID', 'local')} {time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())}\n")
    print(f'layout={layout} site_files={len(files(out))}')


if __name__ == '__main__':
    main(*sys.argv[1:])

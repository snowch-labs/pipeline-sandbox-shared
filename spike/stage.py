"""SANDBOX SPIKE ONLY. Build the test runtime site for spike-runtime-pages.yml.

Usage: python3 -I spike/stage.py LAYOUT OUTDIR
"""
import hashlib
import os
import shutil
import subprocess
import sys
import tarfile
import time
from pathlib import Path

TAG = 'v0.1.0-rc.7'
OFFLINE = f'https://github.com/snowch-labs/course-and-lab-shared/releases/download/{TAG}/c-foundry-offline.tar'
OFFLINE_SHA256 = '608aed428bdddeb25cdb97ae2c9f0d492e3241b5e034033a4d6e5e0775609a1d'
PREFIX = 'web/c-foundry/linux/'
OLD_BIND = 'https://snowch-labs.github.io/c-foundry/linux/site/'
NEW_BIND = 'https://snowch-labs.github.io/pipeline-sandbox-shared/v0/site/'
TARGETS = {'t3a': 650_000_000, 't3b': 1_050_000_000, 't3c': 1_100_000_000}
PAD_FILES = 11


def sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for block in iter(lambda: f.read(1 << 20), b''):
            h.update(block)
    return h.hexdigest()


def runtime(dest):
    tar = Path('offline.tar')
    subprocess.run(['curl', '-fsSL', '--retry', '3', '-o', str(tar), OFFLINE], check=True)
    digest = sha256(tar)
    assert digest == OFFLINE_SHA256, digest
    with tarfile.open(tar, 'r:') as archive:
        members = []
        for m in archive.getmembers():
            if m.name.startswith(PREFIX) and m.name != PREFIX:
                m.name = m.name[len(PREFIX):]
                members.append(m)
        archive.extractall(dest, members=members, filter='data')
    tar.unlink()


def replace_once(path, old, new):
    text = path.read_text()
    assert text.count(old) == 1, (path, text.count(old))
    path.write_text(text.replace(old, new))


def totals(root):
    files = [p for p in root.rglob('*') if p.is_file()]
    return len(files), sum(p.stat().st_size for p in files)


def main(layout, out):
    out = Path(out)
    assert layout in ('t12', 't3a', 't3b', 't3c', 'restore'), layout
    shutil.copytree('pages', out)
    if layout != 'restore':
        runtime(out/'v0')
    if layout == 't12':
        replace_once(out/'v0/site/profile-data.mjs', OLD_BIND, NEW_BIND)
        loader = (out/'v0/site/loader.mjs').read_text()
        assert loader.count('cpu_cores: 1, acpi: true,') == 1
        (out/'v0/site/spike-loader-2core.mjs').write_text(
            loader.replace('cpu_cores: 1, acpi: true,', "cpu_cores: 2, parallel: 'auto', acpi: true,"))
        shutil.copytree(out/'v0', out/'v1')
    (out/'spike-marker.txt').write_text(f"{layout} {os.environ.get('GITHUB_RUN_ID', '')} "
                                        f"{time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())}\n")
    if layout in TARGETS:
        count, size = totals(out)
        pad = TARGETS[layout] - size
        assert pad > 0
        (out/'pad').mkdir()
        each = pad // PAD_FILES
        for i in range(PAD_FILES):
            n = each if i < PAD_FILES - 1 else pad - each * (PAD_FILES - 1)
            with open(out/'pad'/f'{i:02d}.bin', 'wb') as f:
                while n:
                    chunk = min(n, 1 << 24)
                    f.write(os.urandom(chunk))
                    n -= chunk
    count, size = totals(out)
    print(f'layout={layout} files={count} bytes={size}')
    if layout == 't12':
        for v in ('v0', 'v1'):
            print(v, totals(out/v))
            print(v, 'profile-data.mjs', sha256(out/v/'site/profile-data.mjs'))


if __name__ == '__main__':
    main(*sys.argv[1:])

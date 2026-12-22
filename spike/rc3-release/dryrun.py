# SPDX-License-Identifier: MIT
"""Sandbox only: the release and Pages steps of runtime-linux for one commit.

Run from a runtime-linux checkout. It calls runtime-linux's own release
tools, unchanged, against runtime-linux's live API, read only. It never
publishes, tags, attests or deploys. The steps that need the release
workflow's identity on runtime-linux main (identity(), the Checks push-run
lookup, the attest step, publish and recheck) cannot run here; each command
says which checks it runs instead. The release commit is not on GitHub yet: it
comes from release.bundle, so the comparison with the capture commit is made
with git here and not with GitHub's API.

Commands:
  plan                the plan job's read-only checks for COMMIT
  stage OUT CANDIDATE the stage step's checks, without identity: subjects and notes
  figures OUT         sets, kept-first files and kinds, from the offline manifest
  hosting OUT SITE    the Pages job: plan from the live API and the local build,
                      build the site (v0.2.0-rc.2 from its release), check it on
                      a local server that gzips as Pages does
"""
import gzip
import http.server
import json
import os
import subprocess
from pathlib import Path
import sys
import tempfile
import threading

ROOT = Path.cwd()
sys.path.insert(0, str(ROOT/'tools'/'release'))
import common  # noqa: E402
import hosting  # noqa: E402
import pipeline  # noqa: E402

COMMIT = os.environ['COMMIT']


def read(path):
    if not path.startswith('compare/'):
        return pipeline.api(path)
    base, head = path.removeprefix('compare/').split('...')
    git = (lambda *a: subprocess.run(['git', *a], check=True, capture_output=True, text=True).stdout)
    git('merge-base', '--is-ancestor', base, head)
    names = git('diff', '--no-renames', '--name-only', base, head).split('\n')
    say('compared with git here, not on GitHub:', base, head)
    return {'status': 'ahead', 'files': [{'filename': n} for n in names if n]}


def say(*a, **kw):
    print(*a, flush=True, **kw)


def plan():
    m = pipeline.manifest()
    snap = m['expect']['snapshot']
    want = {'run': int(os.environ['RUN']), 'sha256': os.environ['SHA256'], 'size': int(os.environ['SIZE'])}
    common.require(snap == want, f'Unexpected pin {snap}')
    tag = common.tag(pipeline.SITE, m['version'])
    drafts = pipeline.untouched(read, tag)
    say('tag', tag, 'absent; drafts:', [d['id'] for d in drafts])
    sample = {n: [1, str(i % 10) * 64] for i, n in enumerate(('inventory.json', 'SHA256SUMS', 'x'))}
    pipeline.render(m, sample, COMMIT, pipeline.notes_template(m))
    say('notes render with sample files')
    found = pipeline.located(read, snap, COMMIT)
    say('located', json.dumps(found))
    common.require(found['artifact'] == int(os.environ['ART']), 'Unexpected artifact')
    say('main is', read('commits/main')['sha'], '; not checked here: identity() and the Checks push run')


def stage(out, cand):
    m = pipeline.manifest()
    tag = common.tag(pipeline.SITE, m['version'])
    pipeline.untouched(read, tag)
    c = pipeline.candidate(Path(cand).read_text().split('candidate=', 1)[1].strip(), m)
    found = pipeline.examine(out, m, COMMIT)
    common.require(found == c, 'The files differ from what record saw')
    notes = pipeline.render(m, c, COMMIT, pipeline.notes_template(m))
    say('--- notes as published ---')
    say(notes)
    say('--- subjects to attest ---')
    say(pipeline.subjects(c), end='')
    say(len(c), 'release files,', sum(s for s, _ in c.values()), 'bytes')


def figures(out):
    m = pipeline.manifest()
    folder = Path(out)/'site'/common.pages_prefix(pipeline.SITE, m['version'])
    man = json.loads((folder/'offline-manifest.json').read_text())
    rows = {r['path']: r for r in man['files']}
    common.require(all(r.get('kind') in ('runtime', 'notice', 'licence') for r in rows.values()),
                   'A row without a known kind')
    kinds = {}
    for r in rows.values():
        kinds.setdefault(r['kind'], [0, 0])
        kinds[r['kind']][0] += 1
        kinds[r['kind']][1] += r['size']
    say('rows', len(rows), 'kinds', json.dumps(kinds))
    first = [p for p, r in rows.items() if r['kind'] in ('notice', 'licence')]
    say('kept first: manifest +', len(first), 'files,',
        f"{(sum(rows[p]['size'] for p in first) + (folder/'offline-manifest.json').stat().st_size) / 1e6:.2f} MB")
    sets = man.get('sets') or {}
    common.require('core' in sets and 'files' not in sets['core'], 'No core set')
    added = {p for s in sets.values() for p in s.get('files', [])}
    for name, s in sets.items():
        paths = s['files'] if name != 'core' else [p for p in rows if p not in added]
        size = sum(rows[p]['size'] for p in paths)
        say(f"set {name}: {len(paths)} files, {size:,} B, {size / 1e6:.1f} MB; {s.get('title', '')}")
    common.require(not [p for p in first if p in added], 'A notice or licence file outside core')
    snap = rows['prepared.gz']
    say('prepared.gz', snap['size'], snap['sha256'])


def serve(folder):
    """Answer as Pages does: gzip for .bin and .wasm, 404 otherwise."""
    class Handler(http.server.SimpleHTTPRequestHandler):
        def __init__(self, *a, **kw):
            super().__init__(*a, directory=str(folder), **kw)

        def log_message(self, *a):
            pass

        def send_head(self):
            path = Path(self.translate_path(self.path))
            if self.path.endswith(('.bin', '.wasm')) and path.is_file():
                body = gzip.compress(path.read_bytes())
                self.send_response(200)
                self.send_header('Content-Encoding', 'gzip')
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return None
            return super().send_head()
    server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def site(out, dest):
    m = pipeline.manifest()
    v = m['version']
    hosted, suspended, withdrawn, reasons = hosting.read_state()
    say('hosted.json', hosted)
    live = hosting.live_status()
    say('live status.json', json.dumps(live))
    versions = {}
    for name, r in hosting.published(read).items():
        digests = [a['digest'] for a in r['assets'] if a['name'] == 'inventory.json']
        common.require(len(digests) == 1, f'{name} has no inventory.json')
        versions[name] = digests[0].removeprefix('sha256:')
    common.require(v not in versions, f'{v} is published already')
    versions[v] = common.sha256_file(Path(out)/'release'/'inventory.json')
    say('versions, as the plan after publication would see them', json.dumps(versions))
    served, status = hosting.decide(hosted, suspended, withdrawn, versions, live, (), reasons)
    before = {x for x, s in ((live or {}).get('versions') or {}).items() if s.get('state') == 'hosted'}
    retiring = sorted(x for x in before if status['versions'].get(x, {}).get('state') == 'retired')
    # The swap is merged here and not deployed: a takedown must serve only what the site serves now.
    for down in (['v0.2.0-rc.2'], ['v0.2.0-rc.1']):
        t = hosting.plan(read, down, live)
        say('takedown of', down, 'now serves', t['served'], 'removes', t['removed'], 'removal only', t['removal_only'])
    listed = pipeline.release_state.consumers((ROOT/'release'/'consumers.json').read_bytes())
    say('retiring', retiring)
    try:
        pins = hosting.check_retiring(retiring, listed)
        say('no consumer holds them:', [(n, w, sorted(f)) for n, w, f in pins])
    except (ValueError, SystemExit) as error:
        say('THE REAL DEPLOY WOULD STOP HERE:', error)
    p = dict(served=served, removed=sorted(before - set(served)), status=status, removal_only=False,
             changed=status != live)
    say('plan', json.dumps(p))
    total = hosting.build(read, dest, p, local={v: out})
    say(f'site bytes {total:,}; code limit {common.SITE_LIMIT:,}; contract limit 1,000,000,000')
    common.require(total < 1_000_000_000, 'Over the contract limit')
    inventories = {v: common.read_json(Path(out)/'release'/'inventory.json')}
    with tempfile.TemporaryDirectory() as tmp:
        for other in served:
            if other != v:
                inventories[other], _ = hosting.fetched_inventory(read, other, tmp)
    server = serve(dest)
    origin = f'http://127.0.0.1:{server.server_address[1]}/'
    hosting.SITE = dict(hosting.SITE, origin=origin)
    pipeline.SITE = dict(pipeline.SITE, origin=origin)
    want = hosting.expectations(p, inventories)
    wrong = hosting.check(want, window=120, wait=5)
    server.shutdown()
    common.require(not wrong, f'Local check failed: {wrong}')
    say('local Pages check passed for', len(want), 'URLs, gzip decoded, both versions and the root files')
    say('status.json', (Path(dest)/pipeline.SITE['folder']/'status.json').read_text())


if __name__ == '__main__':
    a = sys.argv[1:]
    if a == ['plan']:
        plan()
    elif a[:1] == ['stage'] and len(a) == 3:
        stage(a[1], a[2])
    elif a[:1] == ['figures'] and len(a) == 2:
        figures(a[1])
    elif a[:1] == ['hosting'] and len(a) == 3:
        site(a[1], a[2])
    else:
        sys.exit(__doc__)

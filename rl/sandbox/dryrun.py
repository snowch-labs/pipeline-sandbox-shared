# SPDX-License-Identifier: MIT
"""Sandbox only: run runtime-linux's release tools against this repository.

Up to, not including, publication: no tag, release, attestation or Pages
deploy. The tools in rl/ are runtime-linux at a fixed commit, unchanged.
This wrapper only points them at this repository:
- REPO, REPOSITORY_ID, WORKFLOW and CAPTURE name this repository's files;
- the capture paths sit under rl/;
- checked() skips the Checks push run lookup. Pushes here use [skip ci], so
  that no other workflow of this repository runs. That lookup is unchanged
  from shared's pipeline.py, which this repository's own sandbox run proved.

Commands:
  plan                      pipeline.py plan
  artifact RUN ID DEST      pipeline.py artifact
  snapshot DIR              pipeline.py snapshot
  synthetic SNAPSHOT OUT    make.py on small fixtures, with the downloaded snapshot bytes
  record OUT                pipeline.py record
  stage OUT                 pipeline.py stage, with SUBJECTS
  hosting OUT SITE          hosting.py plan against the live API, then build and check
                            the site from OUT on a local server with gzip
  gate                      watch.py gate against the live API
"""
import gzip
import http.server
import json
import os
from pathlib import Path
import sys
import threading

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'tools'/'release'))
import common  # noqa: E402
import hosting  # noqa: E402
import pipeline  # noqa: E402
import watch  # noqa: E402

pipeline.REPO = 'snowch-labs/pipeline-sandbox-shared'
pipeline.REPOSITORY_ID = '1503704731'
pipeline.WORKFLOW = '.github/workflows/rl-dryrun.yml'
pipeline.CAPTURE = '.github/workflows/rl-capture.yml'
pipeline.CAPTURE_PATHS = ('rl/runtime/', 'rl/tools/capture/', 'rl/tools/base/', 'rl/tools/supplement/',
                          pipeline.CAPTURE)


def checked(env, read, head=True):
    sha = pipeline.identity(env)
    if head:
        common.require(read('commits/main')['sha'] == sha, 'main has moved on')
    else:
        common.require(pipeline.merged(read, sha), 'The commit is not on main')
    print('SANDBOX: Checks push run lookup skipped for', sha)
    return sha


pipeline.checked = checked
read = (lambda p: pipeline.api(p))


def synthetic(snapshot, out):
    import fixtures as fx
    import inventory as inv
    import make
    tmp = Path(out + '.work')
    state = (Path(snapshot)/'prepared.gz').read_bytes()
    tree = fx.tree(tmp/'tree', state=state)
    base = tmp/'complete-corresponding-source.tar.gz'
    base.write_bytes(fx.BASE_SOURCE)
    report = make.make(tree, fx.build(tmp/'build'), base, fx.VERSION, os.environ['GITHUB_SHA'], fx.sha(state),
                       len(state), out, pipeline.SITE, inv.policy(*fx.policy(tmp/'policy')), fx.sha(fx.RC4_INDEX),
                       fx.supplement(tmp/'supp'))
    print(json.dumps(report, indent=1))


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
    live = hosting.live_status()
    p = hosting.plan(read, live=live)
    print('Plan against the live API, no runtime-linux release here:', json.dumps(p))
    common.require(p['served'] == [] and p['changed'] is (p['status'] != live), 'Unexpected live plan')
    import fixtures as fx
    data = common.read_json(Path(out)/'release'/'inventory.json')
    p = dict(served=[fx.VERSION], removed=['v0.1.0'], removal_only=False,
             status={'runtime': 'runtime-linux', 'versions': {
                 'v0.1.0': {'state': 'retired'},
                 fx.VERSION: {'state': 'hosted', 'inventory_sha256': common.sha256_file(Path(out)/'release'/'inventory.json')}}})
    total = hosting.build(None, dest, p, local={fx.VERSION: out})
    print('Site bytes', total)
    server = serve(dest)
    origin = f'http://127.0.0.1:{server.server_address[1]}/'
    hosting.SITE = dict(hosting.SITE, origin=origin)
    pipeline.SITE = dict(pipeline.SITE, origin=origin)
    want = hosting.expectations(p, {fx.VERSION: data})
    wrong = hosting.check(want, window=60, wait=5)
    common.require(not wrong, f'Local check failed: {wrong}')
    print('Local Pages check passed for', len(want), 'URLs, gzip decoded, removed version gone')
    server.shutdown()


if __name__ == '__main__':
    a = sys.argv[1:]
    env = os.environ
    if a == ['plan']:
        pipeline.plan(env, read)
    elif a[:1] == ['artifact'] and len(a) == 4:
        snap = pipeline.manifest()['expect']['snapshot']
        print(json.dumps(pipeline.artifact(read, int(a[1]), int(a[2]), a[3], snap, env)))
    elif a[:1] == ['snapshot'] and len(a) == 2:
        print(json.dumps(pipeline.snapshot(a[1], pipeline.manifest()['expect']['snapshot'])))
    elif a[:1] == ['synthetic'] and len(a) == 3:
        synthetic(a[1], a[2])
    elif a[:1] == ['record'] and len(a) == 2:
        pipeline.record(env, a[1])
    elif a[:1] == ['stage'] and len(a) == 2:
        pipeline.stage(env, read, a[1], env['SUBJECTS'])
        print(Path(env['SUBJECTS']).read_text())
    elif a[:1] == ['hosting'] and len(a) == 3:
        site(a[1], a[2])
    elif a == ['gate']:
        issue = watch.open_issue(read)
        print('Open hosting issue:', issue and issue['number'], 'run:', watch.gate(env['GITHUB_EVENT_NAME'], issue, watch.now()))
    else:
        sys.exit(__doc__)

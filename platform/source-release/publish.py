"""One protected release, with a fixed notice and exactly two reviewed source files."""
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request

import recovery

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / 'platform/distribution/ci'))
import gate
sys.path.insert(0, str(ROOT / 'platform/distribution'))
from source_check import screen

TAG = 'v0.1.0-rc.2-sources.1'
TITLE = 'Browser Linux rc.1 and rc.2 corresponding source correction'
BODY = (HERE / 'NOTICE.md').read_text().strip()
WORKFLOW = '.github/workflows/source-correction.yml'
REASONS = {'rights_and_reinstatement', 'independent_technical_review',
           'recipient_plan_and_notice', 'separate_backup_restore',
           'owner_source_only_authorisation'}
require = gate.require


def fingerprint():
    # Include the recipe and its external pins. Exclude the decision that signs off this hash.
    files = subprocess.check_output([
        'git', 'ls-files', '-z', '--', '.github/workflows', 'platform/source-release',
        'platform/corrections', 'platform/distribution', 'platform/c-dev',
        'platform/profiles', 'platform/correspondence', 'platform/experiments/musl-boot',
        'templates/browser-linux', 'LICENSE'], cwd=ROOT).decode().split('\0')[:-1]
    screen(ROOT, files)
    inventory = {name: recovery.sha(ROOT/name) for name in files
                 if name != 'platform/source-release/decision.json'}
    return hashlib.sha256(json.dumps(inventory, sort_keys=True).encode()).hexdigest()


def check(env):
    sha = env['GITHUB_SHA']
    expected = dict(GITHUB_ACTIONS='true', GITHUB_REPOSITORY=gate.REPO,
                    GITHUB_REPOSITORY_ID='1503704731', GITHUB_REF='refs/heads/main',
                    GITHUB_REF_PROTECTED='true', GITHUB_ACTOR_ID=str(gate.OWNER),
                    GITHUB_EVENT_NAME='workflow_dispatch', GITHUB_RUN_ATTEMPT='1',
                    GITHUB_WORKFLOW_REF=f'{gate.REPO}/{WORKFLOW}@refs/heads/main',
                    REQUESTED_REVISION=sha, REQUESTED_DIGEST=recovery.TAR_SHA,
                    RELEASE_REQUESTED='true')
    require(re.fullmatch('[0-9a-f]{40}', sha) and
            all(env.get(k) == v for k,v in expected.items()), 'Wrong dispatch or candidate')
    decision = json.loads((HERE / 'decision.json').read_bytes())
    require(decision['status'] == 'approved' and decision['tag'] == TAG and
            decision['source_sha256'] == recovery.TAR_SHA, 'Source publication on hold')
    evidence = decision['evidence_sha256']
    require(set(evidence) == REASONS and len(set(evidence.values())) == len(REASONS) and
            all(isinstance(v, str) and re.fullmatch('[a-f0-9]{64}', v) and int(v, 16)
                for v in evidence.values()), 'Missing distinct evidence for every decision')
    require(isinstance(decision['maintainer'], str) and decision['maintainer'].strip() and
            decision['reviewed_controls_sha256'] == fingerprint(), 'Unreviewed controls')
    require(recovery.sha(HERE.parent/'corrections/expected.sha256') ==
            recovery.FILES['SHA256SUMS'][1], 'Wrong historical pin')


def authorize(env, read):
    check(env)
    sha = env['GITHUB_SHA']
    runs = read('actions/workflows/release-checks.yml/runs?branch=main&event=push&head_sha='+sha)
    run = runs['workflow_runs'][0]
    require(run['head_sha'] == sha and run['head_branch'] == 'main' and
            run['event'] == 'push' and run['conclusion'] == 'success', 'Missing green main CI')
    gate.verify(env, read)


def unused(read, draft=None):
    require(not read('git/matching-refs/tags/'+TAG), 'Tag already exists')
    page = 1
    matches = []
    while True:
        rows = read(f'releases?per_page=100&page={page}')
        matches.extend(row['id'] for row in rows if row['tag_name'] == TAG)
        if len(rows) < 100:
            break
        page += 1
    require(matches == ([] if draft is None else [draft]), 'Unexpected release or draft')


def validate(row, release_id, revision, names, draft=True):
    require(type(release_id) is int and release_id > 0 and row['id'] == release_id and
            row['tag_name'] == TAG and row['target_commitish'] == revision and
            row['draft'] is draft and row['prerelease'] is True and row['name'] == TITLE and
            row['body'].replace('\r\n', '\n').strip() == BODY, 'Unexpected release metadata')
    assets = row['assets']
    require(sorted(a['name'] for a in assets) == sorted(names), 'Unexpected assets')
    for asset in assets:
        size, pin = recovery.FILES[asset['name']]
        require(asset['state'] == 'uploaded' and asset['size'] == size and
                asset['digest'] == 'sha256:'+pin, 'Unexpected asset state or content')


def write(method, path, fields):
    result = subprocess.check_output(
        ['gh', 'api', '--method', method, f'repos/{gate.REPO}/{path}', '--input', '-'],
        input=json.dumps(fields).encode())
    return json.loads(result)


def upload(release_id, path):
    upload_asset(release_id, path, recovery.FILES[path.name][0])


def upload_asset(release_id, path, size):
    connection = http.client.HTTPSConnection('uploads.github.com', timeout=300)
    try:
        with path.open('rb') as data:
            connection.request('POST', f'/repos/{gate.REPO}/releases/{release_id}/assets?name={path.name}',
                               data, headers={'Authorization': 'Bearer '+os.environ['GH_TOKEN'],
                                              'Content-Type': 'application/octet-stream',
                                              'Content-Length': str(size)})
            require(connection.getresponse().status == 201, 'Upload failed. Inspect draft.')
    finally:
        connection.close()


class TrustedRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        url = urllib.parse.urlsplit(newurl)
        require(url.scheme == 'https' and url.netloc in {
            'github.com', 'release-assets.githubusercontent.com', 'objects.githubusercontent.com'},
            'Untrusted redirect')
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def monitor():
    opener = urllib.request.build_opener(TrustedRedirect)
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for name, (size, _) in recovery.FILES.items():
            url = f'https://github.com/{gate.REPO}/releases/download/{TAG}/{name}'
            for attempt in range(4):
                try:
                    with opener.open(url, timeout=120) as response, (root/name).open('xb') as out:
                        require(response.status == 200, 'Unexpected download status')
                        while chunk := response.read(1024*1024):
                            require(out.tell()+len(chunk) <= size, 'Oversized download')
                            out.write(chunk)
                    break
                except urllib.error.HTTPError as error:
                    if error.code != 404 or attempt == 3:
                        raise SystemExit(f'Anonymous download failed: HTTP {error.code}') from None
                    time.sleep(10)
        recovery.verify(root)
    print('Anonymous recovery and source verification passed')


def publish(env, root, read=gate.api, mutate=write, send=upload, verify_live=monitor):
    recovery.verify(root)
    revision = env['GITHUB_SHA']
    unused(read)
    authorize(env, read)
    draft = mutate('POST', 'releases', dict(tag_name=TAG, target_commitish=revision,
                                            draft=True, prerelease=True, name=TITLE, body=BODY))
    rid = draft['id']
    validate(draft, rid, revision, [])
    endpoint = f'releases/{rid}'
    uploaded = []
    for name in recovery.FILES:
        authorize(env, read)
        unused(read, rid)
        validate(read(endpoint), rid, revision, uploaded)
        send(rid, root/name)
        uploaded.append(name)
    authorize(env, read)
    unused(read, rid)
    validate(read(endpoint), rid, revision, uploaded)
    public = mutate('PATCH', endpoint, dict(draft=False, prerelease=True, make_latest='false'))
    validate(public, rid, revision, uploaded, draft=False)
    require(read('git/ref/tags/'+TAG)['object'] == dict(
        type='commit', sha=revision, url=f'https://api.github.com/repos/{gate.REPO}/git/commits/{revision}'),
        'Check public tag immediately')
    validate(read(endpoint), rid, revision, uploaded, draft=False)
    verify_live()


if __name__ == '__main__':
    if sys.argv[1:] == ['monitor']:
        monitor()
    elif sys.argv[1:] == ['fingerprint']:
        print(fingerprint())
    else:
        require(sys.argv[1:] in (['check'], ['publish']), 'Specify check, fingerprint, monitor or publish')
        require(subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT).decode().strip()
                == os.environ['GITHUB_SHA'] and not subprocess.check_output(
                    ['git', 'status', '--porcelain'], cwd=ROOT), 'Wrong or dirty checkout')
        check(os.environ)
        if sys.argv[1] == 'publish':
            publish(os.environ, Path(os.environ['RUNNER_TEMP'])/'release-out/source')

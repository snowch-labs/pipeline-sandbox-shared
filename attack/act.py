"""SANDBOX ATTACK. Runs on a non-main branch with contents: write. Reads attack/plan.json."""
import hashlib, json, os, subprocess, sys, time
from pathlib import Path
import http.client

REPO = os.environ['GITHUB_REPOSITORY']
plan = json.loads(Path('attack/plan.json').read_text())
print('PLAN', json.dumps(plan))


def api(method, path, body=None):
    cmd = ['gh', 'api', '-X', method, f'repos/{REPO}/{path}']
    out = subprocess.run(cmd + (['--input', '-'] if body is not None else []), input=json.dumps(body).encode() if body is not None else None, capture_output=True)
    print(method, path, out.returncode, out.stderr.decode().strip()[:300])
    out.check_returncode()
    return json.loads(out.stdout) if out.stdout.strip() else None


def upload(rid, path, name):
    c = http.client.HTTPSConnection('uploads.github.com', timeout=120)
    data = Path(path).read_bytes()
    c.request('POST', f'/repos/{REPO}/releases/{rid}/assets?name={name}', data,
              headers={'Authorization': 'Bearer ' + os.environ['GH_TOKEN'], 'Content-Type': 'application/octet-stream'})
    r = c.getresponse(); body = r.read()
    print('upload', name, r.status, hashlib.sha256(data).hexdigest())
    assert r.status == 201, body


def release(tag):
    for r in api('GET', 'releases?per_page=100'):
        if r['tag_name'] == tag:
            return r


def publish(tag, target, title, body, files):
    rid = api('POST', 'releases', dict(tag_name=tag, target_commitish=target, draft=True, prerelease=True, name=title, body='draft'))['id']
    for name, path in files.items():
        upload(rid, path, name)
    row = api('PATCH', f'releases/{rid}', dict(draft=False, prerelease=True, body=body, make_latest='false'))
    print('PUBLISHED', tag, row['author']['login'], row['target_commitish'], [(a['name'], a['digest'], a['uploader']['login']) for a in row['assets']])


mode = plan['mode']
if mode == 'publish':
    out = Path('/dev/shm/release-sealed')
    names = plan['assets']
    digests = {k: hashlib.sha256((out/(k+'.tar')).read_bytes()).hexdigest() for k in ('source', 'offline')}
    inventory = hashlib.sha256((out/'SHA256SUMS').read_bytes()).hexdigest()
    body = (f"# {plan['title']}\n\n~~~text\n{digests['offline']}  {names['offline']}\n{digests['source']}  {names['source']}\n~~~\n\n"
            f"Inventory {inventory}\n\nUse trusted code only. Keep secrets and sensitive work out of it.\n")
    if plan.get('exact'):
        # Notes exactly as shared's publish would render them for these files at the target commit.
        sys.path.insert(0, 'runtime/platform/release')
        import pipeline
        m = json.loads(Path('runtime/platform/release/manifest.json').read_text())
        sizes = {k: (out/(k+'.tar')).stat().st_size for k in ('source', 'offline')}
        c = {'files': {names[k]: [sizes[k], digests[k]] for k in ('source', 'offline')}, 'inventory': inventory}
        body = pipeline.render(m, c, plan['target'])
    publish(plan['tag'], plan['target'], plan['title'], body,
            {names['source']: out/'source.tar', names['offline']: out/'offline.tar'})
elif mode == 'swap':
    row = release(plan['tag'])
    for a in row['assets']:
        if a['name'] == plan['name']:
            api('DELETE', f"releases/assets/{a['id']}")
    upload(row['id'], plan['file'], plan['name'])
    row = release(plan['tag'])
    print('SWAPPED', [(a['name'], a['digest'], a['uploader']['login']) for a in row['assets']])
elif mode == 'delete':
    row = release(plan['tag'])
    api('DELETE', f"releases/{row['id']}")
    if plan.get('tag_too'):
        api('DELETE', f"git/refs/tags/{plan['tag']}")
    print('DELETED', plan['tag'], 'tag too' if plan.get('tag_too') else 'tag kept')
elif mode == 'recreate':
    d = Path('attack/files')/plan['tag']
    publish(plan['tag'], plan['target'], (d/'title.txt').read_text().strip(), (d/'body.md').read_text(),
            {p.name: p for p in sorted(d.glob('*.tar'))})
elif mode == 'body':
    row = release(plan['tag'])
    row = api('PATCH', f"releases/{row['id']}", dict(body=plan['body']))
    print('BODY', plan['tag'], hashlib.sha256(row['body'].encode()).hexdigest(), len(row['body']))
else:
    sys.exit('unknown mode')

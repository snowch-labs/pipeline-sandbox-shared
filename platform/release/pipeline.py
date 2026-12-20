# SPDX-License-Identifier: MIT
"""Build, publish and verify the release that manifest.json describes.

Merging a reviewed change to protected main is the approval. The release
workflow runs once the push checks for that commit pass. It needs no inputs
and no further approval. See README.md.
"""
import base64
import contextlib
import hashlib
import html.parser
import http.client
import json
import os
from pathlib import Path, PurePosixPath
import re
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.request

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent/'source-release'))
import publish as delivery
from publish import gate

require = gate.require
REPO = gate.REPO
WORKFLOW = '.github/workflows/release.yml'
# The exact certificate identity of the publish job. --signer-workflow would match it as a prefix.
SIGNER = f'https://github.com/{REPO}/{WORKFLOW}@refs/heads/main'
CHECKS = '.github/workflows/release-checks.yml'
MANIFEST = 'platform/release/manifest.json'
SEALED = Path('/dev/shm/release-sealed')
PAIR = ('source.tar', 'offline.tar', 'SHA256SUMS')
MARK = 'Do not publish. Release pipeline draft'
WARNING = 'Use trusted code only'
SECRETS = 'Keep secrets and sensitive work out of it.'
# C Foundry's rule for the course home page, site/index.html at the course revision.
HOME = ('Use trusted code only', 'Keep secrets out of the guest')
LAUNCH = 'linux/site/index.html'
LICENCES = ('GPL-2.txt', 'LGPL-2.txt', 'LGPL-2.1.txt')
# Course rows SHA256SUMS must list, as the course builder ships them. C Foundry's release.py
# requires the same rows. Listed rows must exist with their digests, so all of these are deployed.
LISTED = (LAUNCH, 'linux/release.mjs', 'review/index.html', 'review/source-supplement.tar',
          *('review/'+name for name in LICENCES))
BOT = 'github-actions[bot]'
COMMIT = re.compile('[0-9a-f]{40}')
DIGEST = re.compile('[0-9a-f]{64}')
EXPECT = {'source_sha256', 'fixed_inventory_sha256', 'profile_sha256'}
ROW = re.compile('([0-9a-f]{64})  (.+)')
# As C Foundry's VERSION in release.py: ASCII digits only and no leading zeros. Python's \d also
# matches digits of other scripts.
NUMBER = '(?:0|[1-9][0-9]*)'
TAG = re.compile(fr'v{NUMBER}\.{NUMBER}\.{NUMBER}-rc\.{NUMBER}')
# As C Foundry's release.py: lesson files come from the course, the bundle adds only these.
RUNTIME = ('linux/', 'review/')
MIRROR = 'pipeline-sandbox-shared/'
# C Foundry fetches the shared source row from shared Pages, at this address plus the row's path.
PAGES = 'https://snowch-labs.github.io/'
# C Foundry's limits: each release file, the deployed site, and its manifest read.
MAX_ASSET = 3 * 1024**3
SITE_LIMIT = 1024**3
MARKER_ROOM = 64 * 1024
MANIFEST_LIMIT = 100_000
# The contents API returns no content for a file over 1 MiB.
CONTENTS_LIMIT = 1024**2
VARIES = ('prepared.gz', 'trial.mjs', 'profile-data.mjs')
NOTICES = ('OFFLINE.md', 'BUILD-LICENSE.txt')
ATTEMPTS = 8
WAIT = 15
READS = 7
READ_WAIT = 10
PROOF_TRIES = 3
PROOF_WAIT = 10


class Unsure(Exception):
    """GitHub gave no definite answer in time. Nothing is withdrawn on this."""


class Unproven(SystemExit):
    """gh attestation verify did not pass. Its output does not tell a missing attestation from an outage."""


def digest(stream):
    return hashlib.file_digest(stream, 'sha256').hexdigest()


def text(value):
    return isinstance(value, str)


def pins(m):
    return m.get('expect', {})


def load(path=None):
    """Return the next release, or None when manifest.json is null."""
    raw = (path or HERE/'manifest.json').read_bytes()
    require(len(raw) <= MANIFEST_LIMIT, f'manifest.json is over {MANIFEST_LIMIT} bytes. C Foundry reads no more.')
    m = json.loads(raw)
    if m is None:
        return None
    require(isinstance(m, dict) and {'tag', 'title', 'notes', 'course', 'assets'} <= set(m)
            <= {'tag', 'title', 'notes', 'course', 'assets', 'expect'}, 'Unexpected manifest fields')
    require(text(m['tag']) and TAG.fullmatch(m['tag']) and len(m['tag']) <= 64,
            'Unexpected tag. Use vX.Y.Z-rc.N with ASCII digits and no leading zeros.')
    require(text(m['title']) and m['title'] and m['title'].strip() == m['title']
            and '\n' not in m['title'], 'Unexpected title')
    require(text(m['notes']) and re.fullmatch(r'notes/[A-Za-z0-9_-][A-Za-z0-9._-]*\.md', m['notes'])
            and (HERE/m['notes']).is_file(), 'Unexpected notes path')
    course = m['course']
    require(isinstance(course, dict) and set(course) == {'repository', 'revision'}
            and text(course['repository'])
            and re.fullmatch(r'snowch-labs/[a-z0-9][a-z0-9-]*', course['repository'])
            and text(course['revision']) and COMMIT.fullmatch(course['revision']), 'Unexpected course')
    assets = m['assets']
    require(isinstance(assets, dict) and set(assets) == {'source', 'offline'}
            and all(text(v) and re.fullmatch(r'[a-z0-9][a-z0-9.-]*\.tar', v) for v in assets.values())
            and assets['source'] != assets['offline'], 'Unexpected asset names')
    expect = pins(m)
    require(isinstance(expect, dict) and set(expect) <= EXPECT
            and all(text(v) and DIGEST.fullmatch(v) for v in expect.values()), 'Unexpected pins')
    return m


def identity(env):
    """Accept only this workflow, on protected main of this repository."""
    expected = dict(GITHUB_ACTIONS='true', GITHUB_REPOSITORY=REPO, GITHUB_REPOSITORY_ID='1503704731',
                    GITHUB_REF='refs/heads/main', GITHUB_REF_PROTECTED='true',
                    GITHUB_WORKFLOW_REF=f'{REPO}/{WORKFLOW}@refs/heads/main')
    for key, value in expected.items():
        require(env.get(key) == value, 'Unexpected ' + key)
    require(env.get('GITHUB_EVENT_NAME') in ('workflow_run', 'workflow_dispatch'), 'Unexpected event')
    sha = env.get('GITHUB_SHA', '')
    require(COMMIT.fullmatch(sha), 'Unexpected commit')
    return sha


def checkout():
    return subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=HERE).decode().strip()


def merged(read, commit):
    """The commit is on main of this repository."""
    # ahead: main has the commit and more. identical: the commit is main.
    return read(f'compare/{commit}...main')['status'] in ('ahead', 'identical')


def checked(env, read, head=True):
    """Run only for a commit on main whose push checks passed.

    Building needs the current head of main. Verifying an earlier publication
    does not, so a release whose run died after publication can be checked later.
    """
    sha = identity(env)
    require(checkout() == sha, 'The checkout is not the commit being released')
    if head:
        require(read('commits/main')['sha'] == sha,
                'main has moved on. The run for the new head of main will release it.')
    else:
        require(merged(read, sha), 'The commit is not on main')
    rows = read(f'actions/workflows/release-checks.yml/runs?branch=main&event=push&head_sha={sha}')
    rows = rows['workflow_runs']
    # A re-run keeps the run's id and puts it back in progress. When it passes, it starts another release run.
    require(not rows or rows[0].get('head_sha') != sha or rows[0].get('status') == 'completed',
            'The release-checks run for this commit is running again, for example after a re-run. '
            'This run stops. The release run it starts when it passes will do the release.')
    expected = dict(head_sha=sha, head_branch='main', event='push', path=CHECKS,
                    status='completed', conclusion='success')
    require(rows and all(rows[0].get(k) == v for k, v in expected.items())
            and rows[0]['head_repository']['full_name'] == REPO,
            'The latest release-checks push run for this commit did not pass')
    return sha


def upstream(path):
    """Read another public repository, such as the course."""
    return json.loads(subprocess.check_output(['gh', 'api', path]))


def on_main(m):
    """The course revision must be on the course's main, where its review happened."""
    course = m['course']
    status = upstream(f"repos/{course['repository']}/compare/{course['revision']}...main")['status']
    # ahead: main has the revision and more. identical: the revision is main.
    require(status in ('ahead', 'identical'), f"Course revision is not on main of {course['repository']}")


def blob(m, path):
    """A file of the course at the course revision."""
    course = m['course']
    found = upstream(f"repos/{course['repository']}/contents/{path}?ref={course['revision']}")
    require(found.get('type', 'file') == 'file', 'Unexpected course file '+path)
    large = (f'{path} at the course revision is over 1 MiB, the most the release reads through the contents API.'
             + (' C Foundry refuses a home page that large.' if path == 'site/index.html' else '')
             + ' Make it smaller.')
    require(found.get('size', 0) <= CONTENTS_LIMIT, large)
    # For a large file the API answers with encoding "none" and no content.
    require(found['encoding'] != 'none', f'{path} at the course revision is too large for the contents API, '
            'which returns no content for it. Make it smaller.')
    require(found['encoding'] == 'base64', 'Unexpected course file '+path)
    data = base64.b64decode(found['content'])
    require(len(data) <= CONTENTS_LIMIT, large)
    return data


class Visible(html.parser.HTMLParser):
    """Text and link targets a reader sees without scripts: not in script, style, template or hidden."""
    VOID = {'area', 'base', 'br', 'col', 'embed', 'hr', 'img', 'input', 'link', 'meta', 'source', 'track', 'wbr'}
    CONCEALED = {'script', 'style', 'template'}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack, self.text, self.links = [], [], []

    def hidden(self):
        return any(concealed for _, concealed in self.stack)

    def handle_starttag(self, tag, attrs):
        concealed = tag in self.CONCEALED or any(name == 'hidden' for name, _ in attrs)
        if tag == 'a' and not (concealed or self.hidden()):
            self.links += [value for name, value in attrs if name == 'href']
        if tag not in self.VOID:
            self.stack.append((tag, concealed))

    def handle_startendtag(self, tag, attrs):
        # HTML ignores the slash, so <div hidden/> stays open.
        self.handle_starttag(tag, attrs)

    def handle_endtag(self, tag):
        for i in range(len(self.stack)-1, -1, -1):
            if self.stack[i][0] == tag:
                del self.stack[i:]
                return

    def handle_data(self, data):
        if not self.hidden():
            self.text.append(' '.join(data.split()))


def home(m):
    """C Foundry refuses a release whose course home page lacks the warning or the guest link."""
    page = Visible()
    page.feed(blob(m, 'site/index.html').decode())
    page.close()
    for sentence in HOME:
        require(any(sentence in text for text in page.text),
                f'site/index.html must say "{sentence}" in visible static HTML')
    require(LAUNCH in page.links, f'site/index.html must link to {LAUNCH} in visible static HTML')


def harness(text):
    """The shared revision that the course build pins as REV in its build.py."""
    found = re.findall(r"^REV = '([0-9a-f]{40})'$", text, re.M)
    require(len(found) == 1, 'Expected one REV line with a full commit in the course build.py')
    return found[0]


def pinned(m, read):
    """The shared harness the course build uses must be on shared main."""
    rev = harness(blob(m, 'build.py').decode())
    require(merged(read, rev), f'The course build.py pins shared revision {rev}, which is not on main')
    return rev


def tree(git, revision):
    """Hash site/ at the revision as C Foundry does: regular files only."""
    files = {}
    for entry in git('ls-tree', '-r', '-z', '--full-tree', revision, 'site').decode().split('\0'):
        if entry:
            meta, path = entry.split('\t', 1)
            mode, kind, ident = meta.split()
            require(kind == 'blob' and mode in ('100644', '100755'), 'Unexpected lesson entry '+path)
            files[path.removeprefix('site/')] = hashlib.sha256(git('cat-file', 'blob', ident)).hexdigest()
    return files


def precheck(env, root=Path('course')):
    """Before the long build: site/ matches course.sha256 and build.py pins the harness the plan checked."""
    revision, expected = env.get('REVISION', ''), env.get('HARNESS', '')

    def git(*args):
        return subprocess.check_output(['git', '-C', str(root), *args])
    require(git('rev-parse', 'HEAD').decode().strip() == revision, 'The course checkout is not the course revision')
    require(tree(git, revision) == listing(git('show', revision+':course.sha256').decode()),
            'site/ differs from course.sha256 at '+revision)
    require(harness(git('show', revision+':build.py').decode()) == expected,
            'The course build.py pins a different shared revision from the one the plan checked')


def listing(data):
    """Read SHA256SUMS rows as C Foundry's release.py does."""
    rows = {}
    for line in data.splitlines():
        found = ROW.fullmatch(line)
        require(found and found[2] not in rows, 'Malformed inventory row')
        path = PurePosixPath(found[2])
        # Safe normal form: relative, no "..", and written as Python normalises it.
        require(not path.is_absolute() and '..' not in path.parts and str(path) == found[2],
                'Unsafe path '+found[2])
        rows[found[2]] = found[1]
    require(rows, 'Empty inventory')
    return rows


def reviewed(m):
    """The course's own lesson pins, course.sha256 at the course revision."""
    return listing(blob(m, 'course.sha256').decode())


def lessons(inventory, m, pins):
    """Refuse a bundle the course would refuse: lessons as reviewed, extra files only under RUNTIME."""
    prefix = m['course']['repository'].split('/')[1] + '/'
    rows = listing(inventory.decode())
    mirror = [name for name in rows if not name.startswith(prefix)]
    require(len(mirror) == 1 and mirror[0].startswith(MIRROR), 'Expected one shared source row')
    shipped = {name[len(prefix):]: pin for name, pin in rows.items() if name.startswith(prefix)}
    for name, pin in pins.items():
        require(shipped.get(name) == pin, 'Lesson differs from course.sha256: ' + name)
    for name in shipped:
        require(name in pins or name.startswith(RUNTIME), 'Unreviewed course file ' + name)
    require('release.json' not in shipped, 'The inventory uses the course marker path')


def releases(read, tag):
    """Every release for the tag that this token can see. Drafts need contents: write."""
    rows, page = [], 1
    while True:
        batch = read(f'releases?per_page=100&page={page}')
        rows += [r for r in batch if r['tag_name'] == tag]
        if len(batch) < 100:
            return rows
        page += 1


def tagged(read, tag):
    return [r for r in read('git/matching-refs/tags/'+tag) if r['ref'] == 'refs/tags/'+tag]


def site(m):
    return f"https://snowch-labs.github.io/{m['course']['repository'].split('/')[1]}/linux/site/"


def fingerprints(bundle, inventory, m):
    """Recompute build.sh's fixed inventory and profile digests from the bundle."""
    course = m['course']['repository'].split('/')[1]
    varying = tuple(f'  {course}/linux/site/{name}'.encode() for name in VARIES)
    lines = inventory.split(b'\n')
    if lines[-1] == b'':
        lines.pop()
    fixed = hashlib.sha256(b''.join(line+b'\n' for line in lines if not line.endswith(varying))).hexdigest()
    folder = f'web/{course}/linux/site/'
    trial = bundle.extractfile(folder+'trial.mjs').read().decode()
    head, tail = 'export const spec=', ',options={tiny:true,stdin:true};\n'
    require(trial.startswith(head) and trial.endswith(tail), 'Unexpected trial.mjs')
    # JSON.stringify([SITE_URL, spec]). The spec text in trial.mjs is JSON.stringify(spec).
    binding = '[' + json.dumps(site(m), ensure_ascii=False) + ',' + trial[len(head):-len(tail)] + ']'
    suffix = ('export const hosted=' + json.dumps(binding, ensure_ascii=False) + ';\n').encode()
    profile = bundle.extractfile(folder+'profile-data.mjs').read()
    require(profile.endswith(suffix), 'The profile does not end with its hosted binding')
    return fixed, hashlib.sha256(profile[:-len(suffix)]).hexdigest()


def regular(archive, name):
    """Read a member as C Foundry does: None when absent, otherwise it must be a regular file."""
    try:
        item = archive.getmember(name)
    except KeyError:
        return None
    require(item.isfile(), 'Not a regular file: '+name)
    return item


def tar(path):
    try:
        return tarfile.open(path, 'r:')
    except tarfile.TarError as error:
        raise SystemExit(f'{path.name} is not a tar file: {error}') from None


def unpacked(bundle, sources, inventory, m):
    """Find and hash every SHA256SUMS row where C Foundry unpacks it. Return the shared source row.

    A course row comes from web/<course>/ in the bundle, or else from <course>/ in
    source.tar. The one shared row comes from source.tar.
    """
    prefix = m['course']['repository'].split('/')[1] + '/'
    rows = listing(inventory.decode())
    mirror = [name for name in rows if not name.startswith(prefix)]
    require(len(mirror) == 1 and mirror[0].startswith(MIRROR), 'Expected one shared source row')
    item = regular(sources, mirror[0])
    require(item, 'source.tar does not contain the shared source row '+mirror[0])
    require(digest(sources.extractfile(item)) == rows[mirror[0]],
            'The shared source in source.tar differs from SHA256SUMS')
    shared = (mirror[0], item.size, rows[mirror[0]])
    names = [name[len(prefix):] for name in rows if name.startswith(prefix)]
    for name in LISTED:
        require(name in names, f'SHA256SUMS must list {prefix}{name}')
    total = 0
    for name in names:
        archive, item = bundle, regular(bundle, 'web/'+prefix+name)
        if not item:
            archive, item = sources, regular(sources, prefix+name)
        require(item, 'Missing course file '+name)
        require(digest(archive.extractfile(item)) == rows[prefix+name], 'Course file differs from SHA256SUMS: '+name)
        total += item.size
    # C Foundry writes each row to its path, so no row may be the folder of another.
    folders = {str(parent) for name in names for parent in PurePosixPath(name).parents}
    require(not folders & set(names), 'A course file in SHA256SUMS is also a folder')
    # C Foundry adds a small release.json before it checks the size. Leave room for it.
    require(total + MARKER_ROOM < SITE_LIMIT, 'The course files exceed the GitHub Pages size limit')
    return shared


def inspect(root, m):
    """Check the pair agrees with itself and with any pins in the manifest."""
    return examine(root, m)[0]


def examine(root, m):
    """inspect, and also return the shared source row that shared Pages must serve."""
    for name in PAIR:
        require((root/name).is_file() and not (root/name).is_symlink(), 'Missing '+name)
    require(sorted(p.name for p in root.iterdir()) == sorted(PAIR), 'Unexpected files beside the pair')
    with (root/'source.tar').open('rb') as stream:
        source = digest(stream)
    with (root/'offline.tar').open('rb') as stream:
        offline = digest(stream)
    inventory = hashlib.sha256((root/'SHA256SUMS').read_bytes()).hexdigest()
    web = 'web/' + m['course']['repository'].split('/')[1] + '/'
    layout = ('source.tar', 'SHA256SUMS', web+'index.html', web+LAUNCH,
              *(web+'linux/site/'+n for n in VARIES[1:]))
    notices = (*NOTICES, *(web+'review/'+n for n in LICENCES))
    with tar(root/'offline.tar') as bundle, tar(root/'source.tar') as sources:
        members = {e.name: e for e in bundle.getmembers()}
        require(all(n in members and members[n].isfile() for n in layout), 'The bundle layout changed')
        require(all(n in members and members[n].isfile() for n in notices),
                'The bundle must carry OFFLINE.md, BUILD-LICENSE.txt and the GPL and LGPL texts')
        require(digest(bundle.extractfile('source.tar')) == source, 'Embedded source differs')
        require(digest(bundle.extractfile('SHA256SUMS')) == inventory, 'Embedded inventory differs')
        fixed, profile = fingerprints(bundle, (root/'SHA256SUMS').read_bytes(), m)
        shared = unpacked(bundle, sources, (root/'SHA256SUMS').read_bytes(), m)
        # C Foundry refuses a guest page that does not name this release's source.
        require((base(m)+m['assets']['source']).encode() in bundle.extractfile(web+LAUNCH).read(),
                f'{web+LAUNCH} must contain {base(m)+m["assets"]["source"]}')
    require(pins(m).get('source_sha256', source) == source, 'Source differs from the manifest pin')
    require(pins(m).get('fixed_inventory_sha256', fixed) == fixed,
            'Fixed inventory differs from the manifest pin')
    require(pins(m).get('profile_sha256', profile) == profile, 'Profile differs from the manifest pin')
    sizes = {kind: (root/(kind+'.tar')).stat().st_size for kind in ('source', 'offline')}
    require(all(size <= MAX_ASSET for size in sizes.values()), 'A release file is over 3 GiB')
    return dict(inventory=inventory, files={m['assets']['source']: [sizes['source'], source],
                                            m['assets']['offline']: [sizes['offline'], offline]}), shared


def candidate(value, m):
    """Read the build job's result and reject anything but the expected shape."""
    require(text(value) and value, 'No build result. Check the build job.')
    c = json.loads(value)
    require(isinstance(c, dict) and set(c) == {'inventory', 'files'}
            and text(c['inventory']) and DIGEST.fullmatch(c['inventory'])
            and isinstance(c['files'], dict) and set(c['files']) == set(m['assets'].values())
            and all(isinstance(v, list) and len(v) == 2 and type(v[0]) is int and v[0] > 0
                    and text(v[1]) and DIGEST.fullmatch(v[1]) for v in c['files'].values()),
            'Unexpected build result')
    return c


def base(m):
    return f"https://github.com/{REPO}/releases/download/{m['tag']}/"


def render(m, c, sha, template=None):
    """Fill the reviewed notes with the digests of the files that were built.

    template is the notes file at the commit that published, when that is not this checkout.
    """
    values = dict(tag=m['tag'], title=m['title'], revision=sha, inventory_sha256=c['inventory'],
                  course=m['course']['revision'], course_repository=m['course']['repository'])
    for kind, name in m['assets'].items():
        values.update({kind+'_name': name, kind+'_url': base(m)+name,
                       kind+'_size': str(c['files'][name][0]), kind+'_sha256': c['files'][name][1]})
    notes = ((HERE/m['notes']).read_text() if template is None else template).strip()
    for key, value in values.items():
        notes = notes.replace('{{'+key+'}}', value)
    require('{{' not in notes and '}}' not in notes, 'Unknown placeholder in the release notes')
    require(WARNING in notes and SECRETS in notes,
            'The release notes must keep the trusted-code and secrets warnings')
    require(all(c['files'][n][1] in notes for n in c['files']) and c['inventory'] in notes,
            'The release notes must state both file digests and the inventory')
    return notes


def placeholder(env, c):
    return f"{MARK}. Run {env['GITHUB_RUN_ID']}. Inventory SHA-256 {c['inventory']}"


def validate(row, m, c, sha, body, draft, suspended=False):
    """Check one release against the expected metadata and files. body None skips the notes."""
    require(row['tag_name'] == m['tag'] and row['target_commitish'] == sha and row['draft'] is draft
            and row['prerelease'] is True and row['name'] == m['title'] and row['author']['login'] == BOT
            and (body is None or row['body'].replace('\r\n', '\n').strip() == body),
            'Release metadata changed')
    seen = set()
    for a in row['assets']:
        name = a['name']
        require(name in c['files'] and name not in seen and a['state'] == 'uploaded'
                and a['size'] == c['files'][name][0] and a['digest'] == 'sha256:'+c['files'][name][1]
                and (draft or a['browser_download_url'] == base(m)+name), 'Unexpected release asset')
        seen.add(name)
    require(seen == ({m['assets']['source']} if suspended else set(c['files'])), 'Incomplete release')


class Refused(OSError):
    """A download that gave no file: a status other than 200, or a redirect to a host not trusted."""


class Redirect(delivery.TrustedRedirect):
    """publish.py's trusted redirects. Its refusal exits, which here would count as a definite failure.

    A new download host is not proof of a bad release, so a refused redirect is a failed download.
    """

    def redirect_request(self, *args, **kwargs):
        try:
            return super().redirect_request(*args, **kwargs)
        except SystemExit as error:
            raise Refused(f'Refused redirect: {error}') from None


def fetch(opener, url, size, pin, path=None):
    """Download one file and compare it. Only wrong bytes from a 200 answer are a definite failure."""
    with opener.open(url, timeout=120) as response, \
            (path.open('wb') if path else contextlib.nullcontext()) as out:
        if response.status != 200:
            raise Refused(f'Unexpected download status {response.status}')
        total, sha = 0, hashlib.sha256()
        while chunk := response.read(1024*1024):
            total += len(chunk)
            require(total <= size, 'Public file is too large: ' + url)
            sha.update(chunk)
            if out:
                out.write(chunk)
    if total < size:
        raise OSError('Download ended early')
    require(sha.hexdigest() == pin, 'Public bytes differ: ' + url)


def anonymous(m, c, keep=None):
    """Download both public files without credentials and compare every byte.

    Missing, slow and cut-off downloads are retried for several minutes. So
    are an unexpected status and a redirect to a host not trusted. If they
    still fail, that is an outage, not proof of a bad release. Complete but
    different bytes fail at once. With keep, the files are saved there.
    """
    opener = urllib.request.build_opener(Redirect)
    for name, (size, pin) in c['files'].items():
        for attempt in range(1, ATTEMPTS+1):
            try:
                fetch(opener, base(m)+name, size, pin, keep and keep/name)
                break
            except (OSError, http.client.HTTPException) as error:
                print(f'Download {attempt} of {name} failed: {error!r}', flush=True)
                if attempt == ATTEMPTS:
                    raise Unsure(f'Could not download {name} after {ATTEMPTS} attempts') from error
                time.sleep(WAIT * attempt)
        print('Verified anonymous download', name, pin, flush=True)


class Direct(urllib.request.HTTPRedirectHandler):
    """C Foundry fetches the shared source without following redirects, so a redirect fails here too."""

    def redirect_request(self, *args, **kwargs):
        return None


def mirrored(path, size, pin):
    """Shared Pages must serve the shared source row byte for byte at its path, as C Foundry fetches it."""
    opener = urllib.request.build_opener(Direct)
    url = PAGES + path
    for attempt in range(1, PROOF_TRIES+1):
        try:
            fetch(opener, url, size, pin)
            print('Shared Pages serves', url, pin, flush=True)
            return
        except (OSError, http.client.HTTPException) as error:
            print(f'Read {attempt} of {url} failed: {error!r}', flush=True)
            if attempt < PROOF_TRIES:
                time.sleep(PROOF_WAIT)
    raise SystemExit(f'Shared Pages does not serve {url} directly. C Foundry would not deploy this release.')


def state(read, rid):
    for attempt in range(4):
        try:
            return read(f'releases/{rid}')
        except (OSError, subprocess.CalledProcessError, ValueError):
            if attempt == 3:
                raise
            time.sleep(5)


def settled(look, what):
    """Retry a read until it answers. Read errors and lag are retried. A wrong answer fails at once."""
    for attempt in range(1, READS+1):
        try:
            found = look()
        except (OSError, subprocess.CalledProcessError, ValueError) as error:
            found = None
            print(f'Read {attempt} of {what} failed: {error!r}', flush=True)
        if found is not None:
            return found
        if attempt < READS:
            time.sleep(READ_WAIT)
    raise Unsure(f'GitHub did not show {what} after {READS} reads')


def remove(path):
    subprocess.run(['gh', 'api', '-X', 'DELETE', f'repos/{REPO}/{path}'], check=True)


def withdraw(read, m, rid):
    """Delete only the binary bundle. The complete source stays public."""
    row = state(read, rid)
    if row['draft']:
        return
    for a in row['assets']:
        if a['name'] == m['assets']['offline']:
            remove(f"releases/assets/{a['id']}")
    row = state(read, rid)
    require(not row['draft'] and [a['name'] for a in row['assets']] == [m['assets']['source']],
            'Could not confirm that the bundle is withdrawn and the source kept')
    print('::error::Bundle withdrawn. Complete source kept. The owner must decide what happens next.')


def guarded(read, m, rid, step):
    """Run a step on a public release. Withdraw the bundle only on a definite failure.

    A definite failure is a check in this file that got a wrong answer. No
    answer, a download outage, cancellation or an unexpected error is not
    proof of a bad release, so nothing is withdrawn and the tag stays usable
    for a later check.
    """
    try:
        step()
    except SystemExit:
        try:
            withdraw(read, m, rid)
        except BaseException:
            print('::error::Owner action needed now. Check the bundle is withdrawn and the source is public.')
            raise
        raise
    except BaseException:
        # Withdrawing may need the API that did not answer. A public bundle has its source beside it.
        print('::error::Publication not confirmed and nothing withdrawn. Re-run the workflow to verify it.')
        raise


def summary(env, m, c, sha, heading):
    rows = ''.join(f'| `{name}` | {size} | `{pin}` |\n' for name, (size, pin) in c['files'].items())
    inventory = f"`{c['inventory']}`" if c.get('inventory') else 'see the release notes'
    with open(env['GITHUB_STEP_SUMMARY'], 'a') as out:
        out.write(f"## {heading} {m['tag']}\n\n| File | Bytes | SHA-256 |\n|---|---|---|\n{rows}\n"
                  f"- Inventory SHA-256: {inventory}\n- Shared commit: `{sha}`\n"
                  f"- Course: `{m['course']['repository']}` at `{m['course']['revision']}`\n"
                  f"- Release author: `{BOT}`. Proof of origin: `{' '.join(proof('<file>', sha))}`"
                  " succeeds for both files.\n")


def proof(path, commit):
    """C Foundry's proof of origin: GitHub attests the file came from release.yml on main at commit."""
    return ['gh', 'attestation', 'verify', str(path), '--repo', REPO, '--cert-identity', SIGNER,
            '--source-ref', 'refs/heads/main', '--source-digest', commit, '--deny-self-hosted-runners']


def attested(path, commit):
    """Run C Foundry's attestation check on a file. A few tries cover a slow attestation API."""
    for attempt in range(1, PROOF_TRIES+1):
        result = subprocess.run(proof(path, commit), capture_output=True, text=True)
        if result.returncode == 0:
            print('Attestation verified for', path.name, 'at', commit, flush=True)
            return
        print(f'Attestation check {attempt} of {path.name} failed: {result.stderr.strip()}', flush=True)
        if attempt < PROOF_TRIES:
            time.sleep(PROOF_WAIT)
    raise Unproven(f'No attestation from {WORKFLOW} on main at {commit} for {path.name}')


def emit(env, values):
    with open(env['GITHUB_OUTPUT'], 'a') as out:
        for name, value in values.items():
            require('\n' not in value, 'Unexpected output')
            out.write(f'{name}={value}\n')


def plan(env, read):
    """Decide what this run does: nothing, build and publish, or verify a published release."""
    identity(env)
    m = load()
    if m is None:
        emit(env, dict(action='none'))
        print('manifest.json is null. Nothing to release.')
        return
    checked(env, read, head=False)
    on_main(m)
    rev = ''
    if any(not r['draft'] for r in releases(read, m['tag'])):
        action = 'verify'
    else:
        checked(env, read)
        require(not tagged(read, m['tag']), f"Tag {m['tag']} exists but has no published release")
        sample = dict(inventory='a'*64, files={n: [1, str(i)*64] for i, n in enumerate(m['assets'].values())})
        render(m, sample, '0'*40)
        home(m)
        rev = pinned(m, read)
        action = 'build'
    emit(env, dict(action=action, repository=m['course']['repository'], revision=m['course']['revision'],
                   site=site(m), harness=rev,
                   fixed=pins(m).get('fixed_inventory_sha256', ''),
                   profile=pins(m).get('profile_sha256', ''),
                   source=pins(m).get('source_sha256', '')))
    print('Action', action, 'for', m['tag'])


def seal(env, root=SEALED):
    """Record what the build produced, for the publish job to compare against."""
    m = load()
    require(m is not None, 'Nothing to release')
    c = inspect(root, m)
    emit(env, dict(candidate=json.dumps(c, sort_keys=True)))
    print('Built', json.dumps(c, sort_keys=True))


def committed(read, path, commit):
    """A file of this repository at a commit, through the contents API."""
    return base64.b64decode(read(f'contents/{path}?ref={commit}')['content'])


def inventory(bundle):
    """The SHA-256 of SHA256SUMS in a downloaded bundle."""
    with tar(bundle) as archive:
        item = regular(archive, 'SHA256SUMS')
        require(item, 'The public bundle has no SHA256SUMS')
        return digest(archive.extractfile(item))


def recheck(env, read, m, row):
    """Verify an earlier publication of this tag again. Never change its files."""
    files = {a['name']: [a['size'], a['digest'].removeprefix('sha256:')] for a in row['assets']
             if text(a.get('digest'))}
    require(set(files) == set(m['assets'].values()) and all(DIGEST.fullmatch(pin) for _, pin in files.values()),
            f"{m['tag']} is published but incomplete. The owner must decide what happens next.")
    c = dict(files=files)
    target = read('git/ref/tags/'+m['tag'])['object']
    require(target['type'] == 'commit', 'Unexpected tag object')
    validate(row, m, c, target['sha'], None, draft=False)
    source = files[m['assets']['source']][1]
    require(pins(m).get('source_sha256', source) == source, 'Source differs from the manifest pin')
    require(json.loads(committed(read, MANIFEST, target['sha'])) == m,
            'The tag does not point at a commit with this manifest')
    template = committed(read, 'platform/release/'+m['notes'], target['sha']).decode()
    # A failed re-check only fails the run. It never withdraws a release that was verified when published.
    with tempfile.TemporaryDirectory(dir=env.get('RUNNER_TEMP') or None) as temp:
        anonymous(m, c, Path(temp))
        # The notes must be exactly what publish wrote for these files, warnings included.
        c['inventory'] = inventory(Path(temp)/m['assets']['offline'])
        notes = render(m, c, target['sha'], template.replace('\r\n', '\n').replace('\r', '\n'))
        require(row['body'].replace('\r\n', '\n').strip() == notes,
                'The release notes differ from the reviewed notes for these files')
        # The attestation ties the bytes to this workflow on main at the tagged commit, not to this release.
        for name in sorted(files):
            attested(Path(temp)/name, target['sha'])
    summary(env, m, c, target['sha'], 'Verified')


def action(env):
    """The plan's decision. A pair built in this run is never treated as an earlier publication."""
    chosen = env.get('ACTION')
    require(chosen in ('build', 'verify'), 'Unexpected action')
    require(chosen == 'build' or not env.get('CANDIDATE'), 'A pair was built but the plan chose to verify')
    return chosen


def incident(m, what):
    """Something other than this pipeline, for this commit, published or tagged the release. Change nothing."""
    print(f"::error::{m['tag']} {what}. This run changed nothing. A release this workflow made from this "
          'commit would have passed the check. Find out who did it.', flush=True)
    raise SystemExit(f"{m['tag']} {what}. Not publishing.")


def published(read, m):
    return [r for r in releases(read, m['tag']) if not r['draft']]


def earlier(env, read, m):
    """A pair was built, but the tag is published already. Verify it as an earlier run's, or stop.

    Another run for this commit can publish first, for example when its checks run was
    re-run. Its files carry this workflow's attestation for this commit, so this run only
    verifies them. A release that fails that check is an incident. The check cannot tell an
    earlier run from a person who published attested files by hand. Either way the files
    are what this workflow built from this commit.
    """
    sha = checked(env, read, head=False)
    public = published(read, m)
    if len(public) != 1 or [r['object']['sha'] for r in tagged(read, m['tag'])] != [sha]:
        incident(m, 'has a published release that is not for this commit')
    try:
        recheck(env, read, m, public[0])
    except Unproven as error:
        # A slow attestation service fails the same way as a missing attestation.
        print(f"::error::{m['tag']} is published for this commit, but its attestation could not be "
              f'confirmed ({error}). This run changed nothing. Re-run it later. If it fails again, '
              'the files may not come from this workflow. Then treat it as an incident.', flush=True)
        raise
    except SystemExit as error:
        incident(m, f'has a published release that fails the check ({error})')
    print(f"::notice::An earlier run published {m['tag']} from this commit. This run verified it and "
          'changed nothing.', flush=True)


def untouched(read, m):
    """The tag and every published release for it must still be absent. Return the drafts."""
    rows = releases(read, m['tag'])
    if any(not r['draft'] for r in rows):
        incident(m, 'has a published release')
    if tagged(read, m['tag']):
        incident(m, 'exists as a tag')
    return rows


def prepare(env, read, root, m):
    """Every check on the build path before anything changes. Read only."""
    sha = checked(env, read)
    rows = untouched(read, m)
    for row in rows:
        require(row['body'].startswith(MARK), f"Unexpected draft {row['id']} for {m['tag']}. Remove it by hand.")
    c = candidate(env.get('CANDIDATE'), m)
    found, shared = examine(root, m)
    require(found == c, 'The downloaded pair differs from what the build job produced')
    lessons((root/'SHA256SUMS').read_bytes(), m, reviewed(m))
    mirrored(*shared)
    return sha, rows, c, render(m, c, sha)


def subjects(c):
    """The two files and their digests, as the attestation step reads them."""
    return ''.join(f'{pin}  {name}\n' for name, (_, pin) in sorted(c['files'].items()))


def stage(env, read, root, named):
    """Check the built pair and name its two files for the attestation step. Changes nothing on GitHub.

    The subjects file is empty, and the output attest is false, when nothing is to be attested.
    """
    identity(env)
    m = load()
    require(m is not None, 'Nothing to release')
    lines = ''
    if action(env) == 'verify':
        print('Nothing was built. The publish step verifies', m['tag'], 'again.')
    elif published(read, m):
        print(m['tag'], 'is published already. Nothing is attested. The publish step checks that release.')
    else:
        _, _, c, _ = prepare(env, read, root, m)
        lines = subjects(c)
        print('Attest', json.dumps(c['files'], sort_keys=True))
    with open(named, 'x') as out:
        out.write(lines)
    emit(env, dict(attest='true' if lines else 'false'))


def publish(env, read, root):
    """Publish the built pair, or verify an earlier publication of the same tag."""
    identity(env)
    m = load()
    require(m is not None, 'Nothing to release')
    if action(env) == 'verify':
        checked(env, read, head=False)
        public = published(read, m)
        require(len(public) == 1, f"Expected one published release for {m['tag']}, found {len(public)}")
        return recheck(env, read, m, public[0])
    require(env.get('SUBJECTS'), 'No SUBJECTS')
    named = Path(env['SUBJECTS']).read_text()
    if published(read, m):
        # Publish jobs run one at a time. A release that appeared after stage named files
        # to attest was not made by another run of this workflow.
        if named:
            incident(m, 'was published while this run attested its own pair')
        return earlier(env, read, m)
    require(named, f"stage attested nothing because {m['tag']} was published, and now it is not. "
                   'Find out who removed it.')
    sha, rows, c, notes = prepare(env, read, root, m)
    require(named == subjects(c), 'The attested files differ from this pair')
    (root/'assets').mkdir()
    for kind in ('source', 'offline'):
        (root/(kind+'.tar')).rename(root/'assets'/m['assets'][kind])
    # The attestation step ran before this one. Check it as C Foundry will, before anything is public.
    for name in sorted(c['files']):
        attested(root/'assets'/name, sha)
    for row in rows:
        remove(f"releases/{row['id']}")
        print('Deleted draft', row['id'], 'from an earlier attempt', flush=True)
    body = placeholder(env, c)
    rid = delivery.write('POST', 'releases', dict(tag_name=m['tag'], target_commitish=sha, draft=True,
                                                  prerelease=True, name=m['title'], body=body))['id']
    require(type(rid) is int and rid > 0, 'Unexpected draft')
    for kind in ('source', 'offline'):
        path = root/'assets'/m['assets'][kind]
        delivery.upload_asset(rid, path, c['files'][path.name][0])
    if os.environ.get('SANDBOX_DIE_AFTER_UPLOAD') == 'true':  # SANDBOX throwaway commit only
        raise SystemExit('SANDBOX: simulated death after attesting and uploading, before publication')
    validate(state(read, rid), m, c, sha, body, draft=True)
    untouched(read, m)

    def public():
        row = read(f'releases/{rid}')
        if row['draft']:
            return None  # Not visible yet, or not published.
        validate(row, m, c, sha, notes, draft=False)
        return row

    def tag():
        found = read('git/ref/tags/'+m['tag'])['object']
        require(found['sha'] == sha, 'Wrong public tag')
        return found

    def release():
        try:
            delivery.write('PATCH', f'releases/{rid}',
                           dict(draft=False, prerelease=True, body=notes, make_latest='false'))
        except (OSError, subprocess.CalledProcessError, ValueError) as error:
            # A lost response can mean GitHub already published. Never repeat the change.
            print(f'Publishing returned {error!r}. Reading what GitHub did.', flush=True)
        settled(public, 'the published release')
        settled(tag, 'tag '+m['tag'])
        anonymous(m, c)

    guarded(read, m, rid, release)
    summary(env, m, c, sha, 'Published')


if __name__ == '__main__':
    command = sys.argv[1:]
    if command == ['plan']:
        plan(os.environ, gate.api)
    elif command == ['course']:
        precheck(os.environ)
    elif command == ['seal']:
        seal(os.environ)
    elif command == ['stage']:
        stage(os.environ, gate.api, Path(os.environ['PAIR']), Path(os.environ['SUBJECTS']))
    elif command == ['publish']:
        publish(os.environ, gate.api, Path(os.environ['PAIR']))
    else:
        sys.exit('Expected plan, course, seal, stage or publish')

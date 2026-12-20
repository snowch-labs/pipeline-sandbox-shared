# SPDX-License-Identifier: MIT
"""Mock-only tests. Each check in pipeline.py has a test that fails without it."""
import base64
import contextlib
import copy
import hashlib
import io
import json
from pathlib import Path
import re
import subprocess
import tarfile
import tempfile
import unittest
from unittest.mock import patch
import urllib.error

import pipeline as p

ATTESTED = p.attested  # The tests stub it. Origin tests the real one.
MIRRORED = p.mirrored  # The same. Pages tests the real one.

SHA = 'a'*40
COURSE = 'c'*40
HARNESS = 'd'*40
TAG = 'v0.1.0-rc.7'
SOURCE = 'pipeline-sandbox-course-source.tar'
BUNDLE = 'pipeline-sandbox-course-offline.tar'
REPO = 'snowch-labs/pipeline-sandbox-shared'
MANIFEST = dict(tag=TAG, title='Browser Linux v0.1.0-rc.7', notes='notes/next.md',
                course=dict(repository='snowch-labs/pipeline-sandbox-course', revision=COURSE),
                assets=dict(source=SOURCE, offline=BUNDLE))
NOTES = ('# {{title}}\n\n~~~text\n{{offline_sha256}}  {{offline_name}}\n{{source_sha256}}  {{source_name}}\n'
         '~~~\n\nInventory {{inventory_sha256}}. Sizes {{source_size}} and {{offline_size}}.\n\n'
         'Use trusted code only. Keep secrets and sensitive work out of it.\n\n[Shared]({{revision}}) [Course]({{course_repository}}/{{course}}) '
         '[Get]({{source_url}}) [Bundle]({{offline_url}}) {{tag}}\n')
ENV = dict(GITHUB_ACTIONS='true', GITHUB_REPOSITORY=REPO, GITHUB_REPOSITORY_ID='1503704731',
           GITHUB_REF='refs/heads/main', GITHUB_REF_PROTECTED='true',
           GITHUB_WORKFLOW_REF=REPO+'/.github/workflows/release.yml@refs/heads/main',
           GITHUB_EVENT_NAME='workflow_run', GITHUB_SHA=SHA, GITHUB_RUN_ID='77')
URL = f'https://github.com/{REPO}/releases/download/{TAG}/'
# The course home page and the guest page in the bundle, as C Foundry requires them.
HOME = ('<!doctype html><html><head><title>C Foundry</title><meta charset="utf-8"></head><body>'
        '<p>Use trusted code only.<br>Keep secrets out of the guest.</p>'
        '<a href="linux/site/index.html">Open the guest</a></body></html>')
LAUNCH = f'<a href="{URL}{SOURCE}">Source</a>'.encode()
BUILD = f"SHARED = 1\nREV = '{HARNESS}'\nVERSION = 'x'\n"
WORKFLOW = (Path(__file__).resolve().parents[2]/'.github/workflows/release.yml').read_text()


def sha(data):
    return hashlib.sha256(data).hexdigest()


TRIAL = b'export const spec={"sha256":"ab","size":3},options={tiny:true,stdin:true};\n'
HOSTED = (b'export const hosted="[\\"https://snowch-labs.github.io/pipeline-sandbox-course/linux/site/\\",'
          b'{\\"sha256\\":\\"ab\\",\\"size\\":3}]";\n')
PROFILE = b'export const profile=1;\n'
WEB = 'web/pipeline-sandbox-course/'
NOTICES = ['OFFLINE.md', 'BUILD-LICENSE.txt', WEB+'review/GPL-2.txt', WEB+'review/LGPL-2.txt',
           WEB+'review/LGPL-2.1.txt']
# Course files the bundle ships under web/pipeline-sandbox-course/, and one that only source.tar carries.
SHIPPED = {'course.css': b'body{}', 'index.html': b'<html>', 'linux/site/index.html': LAUNCH,
           'linux/site/prepared.gz': b'prepared', 'linux/site/profile-data.mjs': PROFILE+HOSTED,
           'linux/site/trial.mjs': TRIAL, 'linux/release.mjs': b'export const tag=1;\n',
           'review/index.html': b'<h1>Notices</h1>', 'review/GPL-2.txt': b'licence text',
           'review/LGPL-2.txt': b'licence text', 'review/LGPL-2.1.txt': b'licence text'}
SUPPLEMENT = 'pipeline-sandbox-course/review/source-supplement.tar'
MIRROR = 'pipeline-sandbox-shared/linux/complete-corresponding-source.tar.gz'
SOURCES = {SUPPLEMENT: b'supplement', MIRROR: b'shared source'}
CSS = sha(SHIPPED['course.css'])


def rows(files):
    return ''.join(f'{sha(data)}  {name}\n' for name, data in sorted(files.items())).encode()


# course.sha256 at the course revision, and a listing that agrees with it and with the shipped bytes.
REVIEWED = f"{CSS}  course.css\n{sha(SHIPPED['index.html'])}  index.html\n"
LISTING = rows({'pipeline-sandbox-course/'+n: d for n, d in SHIPPED.items()} | SOURCES)
# build.sh: the listing without the three per-build rows, and the profile without its hosted binding.
FIXED = sha(b''.join(line+b'\n' for line in LISTING.splitlines() if not line.endswith(
    (b'/prepared.gz', b'/trial.mjs', b'/profile-data.mjs'))))


def archive(members):
    """A tar of regular files. A tuple value is a symlink to its second item."""
    data = io.BytesIO()
    with tarfile.open(fileobj=data, mode='w') as out:
        for name, value in members.items():
            item = tarfile.TarInfo(name)
            if isinstance(value, tuple):
                item.type, item.linkname = tarfile.SYMTYPE, value[1]
                out.addfile(item)
            else:
                item.size = len(value)
                out.addfile(item, io.BytesIO(value))
    return data.getvalue()


# The bytes of every pair written, by digest, for the stand-in public download.
PUBLIC = {}


def pair(root, source=None, listing=None, drop=(), change=None, sources=None):
    """Write a small pair with the RC.6 layout: SHA256SUMS, source.tar, notices and web/<course>/.

    Unless listing is given, SHA256SUMS lists the course files as shipped after change.
    """
    source = archive(SOURCES if sources is None else sources) if source is None else source
    web = {WEB+n: d for n, d in SHIPPED.items()} | {name: b'licence text' for name in NOTICES}
    web |= change or {}
    if listing is None:
        # A symlink keeps the row of the file it replaced.
        shipped = {n: d if isinstance(web.get(WEB+n, d), tuple) else web.get(WEB+n, d) for n, d in SHIPPED.items()}
        listing = rows({'pipeline-sandbox-course/'+n: d for n, d in shipped.items()} | SOURCES)
    (root/'source.tar').write_bytes(source)
    (root/'SHA256SUMS').write_bytes(listing)
    members = {'source.tar': source, 'SHA256SUMS': listing, **web}
    (root/'offline.tar').write_bytes(archive({n: d for n, d in members.items() if n not in drop}))
    offline = (root/'offline.tar').read_bytes()
    PUBLIC.update({sha(source): source, sha(offline): offline})
    return dict(inventory=sha(listing), files={SOURCE: [len(source), sha(source)],
                                               BUNDLE: [len(offline), sha(offline)]})


class Hub:
    """Just enough of the GitHub REST API, held in memory."""

    def __init__(self):
        self.main = SHA
        self.run = dict(head_sha=SHA, head_branch='main', event='push', path=p.CHECKS,
                        status='completed', conclusion='success', head_repository=dict(full_name=REPO))
        self.releases, self.tags, self.manifests, self.bytes = {}, {}, {SHA: MANIFEST}, {}
        self.next = 100
        self.compare, self.reviewed = 'ahead', REVIEWED
        self.home, self.build = HOME, BUILD
        self.merged = {SHA: 'identical', HARNESS: 'ahead'}
        self.lose_patch = False
        self.notes = {}
        self.writes = []
        self.deleted = []

    def read(self, path):
        if path == 'commits/main':
            return dict(sha=self.main)
        if path.startswith('compare/') and path.endswith('...main'):
            return dict(status=self.merged.get(path[len('compare/'):-len('...main')], 'diverged'))
        if path == f'actions/workflows/release-checks.yml/runs?branch=main&event=push&head_sha={SHA}':
            return dict(workflow_runs=[self.run] if self.run else [])
        if path.startswith('releases?per_page=100&page='):
            page = int(path.rsplit('=', 1)[1])
            return copy.deepcopy(list(self.releases.values())[(page-1)*100:page*100])
        if path.startswith('releases/'):
            return copy.deepcopy(self.releases[int(path.split('/')[1])])
        if path.startswith('git/matching-refs/tags/'):
            prefix = path.split('/', 3)[3]
            return [dict(ref='refs/tags/'+t, object=dict(sha=s)) for t, s in self.tags.items()
                    if t.startswith(prefix)]
        if path.startswith('git/ref/tags/'):
            if path.split('/', 3)[3] not in self.tags:
                raise subprocess.CalledProcessError(1, 'gh')  # gh api fails on 404
            return dict(object=dict(type='commit', sha=self.tags[path.split('/', 3)[3]]))
        if path.startswith(f'contents/{p.MANIFEST}?ref='):
            data = json.dumps(self.manifests[path.rsplit('=', 1)[1]]).encode()
            return dict(content=base64.b64encode(data).decode())
        if path.startswith('contents/platform/release/notes/next.md?ref='):
            data = self.notes.get(path.rsplit('=', 1)[1], NOTES).encode()
            return dict(content=base64.b64encode(data).decode())
        raise KeyError(path)

    def upstream(self, path):
        course = 'repos/snowch-labs/pipeline-sandbox-course/'
        if path == f'{course}compare/{COURSE}...main':
            return dict(status=self.compare)
        for name, value in (('course.sha256', self.reviewed), ('site/index.html', self.home),
                            ('build.py', self.build)):
            if path == f'{course}contents/{name}?ref={COURSE}':
                return dict(type='file', encoding='base64', content=base64.b64encode(value.encode()).decode())
        raise KeyError(path)

    def write(self, method, path, fields):
        self.writes.append((method, path, fields))
        if method == 'POST':
            rid, self.next = self.next, self.next+1
            self.releases[rid] = dict(id=rid, assets=[], author=dict(login=p.BOT), **fields)
            return copy.deepcopy(self.releases[rid])
        row = self.releases[int(path.split('/')[1])]
        row.update(draft=fields['draft'], prerelease=fields['prerelease'], body=fields['body'])
        self.tags[row['tag_name']] = row['target_commitish']
        for a in row['assets']:
            a['browser_download_url'] = f"https://github.com/{REPO}/releases/download/{row['tag_name']}/{a['name']}"
        if self.lose_patch:
            raise OSError('connection reset')
        return copy.deepcopy(row)

    def upload(self, rid, path, size):
        data = path.read_bytes()
        assert len(data) == size
        self.releases[rid]['assets'].append(dict(
            id=self.next, name=path.name, size=size, state='uploaded', digest='sha256:'+sha(data),
            browser_download_url=f'https://github.com/{REPO}/releases/download/untagged-1/{path.name}'))
        self.next += 1
        self.bytes[path.name] = data

    def delete(self, command, check):
        assert command[:4] == ['gh', 'api', '-X', 'DELETE'] and check
        path = command[4].removeprefix(f'repos/{REPO}/')
        self.deleted.append(path)
        if path.startswith('releases/assets/'):
            ident = int(path.rsplit('/', 1)[1])
            for row in self.releases.values():
                row['assets'] = [a for a in row['assets'] if a['id'] != ident]
        else:
            del self.releases[int(path.rsplit('/', 1)[1])]

    def publish(self, c, assets=None, draft=False, commit=SHA):
        """A complete earlier publication of the tag, with the notes publish writes, or a leftover draft."""
        rid, self.next = self.next, self.next+1
        names = [SOURCE, BUNDLE] if assets is None else assets
        self.releases[rid] = dict(
            id=rid, tag_name=TAG, target_commitish=commit, draft=draft, prerelease=True, author=dict(login=p.BOT),
            name=MANIFEST['title'], body=p.render(MANIFEST, c, commit, NOTES),
            assets=[dict(id=rid*10+i, name=n, size=c['files'][n][0], state='uploaded',
                         digest='sha256:'+c['files'][n][1], browser_download_url=URL+n)
                    for i, n in enumerate(names)])
        if not draft:
            self.tags[TAG] = commit
        return rid


def download(m, c, keep=None):
    """Stand-in for the public download: the files of the pair with these digests."""
    for name, (_, pin) in c['files'].items():
        if keep:
            (keep/name).write_bytes(PUBLIC[pin])


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.here = self.tmp/'release'
        (self.here/'notes').mkdir(parents=True)
        (self.here/'notes/next.md').write_text(NOTES)
        self.manifest(MANIFEST)
        self.root = self.tmp/'pair'
        self.root.mkdir()
        self.c = pair(self.root)
        self.env = dict(ENV, GITHUB_OUTPUT=str(self.tmp/'output'), GITHUB_STEP_SUMMARY=str(self.tmp/'summary'),
                        CANDIDATE=json.dumps(self.c), ACTION='build')
        (self.tmp/'output').write_text('')
        (self.tmp/'summary').write_text('')
        # What the stage step named for the attestation step in this job.
        self.env['SUBJECTS'] = str(self.tmp/'attested.sha256')
        (self.tmp/'attested.sha256').write_text(p.subjects(self.c))
        self.hub = Hub()
        self.attests, self.mirrors = [], []
        for target, value in [(p, dict(HERE=self.here, checkout=lambda: SHA, WAIT=0, upstream=self.hub.upstream,
                                       attested=self.attest, mirrored=lambda *row: self.mirrors.append(row))),
                              (p.time, dict(sleep=lambda s: None))]:
            for name, new in value.items():
                patcher = patch.object(target, name, new)
                patcher.start()
                self.addCleanup(patcher.stop)

    def manifest(self, value):
        (self.here/'manifest.json').write_text(json.dumps(value))

    def attest(self, path, commit):
        """Stand-in for gh attestation verify. Records the file, its digest and the commit."""
        self.attests.append((path.name, sha(path.read_bytes()) if path.exists() else None, commit,
                             len(self.hub.writes)))

    def outputs(self):
        return dict(row.split('=', 1) for row in (self.tmp/'output').read_text().splitlines())

    def run_publish(self, downloads=None):
        with patch.object(p.delivery, 'write', side_effect=self.hub.write), \
                patch.object(p.delivery, 'upload_asset', side_effect=self.hub.upload), \
                patch.object(p.subprocess, 'run', side_effect=self.hub.delete), \
                patch.object(p, 'anonymous', downloads or download) as anonymous:
            p.publish(self.env, self.hub.read, self.root)
        return anonymous


class Manifest(Case):
    def test_null_and_valid(self):
        self.assertEqual(p.load(), MANIFEST)
        self.manifest(MANIFEST | dict(expect=dict(source_sha256='b'*64)))
        self.assertEqual(p.load()['expect'], dict(source_sha256='b'*64))
        self.manifest(None)
        self.assertIsNone(p.load())

    def test_rejects_each_bad_field(self):
        course, assets = MANIFEST['course'], MANIFEST['assets']
        bad = [dict(extra=1), dict(tag='v0.1.0'), dict(tag=7), dict(title=''), dict(title=' x'),
               dict(title='a\nb'), dict(title=None), dict(notes='next.md'), dict(notes='notes/missing.md'),
               dict(notes='notes/../manifest.json'), dict(notes=1),
               dict(course=course | dict(harness=SHA)), dict(course=course | dict(repository='other/pipeline-sandbox-course')),
               dict(course=course | dict(revision='c'*39)), dict(course=course | dict(revision=None)),
               dict(course=[]), dict(assets=dict(source=SOURCE, offline=SOURCE)),
               dict(assets=assets | dict(source='source.zip')), dict(assets=assets | dict(extra='x.tar')),
               dict(assets=[]), dict(expect=dict(other='b'*64)), dict(expect=dict(source_sha256='B'*64)),
               dict(expect=[])]
        for change in bad:
            with self.subTest(change=change):
                self.manifest(MANIFEST | change)
                with self.assertRaises(SystemExit):
                    p.load()
        for key in MANIFEST:
            with self.subTest(missing=key):
                self.manifest({k: v for k, v in MANIFEST.items() if k != key})
                with self.assertRaises(SystemExit):
                    p.load()
        for wrong in ([], list(MANIFEST), MANIFEST | dict(title=['x']),
                      MANIFEST | dict(course=['repository', 'revision']),
                      MANIFEST | dict(course=course | dict(repository=['snowch-labs/pipeline-sandbox-course'])),
                      MANIFEST | dict(assets=['source', 'offline'])):
            self.manifest(wrong)
            with self.subTest(wrong=wrong), self.assertRaises(SystemExit):
                p.load()

    def test_tag_is_c_foundrys_version_rule(self):
        """ASCII digits without leading zeros, as C Foundry's VERSION. Refused at plan, before the build."""
        for tag in ('v0.1.0-rc.7', 'v0.1.0-rc.0', 'v10.20.30-rc.40', 'v0.0.0-rc.1'):
            with self.subTest(tag=tag):
                self.manifest(MANIFEST | dict(tag=tag))
                self.assertEqual(p.load()['tag'], tag)
        for tag in ('v0.1.0-rc.07', 'v00.1.0-rc.7', 'v0.01.0-rc.7', 'v0.1.00-rc.7', 'v0.1.0-rc.\u0667',
                    'v\u0660.1.0-rc.7', 'v0.1.0-rc.\uff17', 'v0.1.0-rc.1\u0667', 'v1\u0660.1.0-rc.7',
                    'v0.1.0-rc.7\n', 'v0.1.0-RC.7', 'v0.1-rc.7'):
            with self.subTest(tag=tag):
                self.manifest(MANIFEST | dict(tag=tag))
                with self.assertRaisesRegex(SystemExit, 'Unexpected tag'):
                    p.load()
                with self.assertRaisesRegex(SystemExit, 'Unexpected tag'):
                    p.plan(dict(ENV, GITHUB_OUTPUT=str(self.tmp/'output')), self.hub.read)
                self.assertEqual(self.outputs(), {})

    def test_harness_revision(self):
        self.assertEqual(p.harness(BUILD), HARNESS)
        for body in ("REV = 'abc'\n", f"REV = '{SHA}'\nREV = '{SHA}'\n", f"# REV = '{SHA}'\n", ''):
            with self.subTest(body=body), self.assertRaises(SystemExit):
                p.harness(body)


class Gates(Case):
    def test_identity(self):
        self.assertEqual(p.identity(ENV), SHA)
        self.assertEqual(p.identity(ENV | dict(GITHUB_EVENT_NAME='workflow_dispatch')), SHA)
        for key in ENV:
            if key == 'GITHUB_RUN_ID':
                continue
            for value in ('wrong', None):
                env = {k: v for k, v in ENV.items() if k != key} if value is None else ENV | {key: value}
                with self.subTest(key=key, value=value), self.assertRaises(SystemExit):
                    p.identity(env)
        for event in ('push', 'pull_request', 'pull_request_target', 'schedule'):
            with self.subTest(event=event), self.assertRaises(SystemExit):
                p.identity(ENV | dict(GITHUB_EVENT_NAME=event))
        with self.assertRaises(SystemExit):
            p.identity(ENV | dict(GITHUB_WORKFLOW_REF=REPO+'/.github/workflows/release.yml@refs/heads/dev'))

    def test_head_of_main_with_green_checks(self):
        self.assertEqual(p.checked(ENV, self.hub.read), SHA)
        with patch.object(p, 'checkout', lambda: 'b'*40), self.assertRaises(SystemExit):
            p.checked(ENV, self.hub.read)
        self.hub.main = 'b'*40
        with self.assertRaises(SystemExit):
            p.checked(ENV, self.hub.read)
        self.hub.main = SHA
        good = self.hub.run
        changes = [dict(head_sha='b'*40), dict(head_branch='dev'), dict(event='pull_request'),
                   dict(path='.github/workflows/other.yml'), dict(status='in_progress'),
                   dict(conclusion='failure'), dict(conclusion=None),
                   dict(head_repository=dict(full_name='someone/fork'))]
        for change in changes:
            self.hub.run = good | change
            with self.subTest(change=change), self.assertRaises(SystemExit):
                p.checked(ENV, self.hub.read)
        self.hub.run = None
        with self.assertRaises(SystemExit):
            p.checked(ENV, self.hub.read)
        with self.assertRaises(SystemExit):
            p.checked(ENV | dict(GITHUB_REF_PROTECTED='false'), self.hub.read)

    def test_on_main_is_enough_without_head(self):
        self.hub.main = 'b'*40
        self.hub.merged[SHA] = 'ahead'
        self.assertEqual(p.checked(ENV, self.hub.read, head=False), SHA)
        with self.assertRaises(SystemExit):
            p.checked(ENV, self.hub.read)
        for status in ('behind', 'diverged'):
            self.hub.merged[SHA] = status
            with self.subTest(status=status), self.assertRaises(SystemExit):
                p.checked(ENV, self.hub.read, head=False)
        self.hub.merged[SHA] = 'identical'
        self.hub.run = None
        with self.assertRaises(SystemExit):
            p.checked(ENV, self.hub.read, head=False)

    def test_newest_checks_run_decides(self):
        good, runs, read = self.hub.run, [], self.hub.read

        def rows(path):
            return dict(workflow_runs=runs) if path.startswith('actions/') else read(path)
        for bad in (good | dict(conclusion='failure'), good | dict(head_repository=dict(full_name='someone/fork'))):
            runs[:] = [good, bad]
            self.assertEqual(p.checked(ENV, rows), SHA)
            runs[:] = [bad, good]
            with self.subTest(bad=bad), self.assertRaises(SystemExit):
                p.checked(ENV, rows)

    def test_a_checks_run_running_again_says_so(self):
        """GitHub keeps the run id on a re-run and sets it back to in progress."""
        for status in ('in_progress', 'queued'):
            self.hub.run = self.hub.run | dict(status=status, conclusion=None)
            with self.subTest(status=status), self.assertRaisesRegex(SystemExit, 'running again'):
                p.checked(ENV, self.hub.read)
        self.hub.run = self.hub.run | dict(status='completed', conclusion='failure')
        with self.assertRaisesRegex(SystemExit, 'did not pass'):
            p.checked(ENV, self.hub.read)
        self.hub.run = self.hub.run | dict(status='in_progress', conclusion=None, head_sha='b'*40)
        with self.assertRaisesRegex(SystemExit, 'did not pass'):
            p.checked(ENV, self.hub.read)

    def test_course_revision_must_be_on_main(self):
        for status in ('ahead', 'identical'):
            self.hub.compare = status
            p.on_main(MANIFEST)
        for status in ('behind', 'diverged'):
            self.hub.compare = status
            with self.subTest(status=status), self.assertRaises(SystemExit):
                p.on_main(MANIFEST)

    def test_releases_reads_every_page(self):
        self.hub.releases = {i: dict(id=i, tag_name='v0.0.1-rc.1') for i in range(99)}
        self.hub.releases |= {99: dict(id=99, tag_name=TAG), 100: dict(id=100, tag_name=TAG)}
        self.assertEqual([r['id'] for r in p.releases(self.hub.read, TAG)], [99, 100])

    def test_output_rejects_newlines(self):
        p.emit(self.env, dict(a='1'))
        with self.assertRaises(SystemExit):
            p.emit(self.env, dict(a='1\nb=2'))
        self.assertEqual(self.outputs(), dict(a='1'))


class Pair(Case):
    def test_inspect(self):
        self.assertEqual(p.inspect(self.root, MANIFEST), self.c)
        pinned = MANIFEST | dict(expect=dict(source_sha256=self.c['files'][SOURCE][1]))
        self.assertEqual(p.inspect(self.root, pinned), self.c)
        with self.assertRaises(SystemExit):
            p.inspect(self.root, MANIFEST | dict(expect=dict(source_sha256='b'*64)))

    def test_inspect_rejects_changes(self):
        for name in ('source.tar', 'SHA256SUMS'):
            old = (self.root/name).read_bytes()
            (self.root/name).write_bytes(b'changed')
            with self.subTest(name=name), self.assertRaises(SystemExit):
                p.inspect(self.root, MANIFEST)
            (self.root/name).write_bytes(old)
        for name in ('source.tar', 'offline.tar', 'SHA256SUMS'):
            (self.root/name).rename(self.tmp/name)
            with self.subTest(missing=name), self.assertRaises(SystemExit):
                p.inspect(self.root, MANIFEST)
            (self.root/name).symlink_to(self.tmp/name)
            with self.subTest(symlink=name), self.assertRaises(SystemExit):
                p.inspect(self.root, MANIFEST)
            (self.root/name).unlink()
            (self.tmp/name).rename(self.root/name)
        self.assertEqual(p.inspect(self.root, MANIFEST), self.c)

    def test_bundle_layout(self):
        for name in (WEB+'index.html', WEB+'linux/site/trial.mjs', WEB+'linux/site/profile-data.mjs'):
            pair(self.root, drop=[name])
            with self.subTest(missing=name), self.assertRaises(SystemExit):
                p.inspect(self.root, MANIFEST)
        pair(self.root)
        with tarfile.open(self.root/'offline.tar', 'w') as archive:
            for name in ('source.tar', 'web/pipeline-sandbox-course/index.html'):
                item = tarfile.TarInfo(name)
                item.size = 1
                archive.addfile(item, io.BytesIO(b'x'))
            link = tarfile.TarInfo('SHA256SUMS')
            link.type = tarfile.SYMTYPE
            link.linkname = 'source.tar'
            archive.addfile(link)
        with self.assertRaises(SystemExit):
            p.inspect(self.root, MANIFEST)

    def test_notices_are_regular_files(self):
        for name in NOTICES:
            pair(self.root, drop=[name])
            with self.subTest(missing=name), self.assertRaises(SystemExit):
                p.inspect(self.root, MANIFEST)
            with tarfile.open(self.root/'offline.tar', 'a') as archive:
                link = tarfile.TarInfo(name)
                link.type = tarfile.SYMTYPE
                link.linkname = 'source.tar'
                archive.addfile(link)
            with self.subTest(symlink=name), self.assertRaises(SystemExit):
                p.inspect(self.root, MANIFEST)

    def test_build_pins_are_recomputed(self):
        pinned = MANIFEST | dict(expect=dict(fixed_inventory_sha256=FIXED, profile_sha256=sha(PROFILE)))
        self.assertEqual(p.inspect(self.root, pinned), self.c)
        for key in ('fixed_inventory_sha256', 'profile_sha256'):
            with self.subTest(key=key), self.assertRaises(SystemExit):
                p.inspect(self.root, MANIFEST | dict(expect={key: 'b'*64}))
        # Only the three per-build rows are left out of the fixed inventory.
        with tarfile.open(self.root/'offline.tar') as bundle:
            self.assertEqual(p.fingerprints(bundle, LISTING, MANIFEST), (FIXED, sha(PROFILE)))
            for row in LISTING.splitlines():
                fixed, _ = p.fingerprints(bundle, LISTING.replace(row, b'9'*64+row[64:]), MANIFEST)
                with self.subTest(row=row):
                    self.assertEqual(fixed == FIXED, row.endswith((b'/prepared.gz', b'/trial.mjs',
                                                                   b'/profile-data.mjs')))
        # Same lengths, so only the shape check can notice.
        for change in ({WEB+'linux/site/trial.mjs': TRIAL.replace(b'const spec', b'const SPEC')},
                       {WEB+'linux/site/trial.mjs': TRIAL.replace(b'stdin:true', b'stdin:TRUE')},
                       {WEB+'linux/site/profile-data.mjs': PROFILE},
                       {WEB+'linux/site/profile-data.mjs': PROFILE+HOSTED.replace(b'pipeline-sandbox-course', b'other')}):
            pair(self.root, change=change)
            with self.subTest(change=change), self.assertRaises(SystemExit):
                p.inspect(self.root, MANIFEST)

    def test_nothing_beside_the_pair(self):
        for name in ('subjects.sha256', 'assets', '.hidden'):
            extra = self.root/name
            extra.mkdir() if name == 'assets' else extra.write_bytes(b'x')
            with self.subTest(name=name), self.assertRaises(SystemExit):
                p.inspect(self.root, MANIFEST)
            extra.rmdir() if name == 'assets' else extra.unlink()
        self.assertEqual(p.inspect(self.root, MANIFEST), self.c)

    def test_guest_page_names_this_releases_source(self):
        page = WEB+'linux/site/index.html'
        for change in ({page: b'<a href="source.tar">Source</a>'},
                       {page: LAUNCH.replace(TAG.encode(), b'v0.1.0-rc.6')},
                       {page: LAUNCH.replace(SOURCE.encode(), BUNDLE.encode())},
                       {page: LAUNCH.replace(b'/releases/download/', b'/releases/tag/')}):
            pair(self.root, change=change)
            with self.subTest(change=change), self.assertRaises(SystemExit):
                p.inspect(self.root, MANIFEST)
        pair(self.root, drop=[page])
        with self.assertRaises(SystemExit):
            p.inspect(self.root, MANIFEST)
        with self.assertRaises(SystemExit):
            p.seal(self.env, self.root)

    def test_candidate(self):
        self.assertEqual(p.candidate(json.dumps(self.c), MANIFEST), self.c)
        bad = [None, '', 5, '[]', '["inventory", "files"]', json.dumps(self.c | dict(inventory=5)),
               json.dumps(self.c | dict(files=list(self.c['files']))),
               json.dumps(self.c | dict(extra=1)), json.dumps(self.c | dict(inventory='x')),
               json.dumps(self.c | dict(files={SOURCE: self.c['files'][SOURCE]})),
               json.dumps(self.c | dict(files=self.c['files'] | {SOURCE: [0, 'b'*64]})),
               json.dumps(self.c | dict(files=self.c['files'] | {SOURCE: ['1', 'b'*64]})),
               json.dumps(self.c | dict(files=self.c['files'] | {SOURCE: [1, 'B'*64]})),
               json.dumps(self.c | dict(files=self.c['files'] | {SOURCE: [1, 'b'*64, 2]}))]
        for value in bad:
            with self.subTest(value=value), self.assertRaises(SystemExit):
                p.candidate(value, MANIFEST)

    def test_seal_records_the_pair(self):
        p.seal(self.env, self.root)
        self.assertEqual(json.loads(self.outputs()['candidate']), self.c)
        self.manifest(None)
        with self.assertRaises(SystemExit):
            p.seal(self.env, self.root)


class Notes(Case):
    def test_render(self):
        notes = p.render(MANIFEST, self.c, SHA)
        for value in (self.c['inventory'], *[pin for _, pin in self.c['files'].values()], SHA, COURSE,
                      URL+SOURCE, URL+BUNDLE, str(self.c['files'][BUNDLE][0]), TAG, MANIFEST['title']):
            self.assertIn(value, notes)
        self.assertNotIn('{{', notes)

    def test_rejects_unsafe_templates(self):
        for old, new in [('{{tag}}', '{{tga}}'), ('{{tag}}', 'x}}'), ('{{tag}}', 'x{{'), ('Use trusted code only.', ''),
                         ('Keep secrets and sensitive work out of it.', ''),
                         ('{{offline_sha256}}', ''), ('{{source_sha256}}', ''),
                         ('Inventory {{inventory_sha256}}', '')]:
            (self.here/'notes/next.md').write_text(NOTES.replace(old, new))
            with self.subTest(old=old, new=new), self.assertRaises(SystemExit):
                p.render(MANIFEST, self.c, SHA)


class Validate(Case):
    def row(self, draft=True):
        rid = self.hub.publish(self.c)
        row = self.hub.releases[rid] | dict(draft=draft, body='body')
        return copy.deepcopy(row)

    def test_metadata(self):
        row = self.row()
        p.validate(row, MANIFEST, self.c, SHA, 'body', draft=True)
        p.validate(row | dict(body='other'), MANIFEST, self.c, SHA, None, draft=True)
        p.validate(row | dict(body='body\r\n'), MANIFEST, self.c, SHA, 'body', draft=True)
        for change in [dict(tag_name='v0.1.0-rc.4'), dict(target_commitish='b'*40), dict(draft=False),
                       dict(prerelease=False), dict(name='other'), dict(body='other'),
                       dict(author=dict(login='snowch'))]:
            with self.subTest(change=change), self.assertRaises(SystemExit):
                p.validate(row | change, MANIFEST, self.c, SHA, 'body', draft=True)

    def test_assets(self):
        row = self.row(draft=False)
        p.validate(row, MANIFEST, self.c, SHA, 'body', draft=False)
        for change in [dict(name='other.tar'), dict(state='starter'), dict(size=1), dict(digest=None),
                       dict(digest='sha256:'+'b'*64), dict(browser_download_url=URL+'x')]:
            assets = [row['assets'][0], row['assets'][1] | change]
            with self.subTest(change=change), self.assertRaises(SystemExit):
                p.validate(row | dict(assets=assets), MANIFEST, self.c, SHA, 'body', draft=False)
        draft = self.row()
        draft['assets'][1]['browser_download_url'] = 'https://github.com/untagged/x'
        p.validate(draft, MANIFEST, self.c, SHA, 'body', draft=True)
        with self.assertRaises(SystemExit):
            p.validate(row | dict(assets=row['assets'][:1]), MANIFEST, self.c, SHA, 'body', draft=False)
        with self.assertRaises(SystemExit):
            p.validate(row | dict(assets=row['assets']+row['assets'][:1]), MANIFEST, self.c, SHA, 'body',
                       draft=False)
        source_only = row | dict(assets=row['assets'][:1])
        p.validate(source_only, MANIFEST, self.c, SHA, 'body', draft=False, suspended=True)
        with self.assertRaises(SystemExit):
            p.validate(row, MANIFEST, self.c, SHA, 'body', draft=False, suspended=True)


class Lessons(Case):
    def check(self, listing, reviewed=REVIEWED):
        p.lessons(listing, MANIFEST, p.listing(reviewed))

    def test_matches_the_course(self):
        self.check(LISTING)
        self.check(LISTING + b'8'*64 + b'  pipeline-sandbox-course/linux/x.js\n' + b'8'*64 + b'  pipeline-sandbox-course/review/x.txt\n')
        self.assertEqual(p.reviewed(MANIFEST), p.listing(REVIEWED))
        with self.assertRaises(SystemExit):
            p.listing('')

    def test_refuses_what_the_course_refuses(self):
        css = f'{CSS}  pipeline-sandbox-course/course.css\n'.encode()
        shared = f"{sha(SOURCES[MIRROR])}  {MIRROR}\n".encode()
        for listing in (LISTING.replace(css, b'9'*64 + css[64:]), LISTING.replace(css, b''),
                        LISTING + b'8'*64 + b'  pipeline-sandbox-course/extra.html\n',
                        LISTING + b'8'*64 + b'  pipeline-sandbox-course/linuxish/x.js\n',
                        LISTING.replace(shared, b''), LISTING.replace(shared, shared.replace(b'  pipeline-', b'  other-')),
                        LISTING + shared.replace(b'linux/', b'other/'),
                        LISTING + b'bad row\n', LISTING + css, b''):
            with self.subTest(listing=listing), self.assertRaises(SystemExit):
                self.check(listing)
        marker = '8'*64 + '  release.json\n'
        with self.assertRaises(SystemExit):
            self.check(LISTING + marker.replace('  ', '  pipeline-sandbox-course/').encode(), REVIEWED + marker)

    def test_reads_course_sha256_as_base64(self):
        upstream = self.hub.upstream
        with patch.object(p, 'upstream', lambda path: upstream(path) | dict(encoding='none')), \
                self.assertRaises(SystemExit):
            p.reviewed(MANIFEST)


class Response:
    def __init__(self, data, status=200, cut=None):
        self.stream, self.status, self.reads = io.BytesIO(data[:cut]), status, 0

    def read(self, n):
        self.reads += 1
        return self.stream.read(n)

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class Downloads(Case):
    def opener(self, *responses):
        calls = []

        class Opener:
            def open(self, url, timeout):
                calls.append(url)
                item = responses[min(len(calls), len(responses))-1]
                if isinstance(item, Exception):
                    raise item
                return item
        return Opener(), calls

    def check(self, *responses):
        data = b'x'*10
        c = dict(files={SOURCE: [10, sha(data)]})
        opener, calls = self.opener(*responses)
        with patch.object(p.urllib.request, 'build_opener', return_value=opener):
            p.anonymous(MANIFEST, c)
        return calls

    def test_retries_missing_slow_and_cut_off(self):
        data = b'x'*10
        missing = urllib.error.HTTPError(URL+SOURCE, 404, 'Not Found', {}, None)
        calls = self.check(missing, TimeoutError(), p.http.client.IncompleteRead(b''),
                           Response(data, cut=4), Response(data))
        self.assertEqual(calls, [URL+SOURCE]*5)

    def test_gives_up_after_several_minutes(self):
        waits = []
        # An outage is not proof of a bad release, so it must not count as a definite failure.
        with patch.object(p, 'WAIT', 15), patch.object(p.time, 'sleep', waits.append), \
                self.assertRaises(p.Unsure):
            self.check(TimeoutError())
        self.assertEqual(len(waits), p.ATTEMPTS-1)
        self.assertGreaterEqual(sum(waits), 300)

    def test_wrong_bytes_fail_at_once(self):
        c = dict(files={SOURCE: [10, sha(b'x'*10)]})
        opener, calls = self.opener(Response(b'y'*10), Response(b'x'*10))
        with self.assertRaisesRegex(SystemExit, 'Public bytes differ'), \
                patch.object(p.urllib.request, 'build_opener', return_value=opener):
            p.anonymous(MANIFEST, c)
        self.assertEqual(len(calls), 1)

    def test_unexpected_status_or_redirect_is_not_definite(self):
        """Only wrong bytes from a 200 answer prove a bad release. Anything else is retried, then unsure."""
        refused = p.Refused('Refused redirect: Untrusted redirect')
        for item in (Response(b'x'*10, status=203), Response(b'x'*10, status=302), refused):
            with self.subTest(item=item):
                self.assertEqual(len(self.check(item, Response(b'x'*10))), 2)
                with self.assertRaises(p.Unsure) as caught:
                    self.check(item)
                self.assertNotIsInstance(caught.exception, SystemExit)

    def test_oversized_download_stops_early(self):
        response = Response(b'x'*(3*1024*1024))
        opener, calls = self.opener(response)
        with patch.object(p.urllib.request, 'build_opener', return_value=opener), \
                self.assertRaises(SystemExit):
            p.anonymous(MANIFEST, dict(files={SOURCE: [10, sha(b'x'*10)]}))
        self.assertEqual((len(calls), response.reads), (1, 1))

    def test_real_download_uses_trusted_redirects(self):
        with patch.object(p.urllib.request, 'build_opener') as build:
            build.return_value.open.return_value = Response(b'x'*10)
            p.anonymous(MANIFEST, dict(files={SOURCE: [10, sha(b'x'*10)]}))
        build.assert_called_once_with(p.Redirect)
        self.assertTrue(issubclass(p.Redirect, p.delivery.TrustedRedirect))

    def test_a_refused_redirect_is_a_failed_download(self):
        request = p.urllib.request.Request(URL+SOURCE)
        trusted = 'https://release-assets.githubusercontent.com/x'
        self.assertEqual(p.Redirect().redirect_request(request, None, 302, 'Found', {}, trusted).full_url, trusted)
        for url in ('https://release-assets-v2.githubusercontent.com/x', 'http://objects.githubusercontent.com/x'):
            with self.subTest(url=url), self.assertRaisesRegex(p.Refused, 'Untrusted redirect'):
                p.Redirect().redirect_request(request, None, 302, 'Found', {}, url)
        # The legacy publisher keeps its own behaviour: a refused redirect exits.
        with self.assertRaises(SystemExit):
            p.delivery.TrustedRedirect().redirect_request(request, None, 302, 'Found', {}, url)

    def test_a_new_download_host_after_publication_withdraws_nothing(self):
        """Real urllib against a local server that redirects to a host publish.py does not trust."""
        import http.server
        import threading

        class Moved(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(302)
                self.send_header('Location', 'https://release-assets-v2.githubusercontent.com/x')
                self.end_headers()

            def log_message(self, *args):
                pass
        server = http.server.HTTPServer(('127.0.0.1', 0), Moved)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        withdrawn = []
        c = dict(files={SOURCE: [10, 'a'*64], BUNDLE: [10, 'b'*64]})
        with patch.object(p, 'base', lambda m: f'http://127.0.0.1:{server.server_port}/'), \
                patch.object(p, 'withdraw', lambda read, m, rid: withdrawn.append(rid)), \
                patch.object(p, 'ATTEMPTS', 2), patch('sys.stdout', io.StringIO()), \
                self.assertRaises(p.Unsure):
            p.guarded(None, MANIFEST, 42, lambda: p.anonymous(MANIFEST, c))
        self.assertEqual(withdrawn, [])


class Withdraw(Case):
    def test_keeps_source(self):
        rid = self.hub.publish(self.c)
        bundle = self.hub.releases[rid]['assets'][1]['id']
        with patch.object(p.subprocess, 'run', side_effect=self.hub.delete):
            p.withdraw(self.hub.read, MANIFEST, rid)
            p.withdraw(self.hub.read, MANIFEST, rid)
        self.assertEqual(self.hub.deleted, [f'releases/assets/{bundle}'])
        self.assertEqual([a['name'] for a in self.hub.releases[rid]['assets']], [SOURCE])

    def test_draft_is_left_alone(self):
        rid = self.hub.publish(self.c)
        self.hub.releases[rid]['draft'] = True
        with patch.object(p.subprocess, 'run') as run:
            p.withdraw(self.hub.read, MANIFEST, rid)
        run.assert_not_called()

    def test_unconfirmed_removal_or_lost_source_fails(self):
        rid = self.hub.publish(self.c)
        with patch.object(p.subprocess, 'run'), self.assertRaises(SystemExit):
            p.withdraw(self.hub.read, MANIFEST, rid)
        self.hub.releases[rid]['assets'] = []
        with patch.object(p.subprocess, 'run'), self.assertRaises(SystemExit):
            p.withdraw(self.hub.read, MANIFEST, rid)

    def test_release_turned_back_into_a_draft_fails(self):
        rid = self.hub.publish(self.c)
        rows = [self.hub.read(f'releases/{rid}'),
                self.hub.read(f'releases/{rid}') | dict(draft=True, assets=self.hub.releases[rid]['assets'][:1])]
        with patch.object(p.subprocess, 'run'), self.assertRaises(SystemExit):
            p.withdraw(lambda path: rows.pop(0), MANIFEST, rid)

    def test_state_retries_reads(self):
        reads = [subprocess.CalledProcessError(1, 'gh'), OSError(), dict(id=1)]

        def read(path):
            item = reads.pop(0)
            if isinstance(item, Exception):
                raise item
            return item
        self.assertEqual(p.state(read, 1), dict(id=1))


class Plan(Case):
    def test_null_manifest_does_nothing(self):
        self.manifest(None)
        p.plan(self.env, lambda path: self.fail('no API call expected'))
        self.assertEqual(self.outputs(), dict(action='none'))
        with self.assertRaises(SystemExit):
            p.plan(self.env | dict(GITHUB_REF='refs/heads/dev'), self.hub.read)

    def test_build(self):
        p.plan(self.env, self.hub.read)
        self.assertEqual(self.outputs(), dict(
            action='build', repository='snowch-labs/pipeline-sandbox-course', revision=COURSE,
            site='https://snowch-labs.github.io/pipeline-sandbox-course/linux/site/', harness=HARNESS,
            fixed='', profile='', source=''))

    def test_pins_reach_the_build(self):
        self.manifest(MANIFEST | dict(expect=dict(fixed_inventory_sha256='1'*64, profile_sha256='2'*64,
                                                  source_sha256='3'*64)))
        p.plan(self.env, self.hub.read)
        self.assertEqual([self.outputs()[k] for k in ('fixed', 'profile', 'source')], ['1'*64, '2'*64, '3'*64])

    def test_course_revision_off_main_stops(self):
        self.hub.compare = 'behind'
        with self.assertRaises(SystemExit):
            p.plan(self.env, self.hub.read)
        self.assertEqual(self.outputs(), {})

    def test_published_tag_is_only_verified(self):
        self.hub.publish(self.c)
        p.plan(self.env, self.hub.read)
        self.assertEqual(self.outputs()['action'], 'verify')
        self.assertEqual(self.outputs()['harness'], '')

    def test_verify_does_not_need_the_head_of_main(self):
        self.hub.publish(self.c)
        self.hub.main = 'b'*40
        self.hub.merged[SHA] = 'ahead'
        p.plan(self.env, self.hub.read)
        self.assertEqual(self.outputs()['action'], 'verify')
        (self.tmp/'output').write_text('')
        self.hub.releases = {}
        with self.assertRaises(SystemExit):
            p.plan(self.env, self.hub.read)
        self.assertEqual(self.outputs(), {})

    def test_course_home_page_and_harness_are_checked_before_the_build(self):
        for change in (lambda: setattr(self.hub, 'home', HOME.replace('Keep secrets out of the guest', '')),
                       lambda: setattr(self.hub, 'home', HOME.replace('href="linux/', 'href="/linux/')),
                       lambda: self.hub.merged.update({HARNESS: 'diverged'}),
                       lambda: setattr(self.hub, 'build', '')):
            self.setUp()
            change()
            with self.subTest(case=change), self.assertRaises(SystemExit):
                p.plan(self.env, self.hub.read)
            self.assertEqual(self.outputs(), {})

    def test_stops_early(self):
        self.hub.tags[TAG] = 'b'*40
        with self.assertRaises(SystemExit):
            p.plan(self.env, self.hub.read)
        self.hub.tags = {TAG+'0': 'b'*40}
        p.plan(self.env, self.hub.read)
        (self.here/'notes/next.md').write_text(NOTES.replace('Use trusted code only.', ''))
        with self.assertRaises(SystemExit):
            p.plan(self.env, self.hub.read)
        (self.here/'notes/next.md').write_text(NOTES)
        self.hub.main = 'b'*40
        with self.assertRaises(SystemExit):
            p.plan(self.env, self.hub.read)


class Publish(Case):
    def test_publishes_both_files_together(self):
        files = {}
        self.run_publish(lambda m, c, keep=None: files.update(c['files']))
        (rid, row), = self.hub.releases.items()
        self.assertEqual([w[0] for w in self.hub.writes], ['POST', 'PATCH'])
        self.assertEqual(self.hub.writes[0][2], dict(
            tag_name=TAG, target_commitish=SHA, draft=True, prerelease=True, name=MANIFEST['title'],
            body=f"{p.MARK}. Run 77. Inventory SHA-256 {self.c['inventory']}"))
        self.assertEqual(self.hub.writes[1][2], dict(draft=False, prerelease=True, make_latest='false',
                                                     body=p.render(MANIFEST, self.c, SHA)))
        self.assertEqual(self.hub.tags, {TAG: SHA})
        self.assertEqual(files, self.c['files'])
        self.assertEqual({n: sha(b) for n, b in self.hub.bytes.items()},
                         {n: v[1] for n, v in self.c['files'].items()})
        self.assertFalse(row['draft'])
        summary = (self.tmp/'summary').read_text()
        for value in (TAG, self.c['inventory'], SHA, COURSE, *[str(v) for f in self.c['files'].values() for v in f],
                      p.BOT, 'release.yml', ' '.join(p.proof('<file>', SHA))):
            self.assertIn(value, summary)
        self.assertEqual(self.hub.deleted, [])

    def test_gates_run_before_any_change(self):
        cases = [(lambda: setattr(self.hub, 'main', 'b'*40)), (lambda: setattr(self.hub, 'run', None)),
                 (lambda: self.env.update(GITHUB_REF_PROTECTED='false')),
                 (lambda: self.manifest(None)), (lambda: self.hub.tags.update({TAG: 'b'*40})),
                 (lambda: self.env.update(CANDIDATE=json.dumps(self.c | dict(inventory='b'*64)))),
                 (lambda: self.env.pop('CANDIDATE')),
                 (lambda: setattr(self.hub, 'reviewed', REVIEWED.replace(CSS, '9'*64))),
                 (lambda: (self.here/'notes/next.md').write_text('{{title}}'))]
        for change in cases:
            self.setUp()
            change()
            with self.subTest(case=cases.index(change)), self.assertRaises(SystemExit):
                self.run_publish()
            self.assertEqual(self.hub.writes, [])
            self.assertEqual(self.hub.deleted, [])

    def test_pipeline_draft_is_replaced(self):
        old = self.hub.publish(self.c, draft=True)
        self.hub.releases[old] |= dict(body=p.MARK+'. Run 1. Inventory SHA-256 x')
        self.run_publish()
        self.assertEqual(self.hub.deleted, [f'releases/{old}'])
        self.assertEqual(len(self.hub.releases), 1)
        self.assertFalse(next(iter(self.hub.releases.values()))['draft'])

    def test_other_drafts_are_never_touched(self):
        rc6 = self.hub.publish(self.c, draft=True)
        self.hub.releases[rc6] |= dict(body='Reviewed notes')
        with self.assertRaises(SystemExit):
            self.run_publish()
        self.assertEqual((self.hub.writes, self.hub.deleted), ([], []))
        other = dict(id=5, tag_name='v0.1.0-rc.4', draft=False, prerelease=True, assets=[], body='')
        self.hub.releases = {5: other}
        self.run_publish()
        self.assertEqual(self.hub.releases[5], other)

    def test_more_than_one_published_release_fails(self):
        self.hub.publish(self.c)
        self.hub.publish(self.c)
        with self.assertRaises(SystemExit):
            self.run_publish()

    def test_bad_draft_id_or_assets_stop_before_publication(self):
        def broken(rid, path, size):
            self.hub.upload(rid, path, size)
            self.hub.releases[rid]['assets'][-1]['digest'] = 'sha256:'+'b'*64
        with patch.object(p.delivery, 'write', side_effect=self.hub.write), \
                patch.object(p.delivery, 'upload_asset', side_effect=broken), self.assertRaises(SystemExit):
            p.publish(self.env, self.hub.read, self.root)
        self.assertEqual([w[0] for w in self.hub.writes], ['POST'])
        for ident in ('5', 0):
            self.setUp()
            with patch.object(p.delivery, 'write', return_value=dict(id=ident)), \
                    patch.object(p.delivery, 'upload_asset') as upload, self.assertRaises(SystemExit):
                p.publish(self.env, self.hub.read, self.root)
            upload.assert_not_called()

    def test_lost_response_is_not_repeated(self):
        self.hub.lose_patch = True
        self.run_publish()
        self.assertEqual([w[0] for w in self.hub.writes], ['POST', 'PATCH'])
        self.assertEqual(self.hub.tags, {TAG: SHA})
        self.assertEqual(self.hub.deleted, [])

    def test_failed_publication_keeps_the_draft(self):
        def refuse(method, path, fields):
            if method == 'PATCH':
                raise subprocess.CalledProcessError(1, 'gh')
            return self.hub.write(method, path, fields)
        with patch.object(p.delivery, 'write', side_effect=refuse), \
                patch.object(p.delivery, 'upload_asset', side_effect=self.hub.upload), \
                patch.object(p.subprocess, 'run', side_effect=self.hub.delete), \
                self.assertRaises(p.Unsure):
            p.publish(self.env, self.hub.read, self.root)
        self.assertEqual(self.hub.deleted, [])
        self.assertTrue(next(iter(self.hub.releases.values()))['draft'])

    def after(self, prefix, items):
        """Make reads under prefix give these items once the release was published."""
        read = self.hub.read

        def slow(path):
            if self.hub.writes and self.hub.writes[-1][0] == 'PATCH' and path.startswith(prefix) and items:
                item = items.pop(0)
                if isinstance(item, Exception):
                    raise item
                return read(path) | item
            return read(path)
        self.hub.read = slow

    def test_lag_and_read_errors_after_publication_are_retried(self):
        error = subprocess.CalledProcessError(1, 'gh')
        lag = [dict(draft=True), error, OSError(), dict(draft=True)]
        missing = [error, ValueError(), error]
        self.after('releases/', lag)
        self.after('git/ref/tags/', missing)
        self.run_publish()
        row, = self.hub.releases.values()
        self.assertEqual((row['draft'], lag, missing, self.hub.deleted), (False, [], [], []))

    def test_no_answer_after_publication_withdraws_nothing(self):
        for prefix in ('releases/', 'git/ref/tags/'):
            self.setUp()
            self.after(prefix, [subprocess.CalledProcessError(1, 'gh')]*p.READS)
            waits = []
            with self.subTest(prefix=prefix), patch.object(p.time, 'sleep', waits.append), \
                    self.assertRaises(p.Unsure):
                self.run_publish()
            row, = self.hub.releases.values()
            self.assertEqual((row['draft'], self.hub.deleted), (False, []))
            self.assertEqual(sum(waits), (p.READS-1)*p.READ_WAIT)
            self.assertGreaterEqual(sum(waits), 60)

    def test_failure_after_publication_withdraws_only_the_bundle(self):
        def fail(m, c):
            raise SystemExit('Public bytes differ')
        tag_moved = lambda: self.hub.tags.update({TAG: 'b'*40})

        def corrupt():
            row = next(iter(self.hub.releases.values()))
            row['assets'][1]['digest'] = 'sha256:'+'b'*64

        for name, after in [('download', None), ('tag', tag_moved), ('digest', corrupt)]:
            self.setUp()

            def downloads(m, c, keep=None):
                if after is None:
                    fail(m, c)
            write = self.hub.write

            def publish(method, path, fields):
                row = write(method, path, fields)
                if method == 'PATCH' and after:
                    after()
                return row
            self.hub.write = publish
            with self.subTest(name=name), self.assertRaises(SystemExit):
                self.run_publish(downloads)
            row, = self.hub.releases.values()
            self.assertFalse(row['draft'])
            self.assertEqual([a['name'] for a in row['assets']], [SOURCE], name)
            self.assertEqual(len(self.hub.deleted), 1)
            self.assertTrue(self.hub.deleted[0].startswith('releases/assets/'))


class Recheck(Case):
    def setUp(self):
        super().setUp()
        self.rid = self.hub.publish(self.c)
        self.env.pop('CANDIDATE')
        self.env['ACTION'] = 'verify'

    def test_only_downloads_again(self):
        seen = []
        self.run_publish(lambda m, c, keep=None: (seen.append(copy.deepcopy(c['files'])), download(m, c, keep)))
        self.assertEqual(seen, [self.c['files']])
        self.assertEqual((self.hub.writes, self.hub.deleted), ([], []))
        self.assertIn('Verified '+TAG, (self.tmp/'summary').read_text())

    def test_failed_download_fails_without_changing_the_release(self):
        def fail(m, c, keep=None):
            raise SystemExit('Public bytes differ')
        before = [a['name'] for a in self.hub.releases[self.rid]['assets']]
        with self.assertRaises(SystemExit):
            self.run_publish(fail)
        self.assertEqual([a['name'] for a in self.hub.releases[self.rid]['assets']], before)
        self.assertEqual(len(before), 2)
        self.assertEqual((self.hub.writes, self.hub.deleted), ([], []))

    def test_broken_contract_fails_without_changes(self):
        row = self.hub.releases[self.rid]
        changes = [lambda: row.update(assets=row['assets'][:1]),
                   lambda: row.update(assets=row['assets']+[row['assets'][0] | dict(name='x.tar')]),
                   lambda: row['assets'][0].update(digest=None),
                   lambda: (row['assets'][0].update(digest='sha256:'+'Z'*64), row.update(body=row['body']+'Z'*64)),
                   lambda: row['assets'][0].update(state='starter'),
                   lambda: row.update(body='no digests here'),
                   lambda: row.update(name='Other'),
                   lambda: row.update(author=dict(login='snowch')),
                   lambda: self.hub.manifests.update({SHA: MANIFEST | dict(tag='v0.1.0-rc.8')}),
                   lambda: (self.manifest(MANIFEST | dict(expect=dict(source_sha256='b'*64))),
                            self.hub.manifests.update({SHA: MANIFEST | dict(expect=dict(source_sha256='b'*64))})),
                   lambda: self.hub.tags.update({TAG: 'short'})]
        original = copy.deepcopy(row)
        for change in changes:
            self.hub.releases[self.rid] = row = copy.deepcopy(original)
            self.hub.manifests = {SHA: MANIFEST}
            self.hub.tags = {TAG: SHA}
            self.manifest(MANIFEST)
            change()
            with self.subTest(case=changes.index(change)), self.assertRaises(SystemExit):
                self.run_publish()
            self.assertEqual((self.hub.writes, self.hub.deleted), ([], []))

    def test_notes_must_be_what_publish_wrote(self):
        """Both digests alone are not enough. The warnings and every value must be as rendered."""
        row = self.hub.releases[self.rid]
        notes = row['body']
        digests = ' '.join(pin for _, pin in self.c['files'].values())
        for body in (digests, notes.replace(p.WARNING, 'Use any code'), notes.replace(p.SECRETS, ''),
                     notes.replace(self.c['inventory'], 'f'*64), notes + '\nMore.',
                     notes.replace(TAG, 'v9.9.9-rc.9')):
            row['body'] = body
            with self.subTest(body=body), self.assertRaisesRegex(SystemExit, 'notes differ'):
                self.run_publish()
            self.assertEqual((self.hub.writes, self.hub.deleted, self.attests), ([], [], []))
        row['body'] = '\n' + notes.replace('\n', '\r\n') + '\r\n'
        self.run_publish()
        self.assertIn('Verified '+TAG, (self.tmp/'summary').read_text())
        self.assertIn(self.c['inventory'], (self.tmp/'summary').read_text())

    def test_notes_template_is_the_one_at_the_tagged_commit(self):
        """main may have moved and changed the template. The release keeps the notes it was published with."""
        (self.here/'notes/next.md').write_text(NOTES.replace('Sizes', 'Bytes'))
        self.run_publish()
        self.hub.notes[SHA] = NOTES.replace('Sizes', 'Bytes')
        with self.assertRaisesRegex(SystemExit, 'notes differ'):
            self.run_publish()
        self.hub.notes[SHA] = NOTES.replace('\n', '\r\n')
        self.run_publish()

    def test_inventory_comes_from_the_public_bundle(self):
        def other(m, c, keep=None):
            download(m, c, keep)
            name = keep/BUNDLE
            with tarfile.open(name) as old:
                members = {i.name: old.extractfile(i).read() for i in old.getmembers()}
            name.write_bytes(archive(members | {'SHA256SUMS': b'other'}))
        with self.assertRaisesRegex(SystemExit, 'notes differ'):
            self.run_publish(other)

        def missing(m, c, keep=None):
            download(m, c, keep)
            (keep/BUNDLE).write_bytes(archive({'source.tar': b''}))
        with self.assertRaisesRegex(SystemExit, 'no SHA256SUMS'):
            self.run_publish(missing)

    def test_tag_must_be_a_commit(self):
        read = self.hub.read

        def annotated(path):
            row = read(path)
            if path.startswith('git/ref/tags/'):
                row['object']['type'] = 'tag'
            return row
        self.hub.read = annotated
        with self.assertRaises(SystemExit):
            self.run_publish()


class Origin(Case):
    """Proof of origin is GitHub's attestation for both files, as C Foundry checks it."""

    def test_command_is_c_foundrys(self):
        # The exact certificate identity. --signer-workflow is a prefix match and gh refuses both together.
        self.assertEqual(p.proof(Path('/x/f.tar'), SHA), [
            'gh', 'attestation', 'verify', '/x/f.tar', '--repo', REPO,
            '--cert-identity', f'https://github.com/{REPO}/.github/workflows/release.yml@refs/heads/main',
            '--source-ref', 'refs/heads/main', '--source-digest', SHA, '--deny-self-hosted-runners'])

    def test_wrapper(self):
        calls, codes = [], [1, 0]

        def run(command, capture_output, text):
            calls.append(command)
            return subprocess.CompletedProcess(command, codes.pop(0), '', 'not yet')
        path = self.tmp/'f.tar'
        with patch.object(p.subprocess, 'run', side_effect=run):
            ATTESTED(path, SHA)
        self.assertEqual(calls, [p.proof(path, SHA)]*2)
        codes[:] = [1]*p.PROOF_TRIES
        calls.clear()
        with patch.object(p.subprocess, 'run', side_effect=run), self.assertRaises(SystemExit):
            ATTESTED(path, SHA)
        self.assertEqual(len(calls), p.PROOF_TRIES)


class Home(Case):
    def page(self, body):
        self.hub.home = '<!doctype html><html><body>' + body + '</body></html>'
        p.home(MANIFEST)

    def test_accepts_the_rule(self):
        p.home(MANIFEST)
        self.page('<main><p>Use trusted code only. <em>Keep secrets out of the guest.</em></p>'
                  '<p><a class="x" href="linux/site/index.html">Guest</a></p><div hidden><p>x</p></div></main>')
        self.page('<p hidden>x</p><p>Use trusted code only</p><p>Keep secrets out of the guest</p>'
                  '<img src="a.png"><a href="linux/site/index.html">Guest</a>')

    def test_refuses_what_c_foundry_refuses(self):
        good = ('<p>Use trusted code only.</p>', '<p>Keep secrets out of the guest.</p>',
                '<a href="linux/site/index.html">Guest</a>')
        variants = {
            'missing warning': ('', good[1], good[2]),
            'missing secrets': (good[0], '', good[2]),
            'missing link': (good[0], good[1], ''),
            'hidden warning': ('<p hidden>Use trusted code only.</p>', good[1], good[2]),
            'hidden ancestor': ('<div hidden=""><section><p>Use trusted code only.</p></section></div>',
                                good[1], good[2]),
            'self-closing hidden stays open': ('<div hidden/><p>Use trusted code only.</p>', good[1], good[2]),
            'script': ('<script>document.write("Use trusted code only.")</script>', good[1], good[2]),
            'template': ('<template><p>Use trusted code only.</p></template>', good[1], good[2]),
            'style': ('<style>/* Keep secrets out of the guest */</style>', '', good[2]),
            'comment': ('<!-- Use trusted code only. -->', good[1], good[2]),
            'attribute': ('<p title="Use trusted code only.">x</p>', good[1], good[2]),
            'hidden link': (good[0], good[1], '<a hidden href="linux/site/index.html">Guest</a>'),
            'link in hidden': (good[0], good[1], '<nav hidden><a href="linux/site/index.html">G</a></nav>'),
            'absolute link': (good[0], good[1], '<a href="/linux/site/index.html">Guest</a>'),
            'other link': (good[0], good[1], '<a href="linux/site/">Guest</a>'),
            'link only in script': (good[0], good[1], '<script>x=\'<a href="linux/site/index.html">\'</script>'),
            'link not an anchor': (good[0], good[1], '<link href="linux/site/index.html">'),
        }
        for name, parts in variants.items():
            with self.subTest(name=name), self.assertRaises(SystemExit):
                self.page(''.join(parts))

    def test_reads_the_course_revision_as_base64(self):
        upstream = self.hub.upstream
        for change in (dict(encoding='none'), dict(type='dir')):
            with self.subTest(change=change), \
                    patch.object(p, 'upstream', lambda path: upstream(path) | change), self.assertRaises(SystemExit):
                p.home(MANIFEST)


class Harness(Case):
    def test_must_be_on_shared_main(self):
        self.assertEqual(p.pinned(MANIFEST, self.hub.read), HARNESS)
        self.hub.merged[HARNESS] = 'identical'
        self.assertEqual(p.pinned(MANIFEST, self.hub.read), HARNESS)
        for status in ('behind', 'diverged'):
            self.hub.merged[HARNESS] = status
            with self.subTest(status=status), self.assertRaises(SystemExit):
                p.pinned(MANIFEST, self.hub.read)
        self.hub.merged[HARNESS] = 'ahead'
        self.hub.build = "REV = 'abc'\n"
        with self.assertRaises(SystemExit):
            p.pinned(MANIFEST, self.hub.read)


class Precheck(Case):
    """site/ at the course revision must match course.sha256 before the 75-minute build."""

    def setUp(self):
        super().setUp()
        self.course = self.tmp/'course'
        self.files = {'index.html': b'<p>home</p>', 'chapters/one/lesson.mjs': b'export {}\n'}
        self.commit()

    def git(self, *args):
        return subprocess.check_output(['git', '-C', str(self.course), '-c', 'user.name=t', '-c', 'user.email=t@t',
                                        *args]).decode().strip()

    def commit(self, files=None, pins=None, build=BUILD, link=None):
        if self.course.exists():
            subprocess.run(['rm', '-rf', str(self.course)], check=True)
        (self.course/'site').mkdir(parents=True)
        self.git('init', '-q')
        files = self.files if files is None else files
        for name, data in files.items():
            (self.course/'site'/name).parent.mkdir(parents=True, exist_ok=True)
            (self.course/'site'/name).write_bytes(data)
        if link:
            (self.course/'site'/link).symlink_to('index.html')
        pins = {n: sha(d) for n, d in self.files.items()} if pins is None else pins
        (self.course/'course.sha256').write_text(''.join(f'{v}  {k}\n' for k, v in sorted(pins.items())))
        (self.course/'build.py').write_text(build)
        self.git('add', '-A')
        self.git('commit', '-q', '-m', 'x')
        return self.git('rev-parse', 'HEAD')

    def check(self, revision=None, harness=HARNESS):
        p.precheck(dict(REVISION=revision or self.git('rev-parse', 'HEAD'), HARNESS=harness), self.course)

    def test_matches(self):
        self.check()

    def test_refuses(self):
        extra = dict(self.files, **{'extra.html': b'x'})
        changed = dict(self.files, **{'index.html': b'<p>changed</p>'})
        for name, kwargs in [('changed', dict(files=changed)), ('extra', dict(files=extra)),
                             ('missing', dict(files={'index.html': self.files['index.html']})),
                             ('symlink', dict(link='alias.html')),
                ('listed symlink', dict(link='alias.html', pins={**{n: sha(d) for n, d in self.files.items()},
                                                                'alias.html': sha(b'index.html')})),
                             ('other harness', dict(build=f"REV = '{SHA}'\n")),
                             ('no harness', dict(build=''))]:
            self.commit(**kwargs)
            with self.subTest(name=name), self.assertRaises(SystemExit):
                self.check()
        self.commit()
        for env in (dict(revision='b'*40), dict(harness=SHA), dict(harness='x')):
            with self.subTest(env=env), self.assertRaises(SystemExit):
                self.check(**env)
        with self.assertRaises(SystemExit):
            p.precheck(dict(HARNESS=HARNESS), self.course)


class Paths(Case):
    """The publish job takes its path from the plan and the build, never from what it finds on GitHub."""

    def test_action(self):
        self.assertEqual(p.action(dict(ACTION='build', CANDIDATE='x')), 'build')
        self.assertEqual(p.action(dict(ACTION='verify', CANDIDATE='')), 'verify')
        self.assertEqual(p.action(dict(ACTION='verify')), 'verify')
        for env in (dict(), dict(ACTION=''), dict(ACTION='none'), dict(ACTION='publish'),
                    dict(ACTION='verify', CANDIDATE='{}')):
            with self.subTest(env=env), self.assertRaises(SystemExit):
                p.action(env)

    def test_stage_names_both_files_for_the_attestation(self):
        subjects = self.tmp/'subjects.sha256'
        p.stage(self.env, self.hub.read, self.root, subjects)
        self.assertEqual(subjects.read_text(), ''.join(
            f'{pin}  {name}\n' for name, (_, pin) in sorted(self.c['files'].items())))
        self.assertEqual(self.outputs(), dict(attest='true'))
        self.assertEqual((self.hub.writes, self.hub.deleted), ([], []))
        with self.assertRaises(FileExistsError):
            p.stage(self.env, self.hub.read, self.root, subjects)

    def test_stage_verify_path_attests_nothing(self):
        self.hub.publish(self.c)
        subjects = self.tmp/'subjects.sha256'
        p.stage(self.env | dict(ACTION='verify', CANDIDATE=''), self.hub.read, self.root, subjects)
        self.assertEqual((subjects.read_text(), self.outputs()), ('', dict(attest='false')))

    def test_stage_attests_nothing_when_the_tag_is_published(self):
        """For example the checks run was re-run, and the first release run published. Publish checks it."""
        self.hub.publish(self.c)
        (self.root/'source.tar').write_bytes(b'not even a tar')  # Nothing of this run's pair is read.
        subjects = self.tmp/'subjects.sha256'
        p.stage(self.env, self.hub.read, self.root, subjects)
        self.assertEqual((subjects.read_text(), self.outputs()), ('', dict(attest='false')))
        self.assertEqual((self.hub.writes, self.hub.deleted, self.attests, self.mirrors), ([], [], [], []))

    def test_stage_refuses_before_writing_subjects(self):
        cases = [lambda: self.hub.publish(self.c, draft=True), lambda: self.hub.tags.update({TAG: SHA}),
                 lambda: setattr(self.hub, 'main', 'b'*40),
                 lambda: (self.root/'extra').write_bytes(b'x'),
                 lambda: setattr(self.hub, 'reviewed', REVIEWED.replace(CSS, '9'*64)),
                 lambda: self.env.update(CANDIDATE=json.dumps(self.c | dict(inventory='b'*64))),
                 lambda: self.env.update(ACTION='verify')]
        for change in cases:
            self.setUp()
            change()
            subjects = self.tmp/'subjects.sha256'
            with self.subTest(case=cases.index(change)), self.assertRaises(SystemExit):
                p.stage(self.env, self.hub.read, self.root, subjects)
            self.assertFalse(subjects.exists())
            self.assertEqual(self.outputs(), {})
            self.assertEqual((self.hub.writes, self.hub.deleted), ([], []))


class Race(Case):
    """A pair was built in this run. A release that exists already is an incident, never ours."""

    def test_foreign_public_release_fails_and_changes_nothing(self):
        for author in ('github-actions[bot]', 'snowch'):
            for draftless, tag in ((True, True), (False, True), (True, False)):
                self.setUp()
                rid = self.hub.publish(self.c)
                self.hub.releases[rid]['author'] = dict(login=author)
                if not draftless:
                    self.hub.publish(self.c, draft=True)
                if not tag:
                    self.hub.tags.clear()  # The tag API can lag behind the release.
                before = copy.deepcopy(self.hub.releases)
                with self.subTest(author=author, draftless=draftless, tag=tag), \
                        self.assertRaises(SystemExit) as caught:
                    self.run_publish()
                self.assertIn('Not publishing', str(caught.exception))
                self.assertEqual((self.hub.writes, self.hub.deleted, self.attests), ([], [], []))
                self.assertEqual(self.hub.releases, before)

    def test_foreign_tag_fails_and_changes_nothing(self):
        self.hub.tags[TAG] = SHA
        with self.assertRaises(SystemExit):
            self.run_publish()
        self.assertEqual((self.hub.writes, self.hub.deleted, self.attests), ([], [], []))

    def test_release_published_before_ours_stops_before_publication(self):
        def upload(rid, path, size):
            self.hub.upload(rid, path, size)
            if path.name == BUNDLE:
                self.hub.publish(self.c)  # Someone else publishes the tag during our upload.
        with patch.object(p.delivery, 'write', side_effect=self.hub.write), \
                patch.object(p.delivery, 'upload_asset', side_effect=upload), \
                patch.object(p.subprocess, 'run', side_effect=self.hub.delete), self.assertRaises(SystemExit):
            p.publish(self.env, self.hub.read, self.root)
        self.assertEqual([w[0] for w in self.hub.writes], ['POST'])
        self.assertEqual(self.hub.deleted, [])

    def test_tag_created_before_ours_stops_before_publication(self):
        def upload(rid, path, size):
            self.hub.upload(rid, path, size)
            self.hub.tags[TAG] = 'b'*40
        with patch.object(p.delivery, 'write', side_effect=self.hub.write), \
                patch.object(p.delivery, 'upload_asset', side_effect=upload), \
                patch.object(p.subprocess, 'run', side_effect=self.hub.delete), self.assertRaises(SystemExit):
            p.publish(self.env, self.hub.read, self.root)
        self.assertEqual([w[0] for w in self.hub.writes], ['POST'])


class Attest(Case):
    def test_both_files_are_checked_before_anything_changes(self):
        old = self.hub.publish(self.c, draft=True)
        self.hub.releases[old] |= dict(body=p.MARK+'. Run 1. Inventory SHA-256 x')
        deleted_at = []
        delete = self.hub.delete

        def spy(command, check):
            deleted_at.append(len(self.attests))
            return delete(command, check)
        self.hub.delete = spy
        self.run_publish()
        self.assertEqual(sorted(self.attests), sorted((n, v[1], SHA, 0) for n, v in self.c['files'].items()))
        self.assertEqual(deleted_at, [2])

    def test_missing_attestation_stops_before_anything_changes(self):
        old = self.hub.publish(self.c, draft=True)
        self.hub.releases[old] |= dict(body=p.MARK+'. Run 1. Inventory SHA-256 x')

        def refuse(path, commit):
            raise SystemExit('No attestation')
        with patch.object(p, 'attested', refuse), self.assertRaises(SystemExit):
            self.run_publish()
        self.assertEqual((self.hub.writes, self.hub.deleted), ([], []))


class Interrupted(Case):
    """Only a definite wrong answer withdraws the bundle."""

    def test_cancellation_outage_or_error_after_publication_withdraws_nothing(self):
        for error in (KeyboardInterrupt(), p.Unsure('Could not download'), KeyError('assets'), RuntimeError()):
            self.setUp()

            def downloads(m, c, keep=None):
                raise error
            with self.subTest(error=error), self.assertRaises(type(error)):
                self.run_publish(downloads)
            row, = self.hub.releases.values()
            self.assertEqual((row['draft'], len(row['assets']), self.hub.deleted), (False, 2, []))

    def test_download_outage_after_publication_withdraws_nothing(self):
        opener = type('Opener', (), dict(open=lambda self, url, timeout: (_ for _ in ()).throw(TimeoutError())))()
        with patch.object(p.urllib.request, 'build_opener', return_value=opener), \
                patch.object(p.delivery, 'write', side_effect=self.hub.write), \
                patch.object(p.delivery, 'upload_asset', side_effect=self.hub.upload), \
                patch.object(p.subprocess, 'run', side_effect=self.hub.delete), self.assertRaises(p.Unsure):
            p.publish(self.env, self.hub.read, self.root)
        row, = self.hub.releases.values()
        self.assertEqual((row['draft'], len(row['assets']), self.hub.deleted), (False, 2, []))


class Verify(Case):
    """No pair was built. An earlier publication is checked again, attestation included."""

    def setUp(self):
        super().setUp()
        self.rid = self.hub.publish(self.c)
        self.env.pop('CANDIDATE')
        self.env['ACTION'] = 'verify'

    def test_checks_the_attestation_of_the_downloaded_files(self):
        self.run_publish()
        self.assertEqual(sorted(self.attests), sorted((n, pin, SHA, 0) for n, (_, pin) in self.c['files'].items()))
        self.assertEqual((self.hub.writes, self.hub.deleted), ([], []))

    def test_release_published_by_hand_fails(self):
        def refuse(path, commit):
            raise SystemExit('No attestation')
        with patch.object(p, 'attested', refuse), self.assertRaises(SystemExit):
            self.run_publish()
        self.assertEqual((self.hub.writes, self.hub.deleted), ([], []))
        self.assertNotIn('Verified', (self.tmp/'summary').read_text())

    def test_attestation_is_for_the_tagged_commit(self):
        """The tag names the commit that published. This run may be for a later commit."""
        tagged = 'e'*40
        self.hub.releases.clear()
        self.hub.publish(self.c, commit=tagged)
        self.hub.manifests[tagged] = MANIFEST
        self.run_publish()
        self.assertEqual({a[2] for a in self.attests}, {tagged})
        self.assertEqual(len(self.attests), 2)

    def test_main_may_have_moved(self):
        self.hub.main = 'b'*40
        self.hub.merged[SHA] = 'ahead'
        self.run_publish()
        self.assertIn('Verified '+TAG, (self.tmp/'summary').read_text())
        self.hub.merged[SHA] = 'diverged'
        with self.assertRaises(SystemExit):
            self.run_publish()

    def test_needs_exactly_one_published_release(self):
        self.hub.publish(self.c)
        with self.assertRaises(SystemExit):
            self.run_publish()
        self.hub.releases = {}
        with self.assertRaises(SystemExit):
            self.run_publish()
        self.assertEqual((self.hub.writes, self.hub.deleted, self.attests), ([], [], []))

    def test_a_built_pair_is_never_verified(self):
        self.env['CANDIDATE'] = json.dumps(self.c)
        with self.assertRaises(SystemExit):
            self.run_publish()
        self.assertEqual((self.hub.writes, self.hub.deleted, self.attests), ([], [], []))


class Contract(Case):
    """Before attesting, refuse every pair C Foundry's unpack and compare would refuse."""

    def refuses(self, message, **kwargs):
        pair(self.root, **kwargs)
        with self.assertRaisesRegex(SystemExit, message):
            p.inspect(self.root, MANIFEST)
        with self.assertRaisesRegex(SystemExit, message):
            p.seal(self.env, self.root)

    def test_consistent_pair_names_the_shared_source(self):
        self.assertEqual(p.examine(self.root, MANIFEST),
                         (self.c, (MIRROR, len(SOURCES[MIRROR]), sha(SOURCES[MIRROR]))))

    def test_rows_must_match_the_shipped_bytes(self):
        for name, wrong in (('course.css', 'pipeline-sandbox-course/course.css'), ('supplement', SUPPLEMENT)):
            listing = re.sub(rf'(?m)^[0-9a-f]{{64}}  {re.escape(wrong)}$'.encode(), f"{'9'*64}  {wrong}".encode(),
                             LISTING)
            self.assertNotEqual(listing, LISTING)
            with self.subTest(name=name):
                self.refuses('Course file differs from SHA256SUMS: '+wrong.removeprefix('pipeline-sandbox-course/'),
                             listing=listing)

    def test_the_bundle_copy_comes_first(self):
        # source.tar has a matching copy, but C Foundry takes the bundle's.
        sources = SOURCES | {'pipeline-sandbox-course/course.css': SHIPPED['course.css']}
        self.refuses('Course file differs from SHA256SUMS: course.css', sources=sources,
                     change={WEB+'course.css': b'other'}, listing=LISTING)

    def test_every_listed_file_exists(self):
        self.refuses('Missing course file course.css', drop=[WEB+'course.css'])
        self.refuses('Missing course file review/source-supplement.tar', sources={MIRROR: SOURCES[MIRROR]})
        extra = LISTING + f"{sha(b'x')}  pipeline-sandbox-course/linux/extra.js\n".encode()
        self.refuses('Missing course file linux/extra.js', listing=extra)

    def test_listed_files_are_regular(self):
        self.refuses('Not a regular file: '+WEB+'course.css', change={WEB+'course.css': ('link', 'index.html')})
        # The bundle's symlink is refused even when source.tar has a regular copy.
        self.refuses('Not a regular file: '+WEB+'course.css', change={WEB+'course.css': ('link', 'index.html')},
                     sources=SOURCES | {'pipeline-sandbox-course/course.css': SHIPPED['course.css']})
        self.refuses('Not a regular file: '+SUPPLEMENT, sources=SOURCES | {SUPPLEMENT: ('link', MIRROR)})

    def test_the_guest_notices_page_is_listed(self):
        row = f"{sha(LAUNCH)}  pipeline-sandbox-course/linux/site/index.html\n".encode()
        self.assertIn(row, LISTING)
        self.refuses('SHA256SUMS must list pipeline-sandbox-course/linux/site/index.html', listing=LISTING.replace(row, b''))

    def test_licences_notices_supplement_and_release_module_are_listed(self):
        """C Foundry deploys only listed rows, so these must be rows, not only files in the bundle."""
        self.assertEqual(p.LISTED, ('linux/site/index.html', 'linux/release.mjs', 'review/index.html',
                                    'review/source-supplement.tar', 'review/GPL-2.txt', 'review/LGPL-2.txt',
                                    'review/LGPL-2.1.txt'))
        for name in p.LISTED:
            row = re.search(rf'(?m)^[0-9a-f]{{64}}  pipeline-sandbox-course/{re.escape(name)}\n'.encode(), LISTING)
            self.assertIsNotNone(row, name)
            with self.subTest(name=name):
                self.refuses('SHA256SUMS must list pipeline-sandbox-course/'+name, listing=LISTING.replace(row[0], b''))

    def test_exactly_one_shared_source_row(self):
        row = f"{sha(SOURCES[MIRROR])}  {MIRROR}\n".encode()
        other = MIRROR.replace('linux/', 'other/')
        for listing in (LISTING.replace(row, b''), LISTING.replace(row, row.replace(b'pipeline-sandbox-shared/', b'x/')),
                        LISTING + row.replace(MIRROR.encode(), other.encode())):
            with self.subTest(listing=listing):
                self.refuses('Expected one shared source row', listing=listing, sources=SOURCES | {other: b'x'})

    def test_the_shared_source_is_in_source_tar(self):
        self.refuses('source.tar does not contain the shared source row', sources={SUPPLEMENT: b'supplement'})
        self.refuses('The shared source in source.tar differs', sources=SOURCES | {MIRROR: b'other'})
        self.refuses('Not a regular file: '+MIRROR, sources=SOURCES | {MIRROR: ('link', SUPPLEMENT)})
        # Only source.tar counts. A copy in the bundle does not.
        self.refuses('source.tar does not contain the shared source row', sources={SUPPLEMENT: b'supplement'},
                     change={'web/'+MIRROR: SOURCES[MIRROR]})

    def test_source_tar_is_a_tar(self):
        for data in (b'source bytes', b''):
            with self.subTest(data=data):
                self.refuses('source.tar is not a tar file', source=data)
        pair(self.root)
        (self.root/'offline.tar').write_bytes(b'offline bytes')
        with self.assertRaisesRegex(SystemExit, 'offline.tar is not a tar file'):
            p.inspect(self.root, MANIFEST)

    def test_paths_are_safe_and_normal(self):
        for name in ('pipeline-sandbox-course/linux/../linux/x.js', '/pipeline-sandbox-course/x.js', 'pipeline-sandbox-course/./x.js', 'pipeline-sandbox-course//x.js',
                     './pipeline-sandbox-course/x.js', 'pipeline-sandbox-course/x.js/', 'pipeline-sandbox-course/..', '../pipeline-sandbox-course/x.js'):
            with self.subTest(name=name):
                self.refuses('Unsafe path', listing=LISTING + f"{sha(b'x')}  {name}\n".encode(),
                             change={'web/'+name.lstrip('/'): b'x'})
                with self.assertRaisesRegex(SystemExit, 'Unsafe path'):
                    p.listing(f"{'1'*64}  {name.removeprefix('pipeline-sandbox-course/')}\n")

    def test_no_file_is_also_a_folder(self):
        listing = LISTING + f"{sha(b'x')}  pipeline-sandbox-course/review\n".encode()
        self.refuses('A course file in SHA256SUMS is also a folder', listing=listing,
                     sources=SOURCES | {'pipeline-sandbox-course/review': b'x'})

    def test_size_limits(self):
        total = sum(len(d) for d in SHIPPED.values()) + len(SOURCES[SUPPLEMENT])
        with patch.object(p, 'SITE_LIMIT', total + p.MARKER_ROOM + 1):
            p.inspect(self.root, MANIFEST)
        with patch.object(p, 'SITE_LIMIT', total + p.MARKER_ROOM), \
                self.assertRaisesRegex(SystemExit, 'exceed the GitHub Pages size limit'):
            p.inspect(self.root, MANIFEST)
        biggest = max(size for size, _ in self.c['files'].values())
        with patch.object(p, 'MAX_ASSET', biggest):
            p.inspect(self.root, MANIFEST)
        with patch.object(p, 'MAX_ASSET', biggest - 1), self.assertRaisesRegex(SystemExit, 'over 3 GiB'):
            p.inspect(self.root, MANIFEST)

    def test_publish_job_checks_the_contract_and_pages_before_anything_changes(self):
        p.stage(self.env, self.hub.read, self.root, self.tmp/'subjects.sha256')
        self.assertEqual(self.mirrors, [(MIRROR, len(SOURCES[MIRROR]), sha(SOURCES[MIRROR]))])
        self.setUp()
        self.c = pair(self.root, sources={SUPPLEMENT: b'supplement'})
        self.env['CANDIDATE'] = json.dumps(self.c)
        with self.assertRaisesRegex(SystemExit, 'shared source row'):
            self.run_publish()
        self.assertEqual((self.hub.writes, self.hub.deleted, self.attests, self.mirrors), ([], [], [], []))


class Pages(Case):
    """Shared Pages must serve the shared source row directly, as C Foundry downloads it."""
    ROW = (MIRROR, len(SOURCES[MIRROR]), sha(SOURCES[MIRROR]))

    def serve(self, *responses):
        urls, handlers, waits = [], [], []

        class Opener:
            def open(self, url, timeout):
                urls.append(url)
                item = responses[len(urls)-1]
                if isinstance(item, Exception):
                    raise item
                return item

        def build(*args):
            handlers.extend(args)
            return Opener()
        with patch.object(p.urllib.request, 'build_opener', build), patch.object(p.time, 'sleep', waits.append):
            MIRRORED(*self.ROW)
        return urls, handlers, waits

    def test_served(self):
        urls, handlers, _ = self.serve(Response(SOURCES[MIRROR]))
        self.assertEqual(urls, ['https://snowch-labs.github.io/' + MIRROR])
        self.assertEqual(handlers, [p.Direct])

    def test_redirects_are_not_followed(self):
        self.assertIsNone(p.Direct().redirect_request(None, None, 301, 'Moved', {}, 'https://example.com/'))
        self.assertTrue(issubclass(p.Direct, p.urllib.request.HTTPRedirectHandler))

    def test_missing_or_unreachable_fails_after_retries(self):
        missing = urllib.error.HTTPError('u', 404, 'Not Found', {}, None)
        for responses in ([missing]*p.PROOF_TRIES, [TimeoutError()]*p.PROOF_TRIES,
                          [Response(SOURCES[MIRROR], cut=3)]*p.PROOF_TRIES):
            with self.subTest(responses=responses), self.assertRaisesRegex(SystemExit, 'does not serve'):
                self.serve(*responses)
        urls, _, waits = self.serve(missing, Response(SOURCES[MIRROR]))
        self.assertEqual((len(urls), waits), (2, [p.PROOF_WAIT]))

    def test_wrong_bytes_fail_at_once(self):
        for data in (b'other bytes!!', SOURCES[MIRROR] + b'x'):
            with self.subTest(data=data), self.assertRaises(SystemExit):
                self.serve(Response(data))


class Limits(Case):
    def test_course_files_over_one_mebibyte(self):
        upstream = self.hub.upstream
        p.home(MANIFEST)
        for change in (dict(size=p.CONTENTS_LIMIT+1), dict(encoding='none', content=''),
                       dict(content=base64.b64encode(HOME.encode() + b' '*p.CONTENTS_LIMIT).decode())):
            with self.subTest(change=change), \
                    patch.object(p, 'upstream', lambda path: upstream(path) | change), \
                    self.assertRaisesRegex(SystemExit, 'site/index.html at the course revision is (over 1 MiB|too large)'):
                p.home(MANIFEST)
        with patch.object(p, 'upstream', lambda path: upstream(path) | dict(size=p.CONTENTS_LIMIT)):
            p.home(MANIFEST)

    def test_manifest_size_and_tag_length(self):
        self.manifest(MANIFEST | dict(title='x'*(p.MANIFEST_LIMIT-len(json.dumps(MANIFEST | dict(title=''))))))
        p.load()
        self.manifest(MANIFEST | dict(title='x'*p.MANIFEST_LIMIT))
        with self.assertRaisesRegex(SystemExit, 'over 100000 bytes'):
            p.load()
        for tag, ok in (('v1.2.3-rc.' + '1'*54, True), ('v1.2.3-rc.' + '1'*55, False)):
            self.manifest(MANIFEST | dict(tag=tag))
            with self.subTest(tag=len(tag)):
                if ok:
                    p.load()
                else:
                    self.assertRaises(SystemExit, p.load)


class Earlier(Case):
    """A pair was built, but the tag was published before this publish job started."""

    def setUp(self):
        super().setUp()
        self.rid = self.hub.publish(self.c)
        (self.tmp/'attested.sha256').write_text('')  # stage saw the release and named nothing.

    def test_an_earlier_runs_release_is_only_verified(self):
        out = io.StringIO()
        with patch('sys.stdout', out):
            seen = []
            self.run_publish(lambda m, c, keep=None: (seen.append(copy.deepcopy(c['files'])), download(m, c, keep)))
        self.assertEqual(seen, [self.c['files']])
        self.assertEqual(sorted(a[0] for a in self.attests), sorted(self.c['files']))
        self.assertEqual({a[2] for a in self.attests}, {SHA})
        self.assertEqual((self.hub.writes, self.hub.deleted, self.mirrors), ([], [], []))
        self.assertIn('An earlier run published', out.getvalue())
        self.assertNotIn('Find out', out.getvalue())
        self.assertIn('Verified '+TAG, (self.tmp/'summary').read_text())

    def test_main_may_have_moved(self):
        self.hub.main = 'b'*40
        self.hub.merged[SHA] = 'ahead'
        self.run_publish()
        self.assertEqual(self.hub.writes, [])

    def incident(self, *patches):
        out = io.StringIO()
        with patch('sys.stdout', out), contextlib.ExitStack() as stack:
            for item in patches:
                stack.enter_context(item)
            with self.assertRaisesRegex(SystemExit, 'Not publishing'):
                self.run_publish()
        self.assertIn('Find out who did it', out.getvalue())
        self.assertEqual((self.hub.writes, self.hub.deleted), ([], []))

    def test_an_unconfirmed_attestation_is_not_reported_as_an_incident(self):
        """gh cannot tell a slow attestation service from a missing attestation."""
        def refuse(path, commit):
            raise p.Unproven('No attestation')
        out = io.StringIO()
        with patch('sys.stdout', out), patch.object(p, 'attested', refuse), \
                self.assertRaisesRegex(SystemExit, 'No attestation'):
            self.run_publish()
        self.assertNotIn('Find out', out.getvalue())
        self.assertIn('attestation could not be confirmed', out.getvalue())
        self.assertEqual((self.hub.writes, self.hub.deleted), ([], []))

    def test_the_attestation_check_raises_unproven(self):
        result = subprocess.CompletedProcess([], 1, '', 'HTTP 404: Not Found')
        with patch.object(p.subprocess, 'run', return_value=result), patch('sys.stdout', io.StringIO()), \
                self.assertRaises(p.Unproven):
            ATTESTED(self.root/'source.tar', SHA)
        self.assertTrue(issubclass(p.Unproven, SystemExit))

    def test_a_release_with_other_notes_is_an_incident(self):
        self.hub.releases[self.rid]['body'] += '\nOther.'
        self.incident()

    def test_a_release_failing_any_check_is_an_incident(self):
        self.hub.releases[self.rid]['author'] = dict(login='snowch')
        self.incident()

    def test_a_release_for_another_commit_is_an_incident(self):
        self.hub.tags[TAG] = 'e'*40
        self.hub.releases[self.rid]['target_commitish'] = 'e'*40
        self.hub.manifests['e'*40] = MANIFEST
        self.incident()
        self.assertEqual(self.attests, [])

    def test_two_published_releases_are_an_incident(self):
        self.hub.publish(self.c)
        self.incident()

    def test_a_release_that_appears_after_stage_named_files_is_an_incident(self):
        (self.tmp/'attested.sha256').write_text(p.subjects(self.c))
        self.incident()
        self.assertEqual(self.attests, [])

    def test_an_outage_is_not_an_incident(self):
        def outage(m, c, keep=None):
            raise p.Unsure('Could not download')
        with self.assertRaises(p.Unsure):
            self.run_publish(outage)
        self.assertEqual((self.hub.writes, self.hub.deleted), ([], []))

    def test_nothing_attested_and_nothing_published_stops(self):
        self.hub.releases.clear()
        self.hub.tags.clear()
        with self.assertRaisesRegex(SystemExit, 'stage attested nothing'):
            self.run_publish()
        self.assertEqual((self.hub.writes, self.hub.deleted, self.attests), ([], [], []))

    def test_the_attested_files_must_be_this_pair(self):
        self.hub.releases.clear()
        self.hub.tags.clear()
        (self.tmp/'attested.sha256').write_text(p.subjects(self.c).replace(self.c['files'][SOURCE][1], 'b'*64))
        with self.assertRaisesRegex(SystemExit, 'The attested files differ'):
            self.run_publish()
        self.assertEqual((self.hub.writes, self.hub.deleted, self.attests), ([], [], []))
        del self.env['SUBJECTS']
        with self.assertRaisesRegex(SystemExit, 'No SUBJECTS'):
            self.run_publish()


class Workflow(unittest.TestCase):
    def jobs(self):
        body = WORKFLOW.split('\njobs:\n', 1)[1]
        parts = re.split(r'^  ([a-z-]+):\n', body, flags=re.M)[1:]
        return dict(zip(parts[::2], parts[1::2]))

    def test_trigger(self):
        head = WORKFLOW.split('\njobs:\n', 1)[0]
        self.assertIn('on:\n  workflow_run:\n    workflows: [Verify v64 release inputs]\n'
                      '    types: [completed]\n    branches: [main]\n  workflow_dispatch:\n\npermissions: {}\n', head)
        self.assertNotIn('inputs:', head)
        checks = (Path(__file__).resolve().parents[2]/p.CHECKS).read_text()
        self.assertTrue(checks.startswith('name: Verify v64 release inputs\n'))
        plan = self.jobs()['plan']
        for condition in ("github.repository_id == '1503704731'", "github.ref == 'refs/heads/main'",
                          "github.event.workflow_run.event == 'push'",
                          "github.event.workflow_run.conclusion == 'success'",
                          'github.event.workflow_run.head_sha == github.sha',
                          'github.event.workflow_run.head_repository.full_name == github.repository'):
            self.assertIn(condition, plan)

    def test_only_real_release_runs_share_a_group(self):
        """A completed checks run that is not a release must never cancel a waiting release run."""
        head = WORKFLOW.split('\njobs:\n', 1)[0]
        self.assertNotIn('\nconcurrency:', head)
        jobs = self.jobs()
        for name in ('plan', 'build'):
            self.assertNotIn('concurrency:', jobs[name])
        self.assertEqual(WORKFLOW.count('concurrency:'), 1)
        self.assertIn('    concurrency:\n      group: release-publish\n      cancel-in-progress: false\n',
                      jobs['publish'])

    def test_least_privilege(self):
        jobs = self.jobs()
        self.assertEqual(list(jobs), ['plan', 'build', 'publish'])
        self.assertNotIn('environment:', WORKFLOW)
        self.assertIn('    permissions:\n      contents: read\n      actions: read\n', jobs['plan'])
        self.assertIn('    permissions:\n      contents: read\n    outputs:', jobs['build'])
        # The build job runs course code. It must not be able to mint attestations or write.
        for word in ('token', 'write', 'id-token', 'attestations', 'attest-build-provenance'):
            self.assertNotIn(word, jobs['build'])
            self.assertNotIn(word, jobs['plan'].replace('GH_TOKEN: ${{ github.token }}', ''))
        self.assertIn('    permissions:\n      contents: write\n      actions: read\n'
                      '      id-token: write\n      attestations: write\n    steps:', jobs['publish'])
        self.assertEqual(WORKFLOW.count('write'), 3)
        self.assertEqual(WORKFLOW.count('id-token'), 1)
        self.assertIn('retention-days: 1', jobs['build'])
        runs = re.findall(r'^\s+(?:- )?run: (.*)$', jobs['publish'], re.M)
        self.assertEqual(runs, ['python3 -B platform/release/pipeline.py stage',
                                'python3 -B platform/release/pipeline.py publish'])
        self.assertNotIn('needs.build.outputs.candidate', jobs['publish'].split('env:')[0])
        condition = re.sub(r'\s+', ' ', jobs['publish'].split('runs-on:')[0])
        self.assertIn("if: >- !cancelled() && needs.plan.result == 'success' && "
                      "(needs.plan.outputs.action == 'verify' || "
                      "(needs.plan.outputs.action == 'build' && needs.build.result == 'success'))", condition)

    def test_attestation_step(self):
        """Attest only built files, after the checks and before the step that publishes."""
        steps = re.split(r'\n      - ', self.jobs()['publish'])
        names = [next((line for line in step.splitlines() if 'run:' in line or 'uses:' in line), '')
                 for step in steps]
        attest = [i for i, step in enumerate(steps) if 'attest-build-provenance' in step]
        stage = [i for i, name in enumerate(names) if name.endswith('pipeline.py stage')]
        publish = [i for i, name in enumerate(names) if name.endswith('pipeline.py publish')]
        self.assertEqual((len(attest), len(stage), len(publish)), (1, 1, 1))
        self.assertTrue(stage[0] < attest[0] < publish[0])
        step = steps[attest[0]]
        self.assertIn("if: needs.plan.outputs.action == 'build' && steps.stage.outputs.attest == 'true'\n", step)
        self.assertIn('id: stage\n', steps[stage[0]])
        self.assertRegex(step, r'uses: actions/attest-build-provenance@[0-9a-f]{40} # v\d+\.\d+\.\d+\n')
        self.assertIn('subject-checksums: ${{ runner.temp }}/subjects.sha256', step)
        self.assertNotIn('subject-path', step)
        for i in (stage[0], publish[0]):
            self.assertIn('SUBJECTS: ${{ runner.temp }}/subjects.sha256', steps[i])
            self.assertIn('ACTION: ${{ needs.plan.outputs.action }}', steps[i])
            self.assertIn('CANDIDATE: ${{ needs.build.outputs.candidate }}', steps[i])

    def test_build_checks_the_course_first(self):
        steps = re.split(r'\n      - ', self.jobs()['build'])
        check = [i for i, step in enumerate(steps) if 'pipeline.py course' in step]
        harness = [i for i, step in enumerate(steps) if 'path: course/.work/shared' in step]
        capture = [i for i, step in enumerate(steps) if 'build.sh' in step]
        self.assertEqual((len(check), len(harness), len(capture)), (1, 1, 1))
        self.assertTrue(check[0] < harness[0] < capture[0])
        self.assertIn('HARNESS: ${{ needs.plan.outputs.harness }}', steps[check[0]])
        self.assertIn('REVISION: ${{ needs.plan.outputs.revision }}', steps[check[0]])
        self.assertIn('ref: ${{ needs.plan.outputs.harness }}', steps[harness[0]])
        self.assertIn('harness: ${{ steps.plan.outputs.harness }}', self.jobs()['plan'])

    def test_actions_pinned_and_no_interpolation_in_scripts(self):
        uses = re.findall(r'uses: (\S+)', WORKFLOW)
        self.assertTrue(uses)
        for action in uses:
            self.assertRegex(action, r'^actions/[a-z-]+@[0-9a-f]{40}$')
        for line in re.findall(r'^\s+(?:- )?run: .*$', WORKFLOW, re.M):
            self.assertNotIn('${{', line)
        self.assertEqual(WORKFLOW.count('persist-credentials: false'), WORKFLOW.count('actions/checkout@'))


if __name__ == '__main__':
    unittest.main()

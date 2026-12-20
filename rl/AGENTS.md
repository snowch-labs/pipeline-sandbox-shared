# Working in runtime-linux

This repository builds the browser Linux runtime, publishes each version
as a GitHub release and serves the hosted versions on Pages. The
[runtime release contract](https://github.com/snowch-labs/course-and-lab-shared/blob/main/docs/design/runtime-release-contract.md)
says what a release must contain and how it goes live and comes down.
The [licensing decisions](https://github.com/snowch-labs/course-and-lab-shared/blob/main/docs/licensing/decisions.md#runtime-releases)
say why. Both live on shared `main` and bind work here. This file only
points at them. If they disagree with it, they win.

## Rules

- Source is offered only as files on the release, linked beside each
  binary with size and SHA-256. Never delete or replace a release source
  file. The one exception is the owner's recorded decision in an
  incident, with a corrected, separately named file beside it
  ([Release source](https://github.com/snowch-labs/course-and-lab-shared/blob/main/docs/licensing/decisions.md#release-source)).
- Make no written offer
  ([Runtime releases](https://github.com/snowch-labs/course-and-lab-shared/blob/main/docs/licensing/decisions.md#runtime-releases)).
- Merging a reviewed change to `main` approves the release that
  `release/manifest.json` names and the Pages deploy of that commit,
  after its checks pass. A merge does not approve a deploy that removes
  source, which is a retirement, or one that brings back a suspended
  version. That needs the pull request that clears the suspension and
  records the incident steps. A deploy that only removes hosted versions
  never waits
  ([Protection and approval](https://github.com/snowch-labs/course-and-lab-shared/blob/main/docs/design/runtime-release-contract.md#protection-and-approval)).
- The attest step and the Pages deploy stay in this repository's own
  workflow files. Shared's reusable workflows, pinned by commit, only
  check ([Where the attest step lives](https://github.com/snowch-labs/course-and-lab-shared/blob/main/docs/design/runtime-release-contract.md#where-the-attest-step-lives)).
- No token crosses repositories. Read other repositories anonymously or
  with this repository's own default token. Give each job only the
  permissions in the contract's
  [Permissions](https://github.com/snowch-labs/course-and-lab-shared/blob/main/docs/design/runtime-release-contract.md#permissions)
  table. Pin every action by full commit SHA.
- This repository stays public. It is never made private, deleted or
  transferred, and has no custom Pages domain
  ([One operator](https://github.com/snowch-labs/course-and-lab-shared/blob/main/docs/design/runtime-release-contract.md#one-operator)).
- Private repository names and personal details never go in public
  text: files, commits, pull requests, issues or release notes.
- Each new binary or snapshot needs its own licensing review before
  release. Follow the
  [independent review procedure](https://github.com/snowch-labs/course-and-lab-shared/blob/main/docs/licence-compliance-and-remediation.md#independent-licensing-review).
  For a report or a failed check, follow the
  [incident procedure](https://github.com/snowch-labs/course-and-lab-shared/blob/main/docs/licence-compliance-and-remediation.md#respond-to-a-report-or-failed-check).
- Never commit binaries, disk images or third-party source. Never refresh
  a hash just to make a check pass.

## State files

| File | Idle form | Meaning |
| --- | --- | --- |
| `release/manifest.json` | `null` | The next release: `version`, `title`, `notes` and `expect.snapshot`, the reviewed snapshot's capture run, SHA-256 and size. |
| `release/hosted.json` | `{"hosted": []}` | The versions Pages must serve, at most two. |
| `release/suspended.json` | `{"suspended": []}` | Versions whose binary is suspended. Every deploy leaves them out. |
| `release/rights.json` | `{"withdrawn": {}}` | Versions withdrawn for a rights reason, each with a short notice for `status.json`. Only the owner's recorded decision in an incident sets one. Such a version is never hosted unless suspended. |

These files are policy, not state:

| File | Meaning |
| --- | --- |
| `release/site.json` | The runtime's address: the one setting every tool builds Pages and release addresses from. |
| `release/components.json` | Each component's served files, licences, notice files and source files, and the release's source files. |
| `release/licences.json` | Each licence identifier and its text in the version folder. |

## Checks

The required check is `preflight` in
[checks.yml](.github/workflows/checks.yml). Run the same checks before
you push, from the repository root, with Python 3:

```sh
set -eu
git diff --cached --check
python3 -B tools/checks/source_check.py
python3 -B -m unittest discover -s tools/checks
python3 -B -m unittest discover -s tools/base
python3 -B -m unittest discover -s tools/supplement
python3 -B -m unittest discover -s tools/release
node --test 'tools/release/*.test.cjs'
for file in tools/release/*.cjs; do node --check "$file"; done
node --test 'runtime/*.test.mjs' 'tools/capture/*.test.*'
for file in tools/capture/*.cjs; do node --check "$file"; done
python3 -B tools/checks/release_state.py
```

The Node checks need Node 24.

`tools/checks/source_check.py` and its test are copies of shared's
`platform/distribution` files at the commit in `checks.yml`. CI compares
them. Change them on shared first, then move the pin. The same holds for
the files listed in `tools/supplement/copies.txt` and
`tools/capture/copies.txt`, which CI compares with their sources at the
commits listed there.

## Base assembly

`tools/base/assemble.py` builds the runtime's base tree and base source
from the RC.4 offline bundle and the RC.7 paired source, checked against
the sizes and SHA-256 pinned in that file. `tools/supplement/build.sh`
rebuilds TinyCC and the session helper in Docker. Together they download
about 2 GB, so the unit tests use small fixtures instead. The
[Base assembly](.github/workflows/base-assembly.yml) workflow runs the
real downloads on a pull request that changes these tools, or by hand. It
is not a required check, and it uploads and publishes nothing. Never
change a pin to match a new download. A different download is a failure.

## Runtime modules and snapshot

`runtime/` holds the modules served beside the base files: the loader,
its session, compiler channel, ping and guest modules, and `runtime.mjs`,
which restores the snapshot or boots normally. `tools/capture/` adds them
to the base tree, captures the snapshot in headless Chrome on 127.0.0.1,
binds it to `https://snowch-labs.github.io/runtime-linux/<version>/` and
checks it. See its [README](tools/capture/README.md). The
[Snapshot capture](.github/workflows/capture.yml) workflow runs the real
thing on a pull request that changes these files, or by hand. It is not a
required check, and it uploads and publishes nothing. A snapshot is a new
binary. Never commit one, and never release one without its own
licensing review.

## Release files

`tools/release/make.py` turns a sealed tree into the release's files: the
version folder for Pages with the notices page, every source file,
`inventory.json`, `SHA256SUMS` and the offline archive. The reviewed
snapshot's SHA-256 and size are inputs. The tree must hold exactly that
snapshot. See its [README](tools/release/README.md). It writes only into
its output folder. Never change `components.json` or `licences.json` to
make a check pass. They record what the licensing review accepted.

## Release, Pages and the hosting check

Three workflows run the release. Each job has only the permissions in
the contract's table, and every action is pinned by commit.

- [Release](.github/workflows/release.yml) runs after `Checks` passes on
  a push to `main`. `pipeline.py plan` does nothing when the manifest is
  null. Otherwise it finds the capture run that `expect.snapshot` names.
  The run must be `capture.yml` on `main` and have passed, and no file
  that makes the snapshot may have changed since. Its artifact `snapshot`
  must hold the reviewed `prepared.gz`. The build assembles the base,
  rebuilds the supplement, seals that snapshot into the tree with
  `seal.cjs` without capturing again, and runs `make.py`. The publish job
  attests every file, publishes them together as a prerelease and checks
  every anonymous download. On a definite failure it removes only the
  offline archive. Source files stay.
- [Pages](.github/workflows/pages.yml) runs after `Release` passes.
  `hosting.py` deploys every version that `hosted.json` lists and
  `suspended.json` does not, from its own release, after checking every
  source file. It writes `status.json` and `index.html` at the root, then
  checks the decoded bytes of every row for up to 15 minutes. Run it by
  hand with versions to take down for a removal-only deploy.
- [Hosting check](.github/workflows/weekly.yml) runs weekly, and hourly
  while its issue is open. A definite failure of a hosted version, or 24
  hours of transient failures, starts a removal-only deploy.
  `watch.py` opens, updates and closes the issue.

Record a removal-only suspension in `suspended.json` by pull request.
Only that pull request, or one that clears it, changes what a normal
deploy serves for that version.

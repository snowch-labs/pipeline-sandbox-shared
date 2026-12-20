# Release pipeline

Merging a reviewed pull request to `main` is the only human step in a
release. After the merge, [the release workflow](../../.github/workflows/release.yml)
builds the pair, checks it, publishes it and checks the public downloads.
There are no environment approvals, workflow inputs or hand-copied values.

The owner chose this on 2026-12-19. Nobody sees the exact bytes of the
files before they become public.

## Cut a release

1. Add release notes under `notes/`. Start from [notes/example.md](notes/example.md).
2. Fill in [manifest.json](manifest.json). See
   [manifest.example.json](manifest.example.json) for the shape. The
   example is illustrative only. Its revision is a placeholder, so it
   cannot run as it is.
3. Open a pull request with both files. Finish review, including the
   independent licensing review that [AGENTS.md](../../AGENTS.md) requires,
   before you merge. The merge publishes.

`manifest.json` fields:

| Field | Meaning |
|---|---|
| `tag` | New tag `vX.Y.Z-rc.N`, such as `v0.1.0-rc.7`. ASCII digits only, no leading zeros, at most 64 characters. It must not exist yet. |
| `title` | Release title. |
| `notes` | Notes template, `notes/<name>.md`. |
| `course.repository` | Course repository, `snowch-labs/<name>`. |
| `course.revision` | Full course commit to build. It must be on the course's `main`. |
| `assets.source`, `assets.offline` | Names of the two release files. |
| `expect` | Optional. `source_sha256`, `fixed_inventory_sha256` and `profile_sha256` pins. The build job and the publish job both check them. A pair that differs fails. |

Three places check the tag, each for its own reason:

- Shared's plan refuses any tag that is not `vX.Y.Z-rc.N` with ASCII
  digits and no leading zeros. This is C Foundry's version rule, so the
  two sides agree. It fails before the build.
- C Foundry's `release.py` accepts any version tag under that rule, up to
  64 characters, and uses it to order releases.
- The C Foundry course build, from snowch-labs/pipeline-sandbox-course#7 on, names the
  release on its pages. It accepts only `v0.1.0-rc.N` with N from 7 to
  9999, for `snowch-labs/pipeline-sandbox-course`. Any other tag fails the build job,
  after the plan and before anything is attested. Shared's plan does not
  check this rule.

`null` means there is nothing to release. After a release, set it back to
`null` in a later pull request. Until then every push to `main` downloads and
checks the published release again. A failed re-check fails the run and
changes nothing. Only a definite failure in the run that publishes withdraws
the bundle. See "Re-runs and recovery".

The notes may use these placeholders: `{{tag}}`, `{{title}}`, `{{revision}}`
(the shared commit), `{{course}}`, `{{course_repository}}`,
`{{inventory_sha256}}`, and `{{source_name}}`, `{{source_url}}`,
`{{source_size}}`, `{{source_sha256}}` with the same four for `offline`.
Any other `{{...}}` fails. The rendered notes must contain
"Use trusted code only", "Keep secrets and sensitive work out of it.",
both file digests and the inventory digest.

## What happens after the merge

The push to `main` runs "Verify v64 release inputs". When that run passes,
it starts "Release from manifest" for the same commit. You can also start
it by hand from `main`. It takes no inputs.

A run started this way uses the head of `main` when it starts, not
always the commit that was checked. After two pushes seconds apart, the
run for the first push can carry the second commit. Its plan job is then
skipped, because the checked commit is not the one it would run. The run
for the second push does the release. This was seen on GitHub in a
sandbox.

1. **plan** (`contents: read`, `actions: read`) checks the gates below and
   decides what to do: nothing, build, or verify. A `null` manifest ends the
   run here and it passes. If the tag already has a published release, the
   run only verifies it. Before a build it also checks what C Foundry would
   refuse about the course: the home page rule in the contract below, and
   that the shared revision the course pins as `REV` in its `build.py` is
   on shared `main`. A build takes about 75 minutes, so these fail early.
2. **build** (`contents: read`) checks out this commit as the shared
   runtime and the course at `course.revision`. Before it runs any course
   code, it checks that `site/` at the course revision matches the course's
   `course.sha256` exactly, and that `build.py` pins the `REV` the plan
   checked. Then it checks out that shared revision and runs
   [build.sh](build.sh), which is the reviewed RC.6 `capture.sh` with
   values from the manifest. It does not check the course's `pages.sha256`,
   which only approves manual deployments there. `build.sh` sets `SHARED`
   to this commit's checkout. The course build reads the tag and
   `assets.source` from `platform/release/manifest.json` there to name the
   release on its pages. The job's token can only read this repository
   (`contents: read`). No step passes it to the course build, but code on
   the runner may still reach it, for example in the runner's memory, so
   treat it as visible to course code. The job has no `id-token: write`,
   so nothing in it can request an attestation. It checks the pair against
   the contract below, records the sizes and digests and uploads the pair
   as a workflow artifact kept for one day.
3. **publish** (`contents: write`, `actions: read`, `id-token: write`,
   `attestations: write`) runs [pipeline.py](pipeline.py) and GitHub's
   attestation action. It never runs anything from the build. It has three
   steps.
   - **stage** checks everything and changes nothing. If a published
     release for the tag exists now, it names nothing to attest and leaves
     that release to the publish step (see "Re-runs and recovery").
     Otherwise it checks the gates again, and fails if the tag exists
     without a published release. It checks the artifact holds only `source.tar`, `offline.tar` and
     `SHA256SUMS`, and that they match what the build recorded. It checks
     every rule of the contract below that the pair can break, including
     that shared Pages serves the shared source row. It recomputes the
     fixed inventory and profile digests from the bundle, as
     [build.sh](build.sh) does, and checks any pins. It renders the notes.
     Last, it writes the two file names and digests for the next step.
   - **attest** runs `actions/attest-build-provenance` on exactly those two
     digests, before anything is public. It runs only when stage named
     them.
   - **publish** repeats the checks of stage, the shared Pages check
     included. It then runs C Foundry's
     attestation check on both files. It creates a draft, uploads both
     files and checks GitHub's sizes and digests. It checks again that no
     one else has published or tagged the release. Then it publishes both
     files in one change as a prerelease that is not marked latest. Last,
     it downloads both files without credentials and compares every byte.

   When the plan chose to verify, stage and attest do nothing. Publish
   checks the release again, downloads both files and runs the attestation
   check on them. It also checks that the notes are exactly what publish
   renders for those files, from the notes template at the tagged commit.
   It changes nothing.

Only publish jobs share a concurrency group, so two runs never publish at
once. Every completed checks run starts this workflow, and a waiting run in
a group is cancelled by the next one. A workflow-level group would let an
unrelated checks run cancel a waiting release.

The artifact is acceptable because publication follows within minutes and
the bundle carries its complete source. While it exists, anyone signed in
to GitHub can download it from the run page.

Gates checked in code before anything changes:

- repository ID `1503704731`, ref `refs/heads/main`, and the ref is
  protected. If no branch protection or ruleset covers `main`, every run
  fails at plan, even with a `null` manifest;
- the workflow is `.github/workflows/release.yml` on `refs/heads/main`;
- the event is `workflow_run` or `workflow_dispatch`;
- the commit is the checkout and is on `main`. To build, it must be the
  current head of `main`. Verifying does not need that, so a release can
  be verified after `main` moves;
- the latest `release-checks` push run for that commit passed. If that
  run is in progress again, for example after a re-run, the run stops
  and says so;
- the course revision is on the course's `main`. The GitHub compare API
  for `<revision>...main` must say `ahead` or `identical`;
- the tag does not exist yet, unless it already has a published release.
  Then the run only verifies it.

The tag and the shared runtime are the commit that carries the manifest.

## Re-runs and recovery

A run never touches another release, and never moves or reuses a published tag.

- If `main` moves before the publish job starts, the run fails without
  changing anything. The run for the new head of `main` does the release.
- A draft for the tag whose notes start with
  "Do not publish. Release pipeline draft" is left from a failed attempt.
  The next attempt deletes it. Any other draft for the tag stops the run.
  Remove it by hand.
- If the plan found a published release for the tag, the run only checks
  it again. It checks the metadata and both digests, downloads both files
  and runs the attestation check on them. The notes must be exactly what
  publish renders for those files from the notes template at the tagged
  commit, warnings included. A release not created by
  `github-actions[bot]` fails. So does a release whose files lack this
  workflow's attestation for the tagged commit.
- Re-running the checks run while a release run for the same commit
  builds does not give two releases. GitHub keeps the checks run's id and
  puts it back in progress. The release run that is building then fails
  at stage, before it attests anything. It says "The release-checks run
  for this commit is running again". When the re-run passes, it starts a
  new release run, and that run publishes. This was seen on GitHub in a
  sandbox.
- A second run for the same commit can still build while the first one
  publishes, for example a run started by hand. Publish jobs run one at a
  time, so the second run finds the release published before its publish
  job starts. It attests nothing and runs the same check on that release.
  If the release passes, the run passes with a notice and changes
  nothing. Its own pair is never published.
- If that check cannot confirm the attestation, the run fails and says
  so, without the incident message. `gh` fails the same way when the
  attestation service is slow as when there is no attestation. Re-run
  later. If it fails again, treat it as an incident.
- Any other published release for the tag is an incident. That covers a
  release for another commit, one that fails another check, and one that
  appears while this run attests its own pair. The run fails, changes
  nothing and says "Find out who did it".
- A tag without a published release stops the run. Check where it came from.
- While `manifest.json` names a release that is not published yet, every
  merge to `main` starts a new build of about 75 minutes. The older run
  then stops with "main has moved on", because only the head of `main`
  may build. If merges come faster than a build, the release never
  publishes. Hold other merges until the release is published. The run
  for the last merge then publishes it.
- Downloads are retried for about seven minutes. So are a status other
  than 200 and a redirect to a host that `publish.py` does not trust,
  such as a new GitHub download host. Only a complete download with
  status 200 and the wrong bytes fails at once.
- After publication, reads of the release and the tag are retried about
  once every ten seconds for a minute. Read errors and a release that
  still reads as a draft are retried.
- If a definite check fails after publication, the run deletes the bundle,
  keeps the source and fails. Definite means a check got a wrong answer:
  wrong metadata, wrong tag, wrong digests or wrong public bytes. Later
  runs then fail with "published but incomplete". A published tag is never
  reused, so the fix is a new tag in a new pull request.
- Anything else after publication deletes nothing. That covers no answer
  from GitHub within that minute, downloads that fail for seven minutes,
  cancellation and unexpected errors. Both files were published in one
  change, so a public bundle has its source beside it, and the attestation
  was made before publication. Re-run the workflow. The re-run checks the
  release again. If that check fails, withdraw the bundle by hand.
- If the publish job is killed between publishing and the last check,
  for example by a runner loss or the job timeout, the same applies.
- Cancelling a run does not reliably stop a publication that is under
  way. In the sandbox, a cancelled run still published. After you cancel
  a run, check the releases page. If the release is there, re-run to
  verify it.

To re-run a failed run, use "Re-run failed jobs" within one day, while
the build artifact exists. Plan and build keep their results and only
the publish job runs again, with the same pair:

- If the release is published by then, stage attests nothing and publish
  only checks the release.
- If it is not, stage names the same two files, the attestation step
  attests the same pair again, and publish carries on. No second pair is
  built.

"Re-run all jobs" runs the plan again. If the release is published, the
plan only verifies it, which is also safe. If it is not, the build runs
again and its new pair is attested as well. Two attested pairs then exist
for one commit (see "Proof of origin"), so avoid it while "Re-run failed
jobs" is possible.

After one day the artifact is gone and "Re-run failed jobs" fails at the
download. Start the workflow by hand on `main` instead. If the release is
published, the plan only verifies it, even after `main` has moved. If it
is not published, the run builds a new pair from the head of `main`. That
cannot be avoided once the artifact is gone.

## What no person checks any more

- the exact bytes, sizes and digests of both files;
- the inventory, the guest snapshot and the rendered notes;
- the fixed inventory and the profile, unless the manifest pins them;
- the public downloads.

Review of the manifest, the notes template, the course revision and the
code is the whole human check. It happens before the merge.

## How `main` is protected

Merging is now the approval, so this matters. Ruleset 29595369
"Protect main", read on 2026-12-19, is active on the default branch only.

- It requires a pull request, with zero approving reviews. Review threads
  must be resolved.
- It requires the `preflight` check from GitHub Actions, on an up-to-date
  branch.
- It blocks force pushes, deletion and creation of the branch, and
  requires linear history.
- It has no bypass actors. There is no classic branch protection.

Weak points:

- With zero approvals, anyone with write access can merge their own pull
  request and so publish a release.
- Only `preflight` is required. The release tests in `rc6-local-tests` do
  not block a merge, but a failure blocks the release.
- No ruleset covers tags. Anyone with write access can create, move or
  delete a tag, including a release tag. The pipeline checks the tag
  only when it runs.
- Repository admins can change or turn off the ruleset.
- Anyone with write access can start the workflow by hand. It can only
  release what `main` already says.

## Contract with C Foundry

This list is the contract. C Foundry's `release.py` deploys a release only
if every rule holds. Shared checks each rule before it attests the files,
so it does not burn a tag on a pair C Foundry refuses. The words in
brackets say which shared job checks the rule. The build job's seal step
also runs the pair checks of stage: rules 7 to 11 and 13, the bundle
layout and any pins. It does not run rule 12, the Pages check in rule 14
or the notes. Stage and publish run all of them.

The release:

1. It is a published prerelease, not a draft, with tag `T` and exactly two
   files, named as in `manifest.json` `assets.source` and `assets.offline`
   (`c-foundry-source.tar` and `c-foundry-offline.tar` for C Foundry). Each
   file is at most 3 GiB. The `digest` field of each asset in the GitHub
   API is its pin. (stage, publish)
2. `T` is at most 64 characters and has the form `vX.Y.Z-rc.N`. Each
   number is ASCII digits with no leading zero, as C Foundry's version
   rule requires. Shared refuses any other tag at plan. `T` points at a
   commit `S` on shared `main`. At `S`, `platform/release/manifest.json`
   is at most 100,000 bytes and has `tag` equal to `T`. Its
   `course.repository` and `course.revision` name the course commit.
   C Foundry reads it at
   `https://raw.githubusercontent.com/snowch-labs/pipeline-sandbox-shared/<S>/platform/release/manifest.json`,
   never through the tag. (plan, publish)
3. Both files carry this workflow's attestation for `S`. The command is
   below. (publish, before anything is public)

The course, at `course.revision`:

4. The revision is on the course's `main`. (plan)
5. `site/index.html` is at most 1 MiB, and small enough for the GitHub
   contents API to return it. It contains "Use trusted code
   only" and "Keep secrets out of the guest" as static text, and a link
   `href="linux/site/index.html"`. Text and links inside `script`, `style`
   or `template`, or inside an element marked `hidden`, do not count.
   Shared's check is strict: each sentence must sit in one run of text.
   (plan)
6. `site/` matches `course.sha256` exactly: the same regular files with the
   same digests. (build, before any course code runs)

The pair:

7. `offline.tar` and `source.tar` are plain tar files. The bundle holds
   `source.tar`, equal to the standalone source, and `SHA256SUMS`, both as
   regular files. (stage)
8. Each `SHA256SUMS` row is `<sha256>  <path>`, and no path repeats. Each
   path is in safe normal form: relative, with no `..`, `.` or empty part
   and no trailing slash. (stage)
9. Exactly one row is outside `<course>/`, and it is under
   `course-and-lab-shared/`. `source.tar` holds that path as a regular
   file with that digest. (stage)
10. Every `<course>/<path>` row exists as a regular file with the listed
    digest. C Foundry looks for `web/<course>/<path>` in the bundle first.
    Only if that is absent does it look for `<course>/<path>` in
    `source.tar`. A symlink is refused even when the other archive has a
    regular copy. No listed path is also the folder of another. (stage)
11. `SHA256SUMS` lists these rows. Rule 10 then requires each one with
    its digest, and C Foundry deploys each one. A file that is in the
    bundle but not listed does not count.
    - `<course>/linux/site/index.html`, the guest notices page;
    - `<course>/linux/release.mjs`, the module that names the release;
    - `<course>/review/index.html`, the added notices;
    - `<course>/review/source-supplement.tar`, the source supplement,
      which only `source.tar` carries;
    - `<course>/review/GPL-2.txt`, `<course>/review/LGPL-2.txt` and
      `<course>/review/LGPL-2.1.txt`, the licence texts.

    `<course>/linux/site/index.html` contains
    `https://github.com/snowch-labs/pipeline-sandbox-shared/releases/download/<T>/<assets.source>`.
    (stage)
12. Every file in `course.sha256` is listed as `<course>/<path>` with the
    same digest. Other `<course>/` rows are allowed only under `linux/` or
    `review/`. No row is `<course>/release.json`. (stage)
13. The listed course files add up to less than 1 GiB. Shared keeps 64 KiB
    spare for the `release.json` that C Foundry adds. (stage)

Shared Pages:

14. `https://snowch-labs.github.io/<path>`, for the shared row's path,
    answers 200 without a redirect and serves exactly that row's bytes.
    Stage checks this before attesting. Publish checks it again before
    it creates the draft. C Foundry checks it at every deployment. Do
    not move or change the file while a release that lists it is live.

Shared's own verify also requires the author `github-actions[bot]`, the
title, and notes exactly as publish renders them for the two files. The
notes keep the trusted-code and secrets warnings. C Foundry does not
check those.
C Foundry also has its own rules for which release to deploy, such as
`release.pin`. It never moves back to an older release on its own.

### Proof of origin

With `S` the commit that tag `T` points at, this must pass for each file:

```sh
gh attestation verify <file> --repo snowch-labs/pipeline-sandbox-shared \
  --cert-identity https://github.com/snowch-labs/pipeline-sandbox-shared/.github/workflows/release.yml@refs/heads/main \
  --source-ref refs/heads/main --source-digest <S> --deny-self-hosted-runners
```

`--cert-identity` must match the certificate exactly: this workflow file,
run from `refs/heads/main`. `--signer-workflow` would also accept another
workflow on `main` whose path starts with `release.yml`. `gh` refuses the
two flags together.

Any workflow with `id-token: write` and `attestations: write` can create an
attestation in this repository, including one that a writer pushes on a
branch. Only the identity tells them apart. In `release.yml` only the
publish job has those permissions. It attests the two files it is about to
publish, before they are public, and only when this run built them. It runs
on a GitHub-hosted runner for a commit on `main`, so the attestation names
`refs/heads/main` and the commit the tag points at. Any workflow with
`contents: write` can create a release as `github-actions[bot]`, so the
author alone proves nothing.

The attestation ties the bytes of a file to a run of `release.yml` on
`main` at `S`. It does not tie them to a release. A writer can publish
attested files by hand, for example from a run that died after attesting.
C Foundry deploys such a release if every rule holds. Shared's verify
refuses it unless its author is `github-actions[bot]`. Either way, only
bytes this pipeline built from a commit on `main` can ever be deployed.

A residual remains. If a run dies after attesting and a later run builds
again, two attested pairs exist for one commit. Either can be published
as `T`. A run that fails after attesting publishes nothing by itself.
"Re-run failed jobs" reuses the attested pair, so it avoids a second pair
while the artifact exists. See "Re-runs and recovery".

Each publishing run writes the tag, inventory, both sizes and digests,
the shared commit, the course revision and the attestation command to its
run summary.

## Limits

No real release has run through the pipeline yet. On 2026-12-19 a
sandbox copy at 406c5c0 ran on GitHub with a small synthetic bundle in
place of the guest build. The attestation step, `gh attestation verify
--cert-identity`, publication, the anonymous downloads and the Pages
check passed there. The real build, the real pins and "Re-run failed
jobs" have not run on GitHub. The advice above assumes that a re-run of
failed jobs keeps the build job's outputs and artifact. That has not
been checked on GitHub. RC.6 continues on its own workflows and files.

The fixed inventory and profile digests computed in Python match the RC.6
pins in `platform/rc6-build/capture.sh` for the published RC.6 bundle.

The RC.6 course build rewrites `index.html` and
`chapters/first-program/lesson.mjs`. The published RC.6 bundle does not
match `course.sha256` at C Foundry `886723c`, so the publish job would
refuse it. A course revision passes only if its `course.sha256` lists the
files as the build ships them.

# Differences from the code under test

Code under test: `snowch-labs/course-and-lab-shared` at `a4001f5` (the
first test, on 2026-12-19, used `406c5c0`; re-synced on 2026-12-20):
`.github/workflows/release.yml`, `.github/workflows/release-checks.yml` and
`platform/release/`, with the modules `pipeline.py` imports. The course side is
in `snowch-labs/pipeline-sandbox-course`, which has its own SANDBOX.md.

## Substitutions in every copied file

| Original | Sandbox |
|---|---|
| `snowch-labs/course-and-lab-shared` | `snowch-labs/pipeline-sandbox-shared` |
| `snowch-labs/c-foundry` | `snowch-labs/pipeline-sandbox-course` |
| repository ID `1497718558` | `1503704731` |
| Pages path `/course-and-lab-shared/`, mirror prefix `course-and-lab-shared/` | `/pipeline-sandbox-shared/`, `pipeline-sandbox-shared/` |
| Pages path `/c-foundry/` | `/pipeline-sandbox-course/` |

The certificate identity follows from the repository name:
`https://github.com/snowch-labs/pipeline-sandbox-shared/.github/workflows/release.yml@refs/heads/main`.

## Files copied with only those substitutions

- `.github/workflows/release.yml`
- `platform/release/pipeline.py`, `README.md`, `manifest.example.json`, `notes/example.md`
- `platform/source-release/publish.py`, `recovery.py`
- `platform/distribution/ci/gate.py`, `platform/distribution/source_check.py`
- `LICENSE` (copied unchanged)

## Deviations

1. `platform/release/build.sh` is a synthetic stand-in. The real script runs
   the 75-minute RC.6 capture (npm, Debian sources, Docker, GCC, Chromium,
   `build.py live`, `assemble.sh`). The sandbox script keeps the real
   revision checks, the fixed-inventory computation, the Node profile check,
   the `EXPECT_SOURCE` check and the final copy of `SHA256SUMS` line for line.
   It replaces the capture and `assemble.sh` with the course sandbox's
   `experiments/synthetic/build_pair.py`, which writes a pair of a few
   kilobytes with the layout the contract requires. Every replaced line is
   marked `SANDBOX` in the file. Reason: no GPL or third-party binaries, and
   minutes instead of 75 minutes per build.
2. `.github/workflows/release-checks.yml` keeps only the name
   ("Verify v64 release inputs", which release.yml's `workflow_run` trigger
   names), the triggers, a `rc6-local-tests` job that runs the release unit
   tests and `bash -n build.sh`, and a `preflight` job. All other jobs
   (production, fast, the RC.4 and RC.6 gates, Pages staging, reproduce,
   rc6-capture) are dropped. The `workflow_dispatch` capture inputs are
   dropped with rc6-capture. Reason: they test or build the real runtime.
3. Shared Pages is served by a separate `.github/workflows/pages.yml` from
   `pages/`, not by the `pages` job of release-checks.yml with
   `vars.PAGES_ENABLED`. Reason: a Pages failure would turn the checks run red
   and so stop release.yml. `pages/linux/complete-corresponding-source.tar.gz`
   is a synthetic 131-byte gzip that the synthetic build ships as the shared
   source row. Contract rule 14 checks it at
   `https://snowch-labs.github.io/pipeline-sandbox-shared/linux/complete-corresponding-source.tar.gz`.
4. `platform/source-release/NOTICE.md` is a short placeholder. `publish.py`
   reads it at import. The release pipeline never uses it. The original text
   describes an unrelated source correction.
5. `platform/release/test_pipeline.py` has a broad rename (`c-foundry` and
   `course-and-lab-shared` everywhere) and one test-only edit: in
   `test_refuses_what_the_course_refuses` the "other prefix" case replaces
   `b'  pipeline-'` instead of `b'  course-'`, because the sandbox mirror
   prefix does not start with `course-`. All 132 tests pass at `a4001f5`.
6. `.github/workflows/sandbox-probe.yml` is new and sandbox only. It logs what
   a `workflow_run`-triggered run reports (context, environment and OIDC
   claims) and the real stderr of `gh attestation verify` for failing cases.
   Its `attest` job attests a probe file under its own identity
   (`sandbox-probe.yml`), never under release.yml's. Like any branch
   workflow, it shows that other workflows in the repository can create
   attestations, which only the certificate identity tells apart.
7. Main is pushed to directly. The real repository requires a pull request.
   The owner added a minimal ruleset "Protect main" (restrict deletions, block
   force pushes, no pull request) only so that `GITHUB_REF_PROTECTED` is true.
   Before it existed, every release run failed at once with
   "Unexpected GITHUB_REF_PROTECTED", even for a null manifest.
8. Attack branches, never merged to main: `attack` holds a branch copy of
   `.github/workflows/release.yml` replaced by `attack/act.py` and a
   workflow that publishes, swaps, deletes and recreates releases with the
   repository token (identity `release.yml@refs/heads/attack`), plus copies of
   released files under `attack/files/`. `attack-copy` holds main's
   release.yml with the plan job's `if` removed. Both run only by hand.
   On 2026-12-20 `act.py` gained a `body` mode that replaces a release's
   notes. The sandbox's session cannot edit releases through the API itself.
9. Two commits on main, `4c86c4c` and its revert `06d26cb`, were a throwaway
   test of a run that dies after attesting and uploading: `4c86c4c` set
   `SANDBOX_DIE_AFTER_UPLOAD` in release.yml's publish step and made
   `pipeline.py publish` exit after the uploads. `06d26cb` restores both
   files byte for byte. The second test repeated this with `293e91c` (die
   only when `github.run_attempt` is 1, to test "Re-run failed jobs") and
   its revert `09ebf54`.
11. Second test only: commits `78204d8` (manifest rc.15) and `5584c19`
   (manifest rc.16) were pushed with `[skip ci]`, so that no release run
   started for them. The attack branch published rc.15 (no attestation) and
   rc.16 (only an attestation with predicate type
   `https://example.com/sandbox-not-provenance/v1`) at those commits, then
   deleted both releases and tags. The genuine rc.15 and rc.16 were then
   released from later commits. Commit `9ddbe7f` (manifest rc.18) was
   pushed the same way. The attack branch published rc.18 with the notes
   exactly as shared would render them and no attestation, `cd1c033` let
   the release run verify it, and the attack branch deleted it and its
   tag.
10. `manifest.json` names `snowch-labs/pipeline-sandbox-course` and asset
   names `pipeline-sandbox-course-source.tar` and
   `pipeline-sandbox-course-offline.tar`, and uses `notes/example.md` with
   the substitutions above.

## Not exercised

- The real build (`build.sh` with Docker, GCC, Chromium, Debian inputs) and
  the fixed inventory and profile pins against real RC.6 values.
- The licensing review, the humanisation review and the other AGENTS.md
  process steps. The sandbox holds no third-party content.
- Pull-request merges and the real "Protect main" ruleset (required
  `preflight`, PR with zero approvals, linear history).

## State left behind

- Releases v0.1.0-rc.7 to rc.17 are synthetic test releases. rc.8 and rc.11
  were deleted and published again by the attack branch with their original
  files. rc.16's files carry two provenance attestations from release.yml
  on main (attempt 1 and the re-run of failed jobs). rc.16's notes were
  edited and restored byte for byte by the attack branch. The manifest is
  null.
- Branch-published rc.15, rc.16 and rc.18 releases and their tags were
  deleted. The tags v0.1.0-rc.18 and above are free.
- The attack branches stay for evidence. Delete them when they are no longer
  needed.

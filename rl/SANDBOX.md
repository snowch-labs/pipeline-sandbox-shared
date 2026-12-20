# runtime-linux release dry run

`rl/` is `snowch-labs/runtime-linux` at commit 126a0af (pull request 5),
unchanged except for this file and `rl/sandbox/`. It tests the release
tools and workflows up to, not including, publication. Nothing here makes
a tag, release, attestation, issue or Pages deploy. Remove `rl/` and the
`rl-*` workflows when done.

- `rl-capture.yml` stands in for runtime-linux's `capture.yml`: it uploads
  an artifact named `snapshot` with a synthetic `prepared.gz` and its report.
- `rl-dryrun.yml` runs `release.yml`'s plan, build and stage steps and
  `pages.yml`'s plan, build and check steps through `rl/sandbox/dryrun.py`.
  The build uses small fixtures with the downloaded snapshot bytes. The
  Pages check runs on a local server that gzips like Pages.
- `rl-realbuild.yml` runs the real assembly, supplement rebuild, one
  capture, the seal and `make.py` on one runner. It uploads nothing.

`dryrun.py` points the tools at this repository and skips the Checks
push-run lookup, because pushes here use `[skip ci]`.

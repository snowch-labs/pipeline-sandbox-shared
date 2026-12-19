# Pipeline sandbox: shared

This repository is a test sandbox for the release pipeline of
`snowch-labs/course-and-lab-shared`. Its content is synthetic. The releases it
publishes contain a few kilobytes of test files, not a runtime, a guest or any
third-party code.

- `platform/release/` holds a copy of the release pipeline with the repository
  names changed. `build.sh` is a synthetic stand-in for the real 75-minute build.
- `pages/` is served by GitHub Pages as the shared source mirror that the
  release contract (rule 14) needs.
- [SANDBOX.md](SANDBOX.md) lists every difference from the code under test.

The course side of the test lives in `snowch-labs/pipeline-sandbox-course`.

# SPIKE: TinyCC on every lesson

Sandbox only. A feasibility test for offering GCC and TinyCC on every C Foundry
lesson. The workflow `.github/workflows/spike-tcc-every-lesson.yml` rebuilds the
pinned TinyCC with runtime-linux's unchanged tools, captures the snapshot, then
boots the guest headless on 127.0.0.1 and builds every lesson program with both
compilers through the guest interface a page uses. Results are in the job log.
Nothing is uploaded or published.

- `extract.py` lists the lesson programs the way C Foundry's tests do.
- `gen.py` writes the generated programs (200 lines, 1,000 lines, 40 KB).
- `harness.cjs` runs the measurements.

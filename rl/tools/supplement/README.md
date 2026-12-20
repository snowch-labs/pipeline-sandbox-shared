# TinyCC and session helper supplement

RC.7 and RC.8 added two tools to the RC.4 guest: a TinyCC compiler and a
small session helper. Both link musl statically. This folder rebuilds
them from pinned inputs. It does not put them in a guest.
[tools/capture](../capture/README.md) does that when it captures the
snapshot.

## Where the files come from

`copies.txt` names the repository, commit and path of every copied file.
CI compares each copy with its source. Do not edit a copy here. Change it
at its source first, then move the pin.

- `rebuild.sh`, `repack.py`, `inputs.sha256` and `repacked.sha256` are
  C Foundry's `experiments/rc6/static/` files.
- `BUILD-LICENSE.txt` is C Foundry's MIT grant for its build scripts. It
  covers copies of `rebuild.sh` and `repack.py`, so it travels with them.
- `session.c` is shared's `platform/experiments/rc5-profile/session.c`,
  under shared's MIT licence.

These files are this repository's own:

- `build.sh` is ported from shared's `platform/release/build.sh`. It
  downloads the four inputs from Debian, checks each size and SHA-256,
  and runs `rebuild.sh` offline in the Debian image RC.7 was built with.
- `outputs.sha256` pins what the rebuild must produce. The `session` and
  `src/tcc` digests are the ones RC.7's capture checked, in shared's
  `platform/experiments/rc6/fixture.cjs` and C Foundry's
  `experiments/rc6/compiler.cjs`. The notice and licence digests are
  those of the RC.7 source supplement.

## Rebuild

On Linux with Docker and Python 3:

```sh
bash tools/supplement/build.sh "$PWD/.work/supplement"
```

The output folder must not exist. `build.sh` fails if an input or output
differs from its pin. `rebuild.sh` itself checks the inputs, applies
Debian's patches with zero fuzz, links both tools statically with musl,
and relinks `tcc.o` with `libtcc.a` to show that relinking gives the same
compiler.

## Licences

TinyCC is LGPL-2.1. musl is MIT. The session helper is MIT. The Debian
copyright file for TinyCC, musl's COPYRIGHT and the GPL-2, LGPL-2 and
LGPL-2.1 texts come out of the build and are pinned in `outputs.sha256`.
They must ship with any release that carries these tools. `repack.py`
leaves out one unused test, `tests/tests2/46_grep.c` and its expected
output. C Foundry's `experiments/rc6/static/README.md` explains why.

## Relink TinyCC

TinyCC is under the LGPL and is linked statically with musl, so each
release carries what you need to relink it with a changed library. The
release file `supplement-source.tar` holds the pinned inputs in
`supplement/inputs/`, with TinyCC as the repacked tar, and these scripts
in `supplement/scripts/`. `supplement-README.md` on the release is this
file.

1. Unpack `supplement-source.tar`. In the `supplement` folder, run the
   rebuild in the image `build.sh` names, or on Debian 13 with GCC 14:

   ```sh
   bash scripts/rebuild.sh "$PWD/inputs" "$PWD/out" "$PWD/scripts/session.c"
   ```

2. Change the library sources in `out/src`, then run `make libtcc.a`
   there.
3. Link the compiler again with the changed library:

   ```sh
   cd out/src
   ./cc-static -o tcc tcc.o libtcc.a -lm -lpthread -ldl -s
   ```

`rebuild.sh` runs step 3 with the unchanged library and checks that the
result is the same compiler. To use your compiler in the runtime, copy it
into the guest in place of `/tmp/tiny/tcc`. You may also reverse engineer
the combined work to debug your changes, as the LGPL allows.

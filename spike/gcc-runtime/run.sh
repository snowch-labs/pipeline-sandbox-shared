#!/usr/bin/env bash
# SANDBOX ONLY. Two checks for runtime-linux pull request #3, results to the
# job log only:
# 1. Rebuild the supplement tools from supplement-source.tar alone, by the
#    steps of the README it carries, and compare them with their pins.
# 2. Relink the shipped static tcc and session with a link map, in the
#    pinned image, to show which GCC and musl objects they contain.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
rl=$here/rl
w=$RUNNER_TEMP/w
mkdir -p "$w"
echo "::group::build.sh (repository route)"
bash "$rl/tools/supplement/build.sh" "$w/build"
echo "::endgroup::"
python3 -I -B "$rl/tools/supplement/source.py" "$w/build" "$w/source"
mkdir "$w/fromtar"
cd "$w/fromtar"
cp "$w/source/supplement-source.tar" .
echo "== README route, from the tar only"
# Step 1, as written.
mkdir work && tar -xf supplement-source.tar -C work && cd work/supplement
sha256sum --strict -c SHA256SUMS
# Step 2: the image is the one build.sh just built from the same two lines.
# Step 3, as written.
docker run --rm --network none --user "$(id -u):$(id -g)" -e HOME=/tmp \
  -v "$PWD:/w" -w /w runtime-linux-supplement bash -euc '
    bash scripts/rebuild.sh "$PWD/inputs" "$PWD/out" "$PWD/scripts/session.c"
    (cd out/src && LC_ALL=C SOURCE_DATE_EPOCH=0 make -C lib ../libtcc1.a)
    grep -v "  licences/" scripts/outputs.sha256 | (cd out && sha256sum --strict -c -)' 2>&1 | tail -25
echo "== README relink route: step 2 and 3 with the unchanged library"
docker run --rm --network none --user "$(id -u):$(id -g)" -e HOME=/tmp \
  -v "$PWD:/w" -w /w runtime-linux-supplement bash -euc '
    export PATH="$PWD/out/musl/bin:$PATH"
    cd out/src
    cp tcc /tmp/tcc.before
    make libtcc.a
    ./cc-static -o tcc tcc.o libtcc.a -lm -lpthread -ldl -s
    cmp tcc /tmp/tcc.before && echo "relinked tcc is the same compiler"
    make -C lib ../libtcc1.a && sha256sum ../libtcc1.a'
echo "== GCC and musl objects in the static tools"
docker run --rm --network none --user "$(id -u):$(id -g)" -e HOME=/tmp \
  -v "$PWD:/w" -w /w runtime-linux-supplement bash -euc '
    export PATH="$PWD/out/musl/bin:$PATH"
    dpkg-query -W -f="\${Package} \${Version}\n" gcc gcc-14 libgcc-14-dev cpp-14 libc6-dev binutils || true
    gcc --version | head -1
    echo "libgcc: $(gcc -print-libgcc-file-name)"
    echo "--- musl-gcc wrapper and specs"
    cat "$(command -v musl-gcc)"
    cat out/musl/lib/musl-gcc.specs
    m=/tmp/maps; mkdir $m
    # session, the same command rebuild.sh uses, plus a map and a trace.
    musl-gcc -static -Wall -Wextra -Werror -Os -s -Wl,--build-id=none scripts/session.c -o $m/session \
      -Wl,-Map=$m/session.map -Wl,--trace > $m/session.trace
    cmp $m/session out/session && echo "session: same bytes as the shipped helper"
    musl-gcc -static -Wall -Wextra -Werror -Os -Wl,--build-id=none scripts/session.c -o $m/session.full
    (cd out/src && ./cc-static -o $m/tcc tcc.o libtcc.a -lm -lpthread -ldl -s -Wl,-Map=$m/tcc.map -Wl,--trace > $m/tcc.trace)
    cmp $m/tcc out/src/tcc && echo "tcc: same bytes as the shipped compiler"
    (cd out/src && ./cc-static -o $m/tcc.full tcc.o libtcc.a -lm -lpthread -ldl)
    for t in session tcc; do
      echo "=== $t: link inputs (ld --trace)"
      cat $m/$t.trace
      echo "=== $t: archive members pulled in, from GCC"
      awk "/^Archive member included/{f=1;next} /^(Discarded input sections|Memory Configuration)/{f=0} f" $m/$t.map \
        | grep -A1 -E "libgcc(_eh)?\.a\(" || echo "(none from libgcc.a or libgcc_eh.a)"
      echo "=== $t: output sections from GCC files (size, file)"
      awk "/^Linker script and memory map/{f=1} f" $m/$t.map | grep -B1 -E "/usr/lib/gcc/" | head -120
      echo "=== $t: GCC startup symbols in the unstripped link"
      nm $m/$t.full | grep -E " (deregister_tm_clones|register_tm_clones|__do_global_dtors_aux|frame_dummy|__TMC_END__|__FRAME_END__|__do_global_ctors_aux|completed\.[0-9]+|__dso_handle)$" || true
      echo "=== $t: symbols from libgcc (names starting with __ and a libgcc pattern)"
      nm $m/$t.full | grep -E " T __(u?div|u?mod|mul|neg|ashl|ashr|lshr|popcount|clz|ctz|ffs|parity|bswap|fix|float|extend|trunc|add|sub|cmp|unord|eq|ne|ge|gt|le|lt|powi|mulx|divx|cpu_)" | head -40 || true
    done
    echo "--- GCC runtime library exception text in the image"
    for f in /usr/share/doc/libgcc-14-dev/copyright /usr/share/doc/gcc-14-base/copyright; do
      [ -f $f ] && { echo "## $f"; grep -n -i -E "runtime library exception|crtstuff|libgcc" $f | head -20; }
    done
    ls /usr/share/doc | grep -E "gcc|libgcc" | head'

#!/usr/bin/env bash
# SANDBOX ONLY. Round 2 for runtime-linux pull request #3, results to the
# job log only:
# 1. build.sh with its new link-map check (linkcheck.py).
# 2. linkcheck.py refuses a link that uses a libgcc member or glibc.
# 3. Where GCC 14.2.0-19's source is published, and its COPYING.RUNTIME.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
rl=$here/rl
w=$RUNNER_TEMP/w
mkdir -p "$w"
echo "::group::build.sh"
bash "$rl/tools/supplement/build.sh" "$w/build"
echo "::endgroup::"
echo "== linkcheck refuses other GCC code"
mkdir "$w/neg"
printf '%s\n' '#include <stdio.h>' 'int main(int c, char **v) { unsigned __int128 a = (unsigned __int128)c << 70; printf("%d\n", (int)(a / (unsigned __int128)(c + 7) % 9)); return 0; }' > "$w/neg/div.c"
docker run --rm --network none --user "$(id -u):$(id -g)" -e HOME=/tmp \
  -v "$w:$w" -v "$rl:$rl:ro" -w "$w/neg" runtime-linux-supplement bash -uc '
    export PATH="'"$w"'/build/tools/musl/bin:$PATH"
    g=$(dirname "$(gcc -print-libgcc-file-name)")
    musl-gcc -static -O2 div.c -o div -Wl,-Map=div.map
    echo "--- headers of a map"; grep -nE "^[A-Z]" div.map
    grep -E "libgcc(_eh)?\.a\(" div.map | head -3
    if python3 -I -B '"$rl"'/tools/supplement/linkcheck.py "$g" div.map; then echo "FAIL: accepted a libgcc member"; exit 1; else echo "ok: refused the libgcc member"; fi
    gcc -static -O2 div.c -o glibc -Wl,-Map=glibc.map
    if python3 -I -B '"$rl"'/tools/supplement/linkcheck.py "$g" glibc.map; then echo "FAIL: accepted glibc"; exit 1; else echo "ok: refused glibc"; fi
    musl-gcc -static -O2 -ffast-math div.c -o fm -Wl,-Map=fm.map
    grep LOAD fm.map | grep /usr/ || true
    python3 -I -B '"$rl"'/tools/supplement/linkcheck.py "$g" fm.map && echo "fast-math accepted" || echo "fast-math refused"'
echo "== GCC 14.2.0-19 source"
mkdir "$w/gcc" && cd "$w/gcc"
pool=https://deb.debian.org/debian/pool/main/g/gcc-14
curl -sSfL --retry 4 -o gcc-14_14.2.0-19.dsc "$pool/gcc-14_14.2.0-19.dsc"
echo "dsc: $(stat -c %s gcc-14_14.2.0-19.dsc) bytes, sha256 $(sha256sum gcc-14_14.2.0-19.dsc | cut -d' ' -f1)"
cat gcc-14_14.2.0-19.dsc
echo "--- snapshot.debian.org"
curl -sSfL --retry 4 "https://snapshot.debian.org/mr/package/gcc-14/14.2.0-19/srcfiles?fileinfo=1" | head -c 4000 || echo "(snapshot API failed)"
echo
curl -sS -o /dev/null -w "snapshot dsc %{http_code}\n" -L "https://snapshot.debian.org/package/gcc-14/14.2.0-19/" || true
awk '/^Checksums-Sha256:/{f=1;next} /^[A-Z]/{f=0} f' gcc-14_14.2.0-19.dsc | while read -r sum size name; do
  case "$name" in *orig*)
    curl -sSfL --retry 4 -o "$name" "$pool/$name"
    echo "$sum  $name" | sha256sum --strict -c -
    echo "$name: $size bytes"
    tar -tf "$name" | head -40
    ;;
  esac
done
orig=$(ls gcc-14_14.2.0.orig.tar.* | head -1)
inner=$(tar -tf "$orig" | grep -E '/gcc-14\.2\.0[^/]*\.tar\.[a-z]+$' | head -1 || true)
echo "inner: $inner"
mkdir x
if [ -n "$inner" ]; then
  tar -xf "$orig" -C x "$inner"
  sha256sum "x/$inner"; stat -c %s "x/$inner"
  tar -xf "x/$inner" -C x --wildcards '*/COPYING.RUNTIME' '*/libgcc/crtstuff.c' '*/COPYING3'
else
  tar -xf "$orig" -C x --wildcards '*/COPYING.RUNTIME' '*/libgcc/crtstuff.c' '*/COPYING3'
fi
find x -name COPYING.RUNTIME -o -name crtstuff.c -o -name COPYING3 | while read -r f; do echo "$(sha256sum "$f")  $(stat -c %s "$f")"; done
echo "--- COPYING.RUNTIME base64"
base64 -w0 "$(find x -name COPYING.RUNTIME | head -1)"; echo
echo "--- crtstuff.c head"
head -30 "$(find x -name crtstuff.c | head -1)"
echo "--- upstream"
for u in https://ftp.gnu.org/gnu/gcc/gcc-14.2.0/gcc-14.2.0.tar.xz https://ftp.gnu.org/gnu/gcc/gcc-14.2.0/gcc-14.2.0.tar.xz.sig https://www.gnu.org/licenses/gcc-exception-3.1.html; do
  curl -sSL -r 0-0 -o /dev/null -w "$u %{http_code} %header{content-range}\n" "$u" || true
done
curl -sSfL --retry 4 -o up.tar.xz https://ftp.gnu.org/gnu/gcc/gcc-14.2.0/gcc-14.2.0.tar.xz && sha256sum up.tar.xz && stat -c %s up.tar.xz
tar -xf up.tar.xz --wildcards 'gcc-14.2.0/COPYING.RUNTIME' -O | sha256sum

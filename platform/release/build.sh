#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# SANDBOX: synthetic stand-in for course-and-lab-shared platform/release/build.sh.
# The real script runs the 75-minute RC.6 capture (npm, Debian sources, Docker,
# GCC, Chromium). Here the course's experiments/synthetic/build_pair.py writes a
# few kilobytes in the same layout. Every line below that is not marked SANDBOX
# is copied from the real build.sh. See SANDBOX.md.
set -euo pipefail
umask 077
: "${COURSE_REVISION:?}" "${RUNTIME_REVISION:?}" "${SITE_URL:?}"
export SHARED="$PWD/runtime"
cd course
test "$(git rev-parse HEAD)" = "$COURSE_REVISION"
test "$(git -C "$SHARED" rev-parse HEAD)" = "$RUNTIME_REVISION"
# SANDBOX: replaces npm ci, build.py live, build.py verify, the Debian inputs,
# the Docker build, rebuild.sh, bench.cjs and check.cjs. It runs course code, as
# the real capture does, and prints the same record bench.cjs prints.
python3 -B experiments/synthetic/build_pair.py capture "$PWD/.work/capture" >.work/private.jsonl
record=$(tail -1 .work/private.jsonl)
dir=$(jq -er .dir <<<"$record")
pin=$(jq -er .sha256 <<<"$record")
# Only the capture, descriptor and matching hosted binding vary.
course=$(basename "$(git remote get-url origin)" .git)
fixed=$(grep -vE "  $course/linux/site/(prepared\.gz|trial\.mjs|profile-data\.mjs)$" "$dir/SHA256SUMS" | sha256sum)
echo "Fixed inventory SHA-256 ${fixed%% *}"
if [[ -n "${EXPECT_FIXED:-}" && "${fixed%% *}" != "$EXPECT_FIXED" ]]; then
  grep -E "  $course/(index.html|chapters/|review/)" "$dir/SHA256SUMS"
  echo "Unexpected fixed inventory $fixed" >&2
  exit 1
fi
node - "$dir/web/$course/linux/site" "$record" <<'JS'
const assert = require('node:assert/strict');
const fs = require('node:fs');
const sha = b => require('node:crypto').createHash('sha256').update(b).digest('hex');
const read = name => fs.readFileSync(process.argv[2] + '/' + name);
const spec = JSON.parse(process.argv[3]).descriptor;
assert.equal(sha(read('prepared.gz')), spec.sha256);
assert.equal(read('trial.mjs').toString(),
  'export const spec=' + JSON.stringify(spec) + ',options={tiny:true,stdin:true};\n');
const binding = JSON.stringify([process.env.SITE_URL, spec]);
const suffix = 'export const hosted=' + JSON.stringify(binding) + ';\n';
const profile = read('profile-data.mjs').toString();
assert.ok(profile.endsWith(suffix));
const fixed = sha(profile.slice(0, -suffix.length));
console.log('Profile SHA-256 without the binding', fixed);
if (process.env.EXPECT_PROFILE) assert.equal(fixed, process.env.EXPECT_PROFILE);
JS
out=/dev/shm/release-sealed
mkdir "$out"
# SANDBOX: replaces bash experiments/rc6/static/assemble.sh "$dir" "$pin" "$out".
python3 -B experiments/synthetic/build_pair.py assemble "$dir" "$pin" "$out"
if [[ -n "${EXPECT_SOURCE:-}" ]]; then
  echo "$EXPECT_SOURCE  $out/source.tar" | sha256sum -c -
fi
cp "$dir/SHA256SUMS" "$out/"

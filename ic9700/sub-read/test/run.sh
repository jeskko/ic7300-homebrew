#!/bin/bash
# SUB READ in JJ1BBY's ic705-emulator, against a real sub CPU program in a model of its chip. No radio needed.
#   run.sh SUBCPU.BIN [WORK]      SUBCPU.BIN: the 32,768 bytes of flash out of an E file (notes/ic9700-container-format.md)
# After ../build.sh, chip/build.sh and one run of ../../dmr-rx/test/emulator/run.sh. SCENARIOS="quick stop": only these.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd); repo=$(cd "$here/../../.." && pwd)
sub=$(realpath "$1"); work=$(realpath "${2:-$repo/scratch/dmr-rx}"); t=$work/test; u=$work/test-sub; mkdir -p "$u"; cp "$here"/*.py "$u/"; cp "$sub" "$u/sub_flash.bin"
[ -f "$t/eeprom.bin" ] && [ -f "$t/lib/libunicorn.so.2" ] || { echo "run ic9700/dmr-rx/test/emulator/run.sh first"; exit 1; }
[ -f "$u/libsub9700.so" ] || { echo "run ic9700/sub-read/test/chip/build.sh first"; exit 1; }
export APP=subread PYTHONPATH=$t/shim:$work/ic705-emulator LIBUNICORN_PATH=$t/lib PYTHONDONTWRITEBYTECODE=1
box=(); command -v bwrap >/dev/null && box=(bwrap --ro-bind / / --tmpfs /home --dev /dev --proc /proc --bind "$work" "$work" --unshare-net --unshare-pid --die-with-parent)
py() { "${box[@]}" "$t/venv/bin/python" "$u/run.py" "$work" "$1" "$u/sub_flash.bin" "$u/libsub9700.so"; }
cd "$work/ic705-emulator"
have=$(cat "$work"/ic_cfw_apps/work/out/dmr/{flash_a.bin,MODS/DMRRX.ICM} "$work"/card-subread/IC-9700/MODS/* "$t/eeprom.bin" | sha256sum)
if [ -f "$u/main.snap" ] && [ "$have" = "$(cat "$u/prepared" 2>/dev/null)" ]; then echo "same program and apps as last time: no new boot"
else rm -f "$u/prepared"; py prepare; echo "$have" >"$u/prepared"; fi
fail=0; read -ra all <<<"${SCENARIOS:-whole quick away stop other broken onair card ways asleep shared}"
for s in "${all[@]}"; do
    while [ "$(jobs -rp | wc -l)" -ge 4 ]; do wait -n || fail=1; done
    py "$s" >"$u/$s.log" 2>&1 &
done
while [ -n "$(jobs -rp)" ]; do wait -n || fail=1; done
for s in "${all[@]}"; do
    echo "== $s"; tail -n 40 "$u/$s.log"
    if grep -q "^WRONG\|^Traceback" "$u/$s.log" || ! grep -q "^ok" "$u/$s.log"; then fail=1; fi
done
[ $fail = 0 ] && echo "all passed" || { echo "FAILED"; exit 1; }

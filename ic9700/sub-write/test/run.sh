#!/bin/bash
# SUB WRITE in JJ1BBY's ic705-emulator, with E's real loader in a model of a wiped sub CPU. No radio needed.
#   run.sh 9700E150.dat [WORK]
# After ../build.sh, ../../sub-read/test/chip/build.sh and one run of ../../dmr-rx/test/emulator/run.sh. SCENARIOS="whole stop": only these.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd); repo=$(cd "$here/../../.." && pwd); read=$here/../../sub-read/test
dat=$(realpath "$1"); work=$(realpath "${2:-$repo/scratch/dmr-rx}"); t=$work/test; u=$work/test-subwrite; mkdir -p "$u"
cp "$read"/{rig,sub9700}.py "$here"/run.py "$u/"; python3 "$here/../card.py" "$dat" "$u/SUBWRITE.BIN" --flash "$u/sub_flash.bin"
[ -f "$t/eeprom.bin" ] && [ -f "$t/lib/libunicorn.so.2" ] || { echo "run ic9700/dmr-rx/test/emulator/run.sh first"; exit 1; }
lib=$work/test-sub/libsub9700.so; [ -f "$lib" ] || { echo "run ic9700/sub-read/test/chip/build.sh first"; exit 1; }
export APP=subwrite PYTHONPATH=$t/shim:$work/ic705-emulator LIBUNICORN_PATH=$t/lib PYTHONDONTWRITEBYTECODE=1
box=(); command -v bwrap >/dev/null && box=(bwrap --ro-bind / / --tmpfs /home --dev /dev --proc /proc --bind "$work" "$work" --unshare-net --unshare-pid --die-with-parent)
py() { "${box[@]}" "$t/venv/bin/python" "$u/run.py" "$work" "$1" "$u/sub_flash.bin" "$lib"; }
cd "$work/ic705-emulator"
have=$(cat "$work"/ic_cfw_apps/work/out/dmr/{flash_a.bin,MODS/DMRRX.ICM} "$work"/card-subwrite/IC-9700/MODS/* "$t/eeprom.bin" "$u/SUBWRITE.BIN" | sha256sum)
if [ -f "$u/main.snap" ] && [ "$have" = "$(cat "$u/prepared" 2>/dev/null)" ]; then echo "same program and apps as last time: no new boot"
else rm -f "$u/prepared"; py prepare; echo "$have" >"$u/prepared"; fi
fail=0; read -ra all <<<"${SCENARIOS:-whole cold after healthy stop bent other card onair}"
for s in "${all[@]}"; do
    while [ "$(jobs -rp | wc -l)" -ge 4 ]; do wait -n || fail=1; done
    py "$s" >"$u/$s.log" 2>&1 &
done
while [ -n "$(jobs -rp)" ]; do wait -n || fail=1; done
for s in "${all[@]}"; do
    echo "== $s"; cat "$u/$s.log"
    if grep -q "^WRONG\|^Traceback" "$u/$s.log" || ! grep -q "^ok" "$u/$s.log"; then fail=1; fi
done
[ $fail = 0 ] && echo "all passed" || { echo "FAILED"; exit 1; }

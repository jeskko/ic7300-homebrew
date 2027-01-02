#!/bin/bash
# TX TEST in JJ1BBY's ic705-emulator, next to DMR RX and with the program built for DMR RX, as on the radio. No radio needed.
#   run.sh [WORK]      after ../build.sh and one run of ../../dmr-rx/test/emulator/run.sh, whose emulator and EEPROM it uses
# SCENARIOS="gate level" before the command runs only these.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd); repo=$(cd "$here/../../.." && pwd)
work=$(realpath "${1:-$repo/scratch/dmr-rx}"); t=$work/test; u=$work/test-tx; mkdir -p "$u"; cp "$here/run.py" "$here/../grid_usb.py" "$here/../../dmr-rx/test/dmr_signal.py" "$u/"
[ -f "$t/eeprom.bin" ] && [ -f "$t/lib/libunicorn.so.2" ] || { echo "run ic9700/dmr-rx/test/emulator/run.sh first"; exit 1; }
export PYTHONPATH=$t/shim:$work/ic705-emulator LIBUNICORN_PATH=$t/lib PYTHONDONTWRITEBYTECODE=1
box=(); command -v bwrap >/dev/null && box=(bwrap --ro-bind / / --tmpfs /home --dev /dev --proc /proc --bind "$work" "$work" --unshare-net --unshare-pid --die-with-parent)
py() { "${box[@]}" "$t/venv/bin/python" "$u/run.py" "$work" "$@"; }
cd "$work/ic705-emulator"
have=$(cat "$work"/ic_cfw_apps/work/out/dmr/{flash_a.bin,MODS/DMRRX.ICM} "$work"/card-txtest/IC-9700/MODS/* "$t/eeprom.bin" "$u/run.py" | sha256sum)
if [ -f "$u/main.snap" ] && [ "$have" = "$(cat "$u/prepared" 2>/dev/null)" ]; then echo "same program, apps and test as last time: no new boot"
else rm -f "$u/prepared"; py prepare; echo "$have" >"$u/prepared"; fi
fail=0; read -ra all <<<"${SCENARIOS:-grid-20-m13.3-28 grid-270-m13.3-28 grid-150-9-28 grid-290-0-20 grid-460-m30-28 timing timing-400-m13.3-2083 missed deaf call call-400-m13.3 call-0-0-name call-0-0-size usb slots slots-180-25 cut bursts early gate key sound late level stop refuse power idle}"
for s in "${all[@]}"; do
    while [ "$(jobs -rp | wc -l)" -ge 4 ]; do wait -n || fail=1; done
    py "$s" >"$u/$s.log" 2>&1 &
done
while [ -n "$(jobs -rp)" ]; do wait -n || fail=1; done
for s in "${all[@]}"; do
    echo "== $s"; tail -n 22 "$u/$s.log"
    if grep -q "^WRONG\|^Traceback" "$u/$s.log" || ! grep -q "^ok" "$u/$s.log"; then fail=1; fi
done
[ $fail = 0 ] && echo "all passed" || { echo "FAILED"; exit 1; }

#!/bin/bash
# Build SUB READ for the IC-9700 (J 1.50) that already runs DMR RX. Nothing here talks to a radio. After ../dmr-rx/build.sh:
#   ic9700/sub-read/build.sh [WORK]
# The result is for the SD card, WORK/card-subread/IC-9700/MODS: the app, and the list that names it next to DMR RX and TX TEST
# (if that one is built). The radio needs no new program, see ../tx-test/build.sh.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd); repo=$(cd "$here/../.." && pwd)
work=$(realpath "${1:-$repo/scratch/dmr-rx}"); cd "$work/ic_cfw_apps"
[ -f work/out/dmr/program.bin ] || { echo "run ic9700/dmr-rx/build.sh first"; exit 1; }
rm -rf mods/sub-read; mkdir -p mods/sub-read; cp -r "$here/src" "$here/module.toml" mods/sub-read/
mkdir -p work/out/subread; "$here/stub/build.sh" mods/sub-read/src/stub.h work/out/subread
box=(); command -v bwrap >/dev/null && box=(bwrap --ro-bind / / --tmpfs /home --dev /dev --proc /proc --bind "$work" "$work" --unshare-net --unshare-pid --die-with-parent)
"${box[@]}" python3 -m tools.ic705mod build --dat work/firmware/9700J150.plain.dat --mod mods/sub-read --split --sd --out work/out/subread
python3 - work/out/dmr/program.bin work/out/subread/program.bin <<'EOF'
import re, sys
a, b = (re.sub(rb"(CFW [\d.]+ dev\.)[0-9a-f]{4}", rb"\1", open(f, "rb").read()) for f in sys.argv[1:])
sys.exit(0 if a == b else "another program than DMR RX's: the card alone would not do")
EOF
out=$work/card-subread/IC-9700/MODS; rm -rf "$work/card-subread"; mkdir -p "$out"
cp work/out/subread/MODS/SUBREAD.ICM "$out/"; apps=(DMRRX)
if [ -f work/out/txtest/MODS/TXTEST.ICM ]; then apps+=(TXTEST); fi
printf '%s.ICM\r\n' "${apps[@]}" SUBREAD >"$out/LIST.TXT"
echo "same program as DMR RX's; for the card: $out"

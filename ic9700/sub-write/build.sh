#!/bin/bash
# Build SUB WRITE for the IC-9700 (J 1.50) that already runs DMR RX. Nothing here talks to a radio. After ../dmr-rx/build.sh and ../sub-read/build.sh:
#   ic9700/sub-write/build.sh [WORK]
# The result is for the SD card, WORK/card-subwrite/IC-9700/MODS: both sub CPU apps, and the list that names them next to the ones before.
# The file to write, IC-9700/SUBWRITE.BIN, comes from card.py.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd); repo=$(cd "$here/../.." && pwd)
work=$(realpath "${1:-$repo/scratch/dmr-rx}"); cd "$work/ic_cfw_apps"
[ -f work/out/dmr/program.bin ] && [ -f work/out/subread/MODS/SUBREAD.ICM ] || { echo "run ic9700/dmr-rx/build.sh and ic9700/sub-read/build.sh first"; exit 1; }
rm -rf mods/sub-write; mkdir -p mods/sub-write work/out/subwrite; cp -r "$here/src" "$here/module.toml" mods/sub-write/; cp "$here/../sub-read/src/sublink.h" mods/sub-write/src/
box=(); command -v bwrap >/dev/null && box=(bwrap --ro-bind / / --tmpfs /home --dev /dev --proc /proc --bind "$work" "$work" --unshare-net --unshare-pid --die-with-parent)
"${box[@]}" python3 -m tools.ic705mod build --dat work/firmware/9700J150.plain.dat --mod mods/sub-write --split --sd --out work/out/subwrite
python3 - work/out/dmr/program.bin work/out/subwrite/program.bin <<'EOF'
import re, sys
a, b = (re.sub(rb"(CFW [\d.]+ dev\.)[0-9a-f]{4}", rb"\1", open(f, "rb").read()) for f in sys.argv[1:])
sys.exit(0 if a == b else "another program than DMR RX's: the card alone would not do")
EOF
out=$work/card-subwrite/IC-9700/MODS; rm -rf "$work/card-subwrite"; mkdir -p "$out"
cp work/out/subread/MODS/SUBREAD.ICM work/out/subwrite/MODS/SUBWRITE.ICM "$out/"; apps=(DMRRX)
if [ -f work/out/txtest/MODS/TXTEST.ICM ]; then apps+=(TXTEST); fi
printf '%s.ICM\r\n' "${apps[@]}" SUBREAD SUBWRITE >"$out/LIST.TXT"
echo "same program as DMR RX's; for the card: $out"

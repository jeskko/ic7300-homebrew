#!/bin/bash
# Build TX TEST for the IC-9700 (J 1.50) that already runs DMR RX. Nothing here talks to a radio. After ../dmr-rx/build.sh:
#   ic9700/tx-test/build.sh [WORK]
# The result is for the SD card, WORK/card-txtest/IC-9700/MODS: the app, and the list that names it next to DMR RX. The radio
# needs no new program: the script compares the one built here with DMR RX's, and stops if they differ in more than the stamp of
# the build (4 digits in the version text).
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd); repo=$(cd "$here/../.." && pwd)
work=$(realpath "${1:-$repo/scratch/dmr-rx}"); cd "$work/ic_cfw_apps"
[ -f work/out/dmr/program.bin ] || { echo "run ic9700/dmr-rx/build.sh first"; exit 1; }
rm -rf mods/tx-test; mkdir -p mods/tx-test; cp -r "$here/src" "$here/module.toml" mods/tx-test/
cp "$here"/../dmr-rx/src/dmr.[ch] mods/tx-test/src/          # its receiver, for TIMING
cp "$here/tones.py" mods/tx-test/; python3 "$here/tones.py" >mods/tx-test/src/tones.h
box=(); command -v bwrap >/dev/null && box=(bwrap --ro-bind / / --tmpfs /home --dev /dev --proc /proc --bind "$work" "$work" --unshare-net --unshare-pid --die-with-parent)
"${box[@]}" python3 -m tools.ic705mod build --dat work/firmware/9700J150.plain.dat --mod mods/tx-test --split --sd --out work/out/txtest
python3 - work/out/dmr/program.bin work/out/txtest/program.bin <<'EOF'
import re, sys
a, b = (re.sub(rb"(CFW [\d.]+ dev\.)[0-9a-f]{4}", rb"\1", open(f, "rb").read()) for f in sys.argv[1:])
sys.exit(0 if a == b else "another program than DMR RX's: the card alone would not do")
EOF
out=$work/card-txtest/IC-9700/MODS; rm -rf "$work/card-txtest"; mkdir -p "$out"
cp work/out/txtest/MODS/TXTEST.ICM "$out/"; printf 'DMRRX.ICM\r\nTXTEST.ICM\r\n' >"$out/LIST.TXT"
echo "same program as DMR RX's; for the card: $out"

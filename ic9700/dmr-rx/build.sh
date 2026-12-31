#!/bin/bash
# Build the DMR receiver into Japanese IC-9700 firmware 1.50. Nothing here talks to a radio.
#   ic9700/dmr-rx/build.sh 9700J150.dat [WORK]
# WORK (default scratch/dmr-rx) gets JJ1BBY's ic_cfw_apps and ic705-emulator, the signing key and the result, WORK/card.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd); repo=$(cd "$here/../.." && pwd)
dat=$(realpath "$1"); work=${2:-$repo/scratch/dmr-rx}; mkdir -p "$work"; work=$(realpath "$work")
get() {   # name commit
    [ -d "$work/$1" ] || git clone -q "https://github.com/JJ1BBY/$1.git" "$work/$1"
    git -C "$work/$1" checkout -q "$2" 2>/dev/null || { git -C "$work/$1" fetch -q; git -C "$work/$1" checkout -q "$2"; }
}
get ic705-emulator f3f75811ea4b29aeee51535e832e7a4092e7a9e3
get ic_cfw_apps b7b740911480f4943556446423a100c6f3590adc
cd "$work/ic_cfw_apps"
grep -q '^14 if.rx' sdk/abi/hooks.txt || git apply "$here/if-hook.patch"
rm -rf mods/dmr-rx; mkdir -p mods/dmr-rx work/firmware; cp -r "$here/src" "$here/module.toml" mods/dmr-rx/
plain=work/firmware/9700J150.plain.dat
[ -f $plain ] || python3 "$repo/tools/icom_fw/ic9700.py" "$dat" --plain $plain

# their build tool: no network, and only WORK writable, when bubblewrap is installed
box=(); command -v bwrap >/dev/null && box=(bwrap --ro-bind / / --tmpfs /home --dev /dev --proc /proc --bind "$work" "$work" --unshare-net --unshare-pid --die-with-parent)
"${box[@]}" python3 -m tools.ic705mod build --dat $plain --mod mods/dmr-rx --split --sd --out work/out/dmr

rm -rf "$work/card"; mkdir -p "$work/card/IC-9700"
cp -r work/out/dmr/MODS "$work/card/IC-9700/"
python3 "$repo/tools/icom_fw/ic9700.py" work/out/dmr/mod.plain.dat --pack "$work/card/IC-9700/DMRMOD.DAT"
python3 "$repo/tools/icom_fw/ic9700.py" "$work/card/IC-9700/DMRMOD.DAT"

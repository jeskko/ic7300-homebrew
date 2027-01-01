#!/bin/bash
# Build the DMR receiver into Japanese IC-9700 firmware 1.50. Nothing here talks to a radio.
#   ic9700/dmr-rx/build.sh 9700J150.dat [WORK]
# WORK (default scratch/dmr-rx) gets JJ1BBY's ic_cfw_apps and ic705-emulator, mbelib, the signing key and the result, WORK/card.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd); repo=$(cd "$here/../.." && pwd)
dat=$(realpath "$1"); work=${2:-$repo/scratch/dmr-rx}; mkdir -p "$work"; work=$(realpath "$work")
get() {   # name commit [owner]
    [ -d "$work/$1" ] || git clone -q "https://github.com/${3:-JJ1BBY}/$1.git" "$work/$1"
    git -C "$work/$1" checkout -q "$2" 2>/dev/null || { git -C "$work/$1" fetch -q; git -C "$work/$1" checkout -q "$2"; }
}
get ic705-emulator f3f75811ea4b29aeee51535e832e7a4092e7a9e3
get ic_cfw_apps b7b740911480f4943556446423a100c6f3590adc
[ -n "${NO_VOICE:-}" ] || get mbelib 9a04ed5c78176a9965f3d43f7aa1b1f5330e771f szechyjs
cd "$work/ic_cfw_apps"
git checkout -q -- core sdk tools; git apply "$here/hooks.patch"
# their hook kind "guard" skips a call of the firmware's and answers 0 for it; held_result lets a hook answer 1
sed -i 's/"buffer", "pick", "half_rate", "judge_r2"))/"buffer", "pick", "half_rate", "judge_r2", "held_result"))/
        s/"    bxeq r12", "    mov r0, #0", "    bx lr"/"    bxeq r12", f"    mov r0, #{kinds['"'guard'"'][1].get('"'held_result'"', 0)}", "    bx lr"/' tools/ic705mod/harness.py
[ "$(grep -c held_result tools/ic705mod/harness.py)" = 2 ]
rm -rf mods/dmr-rx; mkdir -p mods/dmr-rx work/firmware; cp -r "$here/src" "$here/module.toml" mods/dmr-rx/
# the voice decoder's tables (ISC licence); NO_VOICE=1 builds without them
[ -n "${NO_VOICE:-}" ] || cp "$work/mbelib/ambe3600x2450_const.h" mods/dmr-rx/src/
plain=work/firmware/9700J150.plain.dat
[ -f $plain ] || python3 "$repo/tools/icom_fw/ic9700.py" "$dat" --plain $plain

# their build tool: no network, and only WORK writable, when bubblewrap is installed
box=(); command -v bwrap >/dev/null && box=(bwrap --ro-bind / / --tmpfs /home --dev /dev --proc /proc --bind "$work" "$work" --unshare-net --unshare-pid --die-with-parent)
"${box[@]}" python3 -m tools.ic705mod build --dat $plain --mod mods/dmr-rx --split --sd --out work/out/dmr

rm -rf "$work/card"; mkdir -p "$work/card/IC-9700"
cp -r work/out/dmr/MODS "$work/card/IC-9700/"
python3 "$repo/tools/icom_fw/ic9700.py" work/out/dmr/mod.plain.dat --pack "$work/card/IC-9700/DMRMOD.DAT"
python3 "$repo/tools/icom_fw/ic9700.py" "$work/card/IC-9700/DMRMOD.DAT"

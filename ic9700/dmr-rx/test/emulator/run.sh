#!/bin/bash
# Run the built app in JJ1BBY's ic705-emulator, on Linux, fed with an IF recording. After ../../build.sh.
#   run.sh RECORDING.wav [WORK]        48 kHz, two channels (MAIN, SUB), from the radio's USB output set to IF
# SCENARIOS="sides voice" before the command runs only these.
# The first run makes a Python environment, a patched Unicorn and a first boot's EEPROM in WORK (about a minute).
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd); repo=$(cd "$here/../../../.." && pwd)
wav=$(realpath "$1"); work=$(realpath "${2:-$repo/scratch/dmr-rx}"); emu=$work/ic705-emulator; t=$work/test
mkdir -p "$t"; cp "$wav" "$t/if.wav"; cp -r "$here/run.py" "$here/shim" "$here/../dmr_signal.py" "$repo/tools/dmr/dmr_lists.py" "$t/"
[ -d "$t/venv" ] || { python3 -m venv "$t/venv"; "$t/venv/bin/pip" -q install unicorn==2.1.4 capstone==5.0.9 dill==0.4.1 numpy pillow; }
if [ ! -d "$t/unicorn" ]; then      # without its patches all threads share the FPU registers
    git -c advice.detachedHead=false clone -q --depth 1 --branch 2.1.4 https://github.com/unicorn-engine/unicorn.git "$t/unicorn"
    for n in 2 3 4 5 6 7 8 9; do git -C "$t/unicorn" apply --ignore-whitespace "$emu"/emu_unicorn/unicorn-patches/000$n-*.patch; done
fi
if [ ! -f "$t/lib/libunicorn.so.2" ]; then
    cmake -S "$t/unicorn" -B "$t/lib" -DCMAKE_BUILD_TYPE=Release -DUNICORN_ARCH=arm -DUNICORN_BUILD_TESTS=OFF >"$t/unicorn.log" 2>&1
    cmake --build "$t/lib" -j 8 >>"$t/unicorn.log" 2>&1
fi
export PYTHONPATH=$t/shim:$emu LIBUNICORN_PATH=$t/lib PYTHONDONTWRITEBYTECODE=1
box=(); command -v bwrap >/dev/null && box=(bwrap --ro-bind / / --tmpfs /home --dev /dev --proc /proc --bind "$work" "$work" --unshare-net --unshare-pid --die-with-parent)
py() { "${box[@]}" "$t/venv/bin/python" "$t/run.py" "$work" "$@"; }
cd "$emu"
gcc -O2 -I "$work/mbelib" -o "$t/dmr" "$here/../host.c" "$here"/../../src/{dmr,voice}.c -lm; VOICE=$t/voice_ "$t/dmr" "$wav" >"$t/host.log"      # to compare with
py prepare
fail=0
all=(${SCENARIOS:-sides_nocard sides_reversed_nocard voice names priority filtered sides sides_reversed record screen touch receive swapped nocard})     # the longest first, four at a time
for s in "${all[@]}"; do
    while [ "$(jobs -rp | wc -l)" -ge 4 ]; do wait -n || fail=1; done
    py $s >"$t/$s.log" 2>&1 &
done
while [ -n "$(jobs -rp)" ]; do wait -n || fail=1; done
for s in "${all[@]}"; do
    echo "== $s"; tail -n 12 "$t/$s.log"
    if grep -q "^WRONG\|^Traceback" "$t/$s.log" || ! grep -q "^ok" "$t/$s.log"; then fail=1; fi
done
[ $fail = 0 ] && echo "all passed" || { echo "FAILED"; exit 1; }

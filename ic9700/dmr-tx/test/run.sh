#!/bin/bash
# Everything that can be checked without a radio; about 30 s. Sends nothing.
#   MBELIB_NEO=~/src/mbelib-neo ic9700/dmr-tx/test/run.sh [SPEECH] [RECORDING.wav]
# MBELIB_NEO: a built checkout of github.com/arancormonk/mbelib-neo (the encoder; GPL-2.0-or-later, so the test binary is GPL too).
# SPEECH: anything ffmpeg reads; without it espeak-ng speaks. RECORDING: the IF of a real repeater, to compare our bursts with.
# Results and the decoded speech go to OUT (default scratch/dmr-tx). Needs MBELIB, mbelib's tables, as dmr-rx's build.sh fetches them.
set -euo pipefail
root=$(cd "$(dirname "$0")/../../.." && pwd)
tx=$root/ic9700/dmr-tx rx=$root/ic9700/dmr-rx
neo=${MBELIB_NEO:?path of a built mbelib-neo}
tables=${MBELIB:-$root/scratch/dmr-rx/mbelib}
out=${OUT:-$root/scratch/dmr-tx}
python=${PYTHON:-/usr/bin/python3}
mkdir -p "$out"
fails=0
check() { if eval "$2"; then echo "ok    $1"; else echo "FAIL  $1"; fails=$((fails + 1)); fi; }

gcc -O2 -Wall -Wextra -I "$neo/include" -I "$neo/build/include" -o "$out/chain" "$tx/test/chain.c" "$tx/src/tx.c" "$neo/build/libmbe-neo.a" -lm
gcc -O2 -Wall -Wextra -o "$out/bursts" "$tx/test/bursts.c" "$tx/src/tx.c" -lm
gcc -O2 -I "$tables" -o "$out/rx" "$rx/test/host.c" "$rx/src/dmr.c" "$rx/src/voice.c" -lm

if [ -n "${1:-}" ]; then in=$1; else
    in=$out/espeak.wav
    espeak-ng -v en -s 140 -w "$in" "This is a test of our own digital voice transmitter. One, two, three, four, five. The quick brown fox jumps over the lazy dog, and nothing has left the computer."
fi
ffmpeg -v error -y -i "$in" -t 30 -ar 8000 -ac 1 -c:a pcm_s16le -bitexact -map_metadata -1 "$out/speech.wav"

one() {             # MODE: make the call, receive it, compare its bursts
    "$out/chain" "$out/speech.wav" "$out/$1" "$1" 1 9 1234567 >"$out/$1.log"
    VOICE=$out/$1_ "$out/rx" "$out/$1.wav" >>"$out/$1.log"
    "$out/bursts" "$out/$1.wav" >>"$out/$1.log"
}
for m in handheld direct repeater; do one $m & done; wait
for m in handheld direct repeater; do
    log=$out/$m.log
    check "$m: speech bits coded as mbelib-neo does" "grep -q ' 0 bits coded otherwise' $log"
    check "$m: 3 headers, 1 end, nothing bad" "grep -Eq 'headers 3 voice [0-9]+ end 1 .* bad 0 embedded [1-9][0-9]*/0' $log"
    check "$m: every speech frame received, none repaired" "grep -Eq 'voice: [1-9][0-9]* frames, 0 bits corrected, 0 frames repeated, 0 muted' $log && [ \$(grep -oP 'voice: \K[1-9][0-9]*(?= frames)' $log) = \$(grep -oP '^[0-9]+(?= speech)' $log) ]"
done

"$python" "$tx/test/to_hackrf.py" "$out/handheld.iq" "$out/handheld.cs8" --check "$out/back.wav" >"$out/hackrf.log"
"$out/rx" "$out/back.wav" >>"$out/hackrf.log"
check "HackRF file, taken back down: the same bursts" "[ \"\$(grep '^slot 1' $out/hackrf.log)\" = \"\$(grep '^slot 1' $out/handheld.log)\" ]"

if [ -n "${2:-}" ]; then
    "$out/bursts" "$2" >"$out/real.log"
    check "real recording: headers, ends, idle and voice A, D, E, F are built bit for bit" \
        "! grep -E '^(header|terminator|idle|voice [ADEF])' $out/real.log | grep -v ' 0 bits differ'"
    sed 's/^/      /' "$out/real.log"
fi

"$out/chain" "$out/speech.wav" "$out/even" handheld 1 9 1234567 37 12 >"$out/even.log"
VOICE=$out/even_ "$out/rx" "$out/even.wav" >>"$out/even.log"
check "balanced call: received without a fault" "grep -q ' 0 frames repeated, 0 muted' $out/even.log && grep -Eq 'headers 3 voice [0-9]+ end 1 .* bad 0 ' $out/even.log"
echo "through the IC-9700's FM path as measured (bursts, bad ones, call data right/wrong; speech frames lost):"
way() { "$python" "$tx/test/fm_path.py" "$out/$2.iq" "$out/way$1.wav" "${@:3}" >"$out/way$1.log"; VOICE=$out/way$1_ "$out/rx" "$out/way$1.wav" >>"$out/way$1.log"; }
export OMP_NUM_THREADS=2
way 1 handheld --plain & way 2 handheld --centre 180 & way 3 even --centre 180 & wait
way 4 even --centre 180 --off 3 & way 5 even --centre 180 --corner 3 & way 6 even --centre 180 --corner -3 & wait
n=1; for w in "not corrected" "corrected" "corrected, balanced" "  filter 3 % off" "  3 % higher" "  3 % lower"; do
    printf '      %-20s %s\n' "$w" "$(sed '/^slot 2/,$d' "$out/way$n.log" | grep -oP 'largest input: \K.*|^slot 1: \Kbursts \d+|bad \d+ embedded \S+|voice: \K.*repeated' | paste -sd' ')"; n=$((n + 1))
done
all=$(grep -oP 'voice: \K[1-9][0-9]*(?= frames)' "$out/even.log" | head -1)
lost() { grep -P 'voice: [0-9]+ frames' "$out/way$1.log" | head -1 | awk -v all="$all" '{ print all - $2 + $7 }'; }        # never found, or repeated
for n in 3 4 5; do check "balanced, line $n: $(lost $n) of $all speech frames lost, at most 1.5 %" "[ $((1000 * $(lost $n))) -le $((15 * all)) ]"; done
# 3 % lower is the worst case: 1.5 % lost on average over 18 calls with six voices, 2.2 % in a usual bad one
check "balanced, line 6: $(lost 6) of $all speech frames lost, at most 3 %" "[ $((1000 * $(lost 6))) -le $((30 * all)) ]"
echo "speech to listen to: $out/repeater_2.wav (ideal), $out/way3_1.wav (through the radio's path); original: $out/speech.wav"
[ $fails = 0 ] && echo "all passed" || { echo "$fails failed"; exit 1; }

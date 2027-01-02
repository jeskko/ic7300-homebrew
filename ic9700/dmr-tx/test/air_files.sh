#!/bin/bash
# One speech recording -> a file for the HackRF with the same call three times, 3 s apart, to compare speech encoders on a handheld:
#   1. the OLD mbelib-neo   2. the NEW one   3. the NEW one with balanced bursts (tx_balance). Sends nothing.
#   OLD=~/mbelib-neo-2.4.0 NEW=~/mbelib-neo-2.6.16 ic9700/dmr-tx/test/air_files.sh SPEECH NAME COLOUR TARGET SOURCE
# SPEECH: anything ffmpeg reads; brought to the usual level, cut after 15 s. TARGET -N = a private call to N.
# Makes OUT/NAME.cs8 (2.88 million samples a second, signal 500 kHz above the HackRF's frequency) and NAME-1.wav to -3.wav, what our
# receiver hears. Every call is read back from the finished file first. Needs MBELIB as run.sh does. OUT: default scratch/dmr-tx/air.
set -euo pipefail
[ $# = 5 ] || { sed -n 2,8p "$0"; exit 2; }
root=$(cd "$(dirname "$0")/../../.." && pwd)
tx=$root/ic9700/dmr-tx rx=$root/ic9700/dmr-rx
tables=${MBELIB:-$root/scratch/dmr-rx/mbelib}
out=${OUT:-$root/scratch/dmr-tx/air}
python=${PYTHON:-/usr/bin/python3}
name=$2
w=$out/work-$name
mkdir -p "$w"
for v in OLD NEW; do
    neo=${!v:?OLD and NEW: paths of built mbelib-neo versions}
    gcc -O2 -I "$neo/include" -I "$neo/build/include" -o "$w/chain$v" "$tx/test/chain.c" "$tx/src/tx.c" "$neo/build/libmbe-neo.a" -lm
done
gcc -O2 -I "$tables" -o "$w/rx" "$rx/test/host.c" "$rx/src/dmr.c" "$rx/src/voice.c" -lm

say() { ffmpeg -hide_banner -i "$1" -af volumedetect -f null - 2>&1 | grep -oP "$2_volume: \K[-0-9.]+"; }
ffmpeg -v error -y -i "$1" -t 15 -ar 8000 -ac 1 -af highpass=f=80 -c:a pcm_s16le -bitexact -map_metadata -1 "$w/raw.wav"
gain=$(awk -v m="$(say "$w/raw.wav" mean)" -v p="$(say "$w/raw.wav" max)" 'BEGIN { g = -21 - m; if (g > -1 - p) g = -1 - p; print g }')
ffmpeg -v error -y -i "$w/raw.wav" -af "volume=${gain}dB" -ar 8000 -ac 1 -c:a pcm_s16le -bitexact -map_metadata -1 "$w/speech.wav"
echo "level changed by $gain dB"

call() {            # NUMBER CHAIN BALANCED
    local a=("$w/speech.wav" "$w/$1" handheld "${ids[@]}"); [ "$3" = 0 ] || a+=(37 12)
    "$w/$2" "${a[@]}" >"$w/$1.log"
    "$python" "$tx/test/to_hackrf.py" "$w/$1.iq" "$w/$1.cs8" --up 500000 --check "$w/$1.back.wav" >>"$w/$1.log"
    VOICE=$w/$1_ "$w/rx" "$w/$1.back.wav" >>"$w/$1.log"
}
ids=("$3" "$4" "$5")
call 1 chainOLD 0 & call 2 chainNEW 0 & call 3 chainNEW 1 & wait
bad=0
for n in 1 2 3; do
    log=$w/$n.log tones=$(grep -oP 'frames, \K\d+(?= of them tones)' "$w/$n.log")       # our receiver doesn't play tones, it repeats the frame before
    if grep -q ' 0 bits coded otherwise' "$log" && grep -Eq '^slot 1: .*headers 3 voice [0-9]+ end 1 .* bad 0 ' "$log" &&
        grep -Eq "voice: [1-9][0-9]* frames, 0 bits corrected, $tones frames repeated, 0 muted" "$log"; then
        cp "$w/${n}_1.wav" "$out/$name-$n.wav"
        echo "call $n: read back without a fault; $(grep -oP 'largest value \d+ of 127' "$log"); $(grep -oP '^\d+(?= speech frames)' "$log") speech frames, $tones of them tones"
    else
        echo "call $n: FAULT"; cat "$log"; bad=1
    fi
done
[ $bad = 0 ] || exit 1
pause() { head -c $((5760 * $1)) /dev/zero; }       # milliseconds
{ pause 500; cat "$w/1.cs8"; pause 3000; cat "$w/2.cs8"; pause 3000; cat "$w/3.cs8"; pause 500; } >"$out/$name.cs8"
echo "$out/$name.cs8: $(($(stat -c %s "$out/$name.cs8") / 5760000)) s"

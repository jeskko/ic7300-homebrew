#!/bin/bash
# The sub CPU's chip for the test: OpenHamShack's STM32F030 and Cortex-M0 models (MIT), a few changes (chip.patch: flash that can
# be erased and programmed, option bytes, the SPI pin's function), and a C interface (lib.rs). Needs cargo, no network.
#   build.sh HYPERVISOR [WORK]      a checkout of https://github.com/OpenHamShack/hypervisor at 08e8808
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd); repo=$(cd "$here/../../../.." && pwd)
hv=$(realpath "$1"); work=$(realpath "${2:-$repo/scratch/dmr-rx}"); u=$work/test-sub; b=$u/chip; mkdir -p "$b/src"
cp "$here/Cargo.toml" "$b/"; cp "$here/lib.rs" "$b/src/"; cp "$hv/crates/armv6m/src/lib.rs" "$b/src/armv6m.rs"; cp "$hv/radios/ic9700/src/stm32f030.rs" "$b/src/"
patch -d "$b/src" -p1 <"$here/chip.patch"
box=(); command -v bwrap >/dev/null && box=(bwrap --ro-bind / / --tmpfs /home --dev /dev --proc /proc --bind "$work" "$work" --unshare-net --unshare-pid --die-with-parent)
cd "$b"; "${box[@]}" cargo build --release --offline
cp target/release/libsub9700.so "$u/"

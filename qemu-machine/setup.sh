#!/bin/bash
# Idempotent setup for the rz-a1h QEMU machine: clone QEMU at the pinned tag
# (if not already present), symlink our sources into it, apply the small
# Kconfig/meson.build patch, configure, and build just the arm-softmmu
# target. See qemu-machine/README.md for why this shape (a patch onto a
# gitignored vendored checkout, not a fork or a full multi-arch build).
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
QEMU_SRC="$HERE/qemu-src"
QEMU_TAG="v11.1.1"  # matches the pacman-installed qemu-system-arm exactly

if [ ! -d "$QEMU_SRC" ]; then
    echo "Cloning QEMU $QEMU_TAG (shallow)..."
    git clone --branch "$QEMU_TAG" --depth 1 https://gitlab.com/qemu-project/qemu.git "$QEMU_SRC"
fi

echo "Applying hw/arm build patch..."
if git -C "$QEMU_SRC" apply --reverse --check "$HERE/patches/hw-arm-build.patch" 2>/dev/null; then
    echo "  (already applied)"
else
    git -C "$QEMU_SRC" apply "$HERE/patches/hw-arm-build.patch"
fi

# icom-emu's speed and timing patches (patches/icom-emu/README.md). A later one can rewrite lines of an
# earlier one, which then no longer reverses, so the ones applied are noted in qemu-src/.icom-patches.
echo "Applying icom-emu's patches..."
DONE="$QEMU_SRC/.icom-patches"
while read -r p; do
    if grep -qx "$p" "$DONE" 2>/dev/null; then
        continue
    fi
    if ! git -C "$QEMU_SRC" apply "$HERE/patches/icom-emu/$p.patch"; then
        echo "error: $p does not apply. If one of the trace patches (tools/apply_*_trace.sh) is in" >&2
        echo "qemu-src, take it out first: git -C $QEMU_SRC apply --reverse ../patches/NAME.patch" >&2
        exit 1
    fi
    echo "$p" >> "$DONE"
done < "$HERE/patches/icom-emu/series"

echo "Symlinking sources..."
# NOTE: this list was missing spi_boot.c until 2026-09-08's peripheral-port
# pass caught it (it was already symlinked by hand in an earlier session,
# so the gap was latent -- a from-scratch qemu-src/ checkout would have
# failed to build). Keep this in sync with meson.build's files() list.
for f in rz_a1h.c rz_a1h.h rza1h_debug.h ostm.c spibsc.c wdt.c stbc.c gpio.c l2c.c scif.c mmc.c sdhi.c riic.c mtu2.c dmac.c rspi2.c openvg.c rx8803.c adc.c vdc5.c fake_dsp.c fake_dsp.h fake_fpga.c fake_fpga.h ssif.c; do
    ln -sf "../../../src/$f" "$QEMU_SRC/hw/arm/$f"
done

mkdir -p "$QEMU_SRC/build"
cd "$QEMU_SRC/build"
# Link-time optimisation and no run-time type checks on every device access: about 10 % faster. A build
# made with other options is configured again (one full rebuild).
ARGS="--target-list=arm-softmmu --disable-qom-cast-debug --enable-lto"
if [ ! -f build.ninja ] || [ "$(cat icom-configure-args 2>/dev/null)" != "$ARGS" ]; then
    echo "Configuring (arm-softmmu only)..."
    ../configure $ARGS
    echo "$ARGS" > icom-configure-args
fi

echo "Building qemu-system-arm..."
ninja qemu-system-arm

echo "Done: $QEMU_SRC/build/qemu-system-arm"

# QEMU patches from icom-emu

By GM4BRI for the OpenHamShack project: [icom-emu](https://github.com/OpenHamShack/icom-emu), `qemu/patches/` at `91a1cd2`, for QEMU 11.1.1. Taken over unchanged. They change QEMU's own files, so they are
GPL-2.0-or-later like QEMU. `setup.sh` applies them in the order of `series`; a later one may change lines of an earlier one.

With them and the build options in `setup.sh` the emulator runs 3.7 times as fast with exact timing. Measurements and checks: `README-history.md`, "icom-emu's QEMU patches tried".

| Patch | What it does |
|---|---|
| `icount-io-tb-split` | A device access in the middle of a code block splits the block once instead of being redone each time |
| `icount-nosleep-vcpu-warp`, `icount-nosleep-idle-loop` | With `sleep=off` the CPU thread moves an idle guest's clock itself, without waking the main loop |
| `icount-notify-active` | Wakes only threads that have a timer |
| `icount-align-nosleep`, `icount-align-idle-warp` | Allow `sleep=off,align=on`: exact timing, held to real time |
| `icount-clamp-sleep-warp` | With `sleep=on` a late computer no longer pushes the guest's clock past its next timer |
| `tb-chain-cross-page`, `jmp-cache-64k`, `tlb-default-4k-entries` | Faster jumps and memory lookups |
| `contextidr-asid-only`, `cpsr-hflags-on-change`, `pmu-el-change-off` | Skip work for register writes that change nothing |
| `gic-enabled-scan`, `gic-enabled-list`, `gic-dist-write-one-update` | Less searching in the interrupt controller |
| `ats-short-par-attrs`, `rt-clock-hold`, `poll-submillisecond` | For other radios' firmware and for macOS; no effect here. Kept so that the set stays the same as theirs |

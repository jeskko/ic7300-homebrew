# History of [hardware-debug-access.md](hardware-debug-access.md)

## Moved from hardware-debug-access.md, 2026-12-31 (outdated)

## Assessment: this should take priority over any software custom-code loading route

A working JTAG/SWD connection to the main CPU gives halt/step, arbitrary
live memory read/write (including the runtime-populated globals that are
blank in our static Ghidra image — e.g. the TCB pointer investigated in
[[kernel-rtos]]), hardware breakpoints, and full register access — with
no risk of bricking anything (doesn't touch flash unless directed to).
That's strictly more capable than the "trick a subroutine into running
SD-card code" idea from [[firmware-update]], and far lower risk. **This
should be tried before any code-defect-hunting route.**

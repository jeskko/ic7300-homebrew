# Serial I/O — history

Current state: [serial-civ.md](serial-civ.md).

## Moved from serial-civ.md, 2026-12-31 (outdated)

## 🔎 Open: a standalone UART primitive, independent of CI-V's own framing

**`FUN_20011598`** (`0x20011598`, verified to exist, not yet renamed/analyzed) is seen called from multiple
SCIF0-adjacent sites — plausibly a generic "queue this byte for TX on whichever channel" helper. Its
exact register-level behavior (SCFTDR polling shape, whether it correctly serializes against concurrent
CI-V traffic) has **not been individually traced** — this function is located but not yet documented as
its own primitive. Needed before a new task could emit raw UART bytes without going through the CI-V
frame-state machine's own semantics.

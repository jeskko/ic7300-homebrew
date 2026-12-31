# memory-map: history

## Moved from memory-map.md, 2026-12-31 (outdated)

- A UART link between the main board and a secondary board: main unit
  `LRXD`(pin 37)/`LTXD`(pin 36) ↔ secondary board `TOOLTxD`/`TOOLRxD`
  (pins 34/33) — likely the debug/programming path to the companion chip
  (see [[multi-cpu-images]]).
- FPGA-adjacent signals noted but not mapped: `spdo stat done spck cfg`,
  and an I/O block `0xE8008800`–`0xE8008828`.

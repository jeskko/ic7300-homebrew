# Task model: creating a task for an app to run in

Scope: what's confirmed about how a task gets created and runs, once it exists. **Excludes** how a new
app's own descriptor would get placed somewhere the scheduler reads it — that's `roadmap.md`'s Phase 2
(injection point), out of scope here per `sdk/README.md`.

All addresses below verified against the live Ghidra project (`body.bin`) 2026-08-30.

## ✅ Task activation: `osThreadCreate` (old name `itron_act_tsk`)

The kernel is Keil RTX, CMSIS-RTOS v1 (`notes/kernel-rtos.md`), so the public CMSIS-RTOS documentation applies.
**`osThreadCreate`** (`0x20187044`) creates every task. It must not be called from an interrupt. It takes RTX's `osThreadDef_t` and one argument for the task:

```
struct task_descriptor {
    void  *entry_point;   // +0x00
    int    priority;      // +0x04
    int    instances;     // +0x08 (always 1)
    size_t stack_size;     // +0x0c
};
```

11 real call sites are catalogued in [`notes/kernel-rtos.md`](../../notes/kernel-rtos.md)'s "Living
reference: full boot-time task catalog" — every one of them is a live, worked example of a real descriptor.
A few, for concrete shape reference:

| Task | Descriptor addr | Priority | Stack |
|---|---|---|---|
| `voice_recording_file_task` | `0x20016800` | 1 | `0x2000` |
| `sd_menu_dispatch_task` | `0x2002784c` | 0 | `0x1800` |
| `spectrum_scope_fft_task` | `0x201988ec` | -2 | `0x400` |
| `sdcard_file_rpc_dispatch_task` | `0x201988ac` | 1 | `0x1800` |

A higher number is more urgent, from -3 (idle) to 3 (realtime); the main program runs at 3. (An earlier version of this page said the opposite.)

**No free place**: the pool holds 11 tasks and the firmware uses all 11, so a further `osThreadCreate` returns 0 🟢 (from the live task table and
the pool size; not tried). The loader avoids this by running apps as a coroutine inside the UI task.

## ✅ No special privilege or memory handling

Tasks run privileged and share one memory map; the task switch only writes the task number to the Context ID register, as stock RTX does
(2026-12-31, seen live in the emulator). A task can call every firmware function and reach every register.

## ✅ Task-local timing

`osDelay` (0x20186D0C) waits a number of milliseconds; the tick is 1 ms. Semaphores, message queues, signals and timers are there too. Addresses
for 1.42 are in [main_142.tsv](../../tools/symbols/main_142.tsv).

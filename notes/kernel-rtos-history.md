# Main-CPU kernel/RTOS — session history

Full session-by-session narrative and evidence trail behind [notes/kernel-rtos.md](kernel-rtos.md),
which carries only the current-state summary (confirmed facts, the living task-catalog table, and
open questions). Sessions below are in chronological order. Addresses, register values, hex offsets,
function names, and [[wikilink]] cross-references are preserved verbatim from the original notes.

## Prior investigation (pre-numbered-session era): RTOS not found by name, despite a thorough string search

Searched (all case-insensitive, whole `body.bin`): `TOPPERS`, `ITRON`,
`T-Kernel`, `TRON`, `eSOL` — **zero hits** for any of them as an isolated
RTOS-name string. `Copyright` and `kernel` string hits all turned out to
be font-library false positives (Unicode glyph names in a `post` table,
X11/BDF font-property names like `POINT_SIZE`/`PIXEL_SIZE`) — nothing
RTOS-related.

**One concrete, actionable finding instead: `"RENESAS RZ/A1 SD Driver
Ver4.01"`** at `0x201812e0` — Icom used Renesas's own official reference
SD-card driver (part of a Renesas RZ/A1 BSP/FIT software package) as the
low-level driver behind the SD-card update flow ([[firmware-update]]).
This is the *only* versioned/named component string found anywhere in the
image. Renesas distributes these BSP/FIT packages publicly (often
permissively licensed) — **worth searching Renesas's downloads/GitHub for
a RZ/A1H software package containing this exact driver version** for
direct source-level comparison. Whether that package also bundles a named
RTOS component is unknown — worth checking if pursued.

Also found nearby (same general area, `0x200fdd90`): a string referencing
`"Renesas Electronics"` and an **OpenVG** (Khronos 2D vector graphics)
component — relevant to the display/GUI subsystem, not the kernel;
noting here since it turned up in the same search pass.

## Chased `pvPortMalloc`, didn't find it — but mapped the ITRON trampoline table and a real static pool (14th session)

User's idea: [[multi-cpu-images]]'s `chunk4`/`chunk5-tail` destination-table mystery involves a
dynamically-populated RAM pointer — if `pvPortMalloc` (or Icom's equivalent) could be found and traced
statically, it might resolve that without needing JTAG. Found the reference implementation
(`heap_5_renesas.c`, in `scratch/r01an5093ej0170-rza1-swpkg/`) has real Renesas customizations
(`R_OS_InitMemManager()` lazy-init, an `xDesiredBlock` allocation-hint global not in stock FreeRTOS) — good
anchors in principle. **Did not find a general-purpose heap allocator matching it.** Recording what was
actually found, since it's a real (if partial) map of adjacent territory:

**All 19 `itron_act_tsk`-sibling trampolines identified and decompiled** (the full cluster sharing
`in_kernel_context`'s call pattern, `0x20186d0c`-`0x201871d0`). Most (11 of 19) are **unconditional stubs**
— they return a fixed error code (`0x82` in most cases) whenever called from kernel context, with no real
implementation at all in this build; only 8 have a genuine inner function. Of those 8:
- `itron_act_tsk` → `FUN_201888f4`: **confirmed real task-activation**, using a **static, compile-time
  task descriptor** (`0x2033605c` = `{entry_point=0x201871f0 (Thumb), priority=2, flags=1,
  stack_size=800}`) and a small fixed-size ID→TCB lookup table (`DAT_20188980`), not dynamic allocation.
- `FUN_20188650` (wrapped by `FUN_20186da4`, also called directly from kernel bootstrap): lazy-init a
  buffer described by a small config struct (count + buffer pointer), format it, return the buffer pointer
  as a handle — reads as queue/message-buffer creation (`cre_mbf`-shaped), not a general allocator.
- `FUN_20188726` (wrapped by `FUN_20186e98`): same shape as `FUN_20188650`, not yet distinguished further.
- `FUN_20188a54` (wrapped by `FUN_2018713c`, 3 params — the best malloc-shape candidate before checking):
  turned out to be a **callback/wait-object registration** primitive (checks a global "system ready" flag,
  writes a type tag + two stored params into a small record) — not memory allocation.
- `FUN_20186c18`, `FUN_201880c8`, `FUN_20186ce8`/`FUN_20187696` (message-buffer receive-shaped, via
  `FUN_20186f08`) — not examined in enough depth to rule in or out, lowest-priority remaining candidates.

**Found a real, static memory pool, just not its allocator.** Traced the kernel bootstrap
(`kernel_start` → `FUN_20005298` → `FUN_20186d2c` → `FUN_20188574`, the one-time lazy-init routine matching
`R_OS_InitMemManager`'s "if not yet initialised" shape) to `FUN_201876f0` — a genuine **region-descriptor
setup** call (checks 8-byte alignment, writes an end-of-region marker) matching `vPortDefineHeapRegions`'s
per-region logic, called with **static, compile-time constants**: base `0x20416198`, size `0x9f88`
(40,840 bytes). Unlike the chunk4/5 destination table, **this address is a real constant in the image, not
a runtime-populated placeholder** — a genuinely useful, concrete fact. But `references_to` on both the raw
address and the global holding it turn up **nothing else** — no allocator function anywhere in the analyzed
code touches this pool again after its one-time setup. Either the actual allocate/free calls reference it
indirectly (an ID/handle-based lookup, matching real μITRON `get_blk(ID mplid, ...)` semantics — plausible
given task activation above already uses ID-indexed tables, not raw addresses) or they're simply not among
the 19 trampolines checked here.

**Honest conclusion**: this firmware's ITRON-flavored kernel-object layer (tasks, and apparently
queues/message-buffers) leans on **static, compile-time-configured descriptors**, not a general-purpose
runtime heap — consistent with normal real-time embedded practice, but meaning it likely **isn't** what
populates `multi-cpu-images`' chunk4/5 destination-pointer table. That table's populator is probably
application-level code with its own buffer management (or a genuinely different allocator not among these
19 candidates), not this kernel bootstrap layer. **Doesn't (yet) let live/JTAG analysis be postponed** for
that specific question, but the static pool address/size and the trampoline map are solid, reusable facts
for whoever picks this up next — particularly if a stronger malloc-candidate turns up (e.g. via `libpng`'s
required user-malloc callback, confirmed present via `"libpng version 1.6.12"` in strings — PNG decoding
*must* call some allocator, and it would show many more call sites than these narrow kernel-bootstrap
paths, worth checking before further guessing here).

## Found it: the general-purpose `malloc`/`free`/`realloc`, via `libpng` (15th session)

Chased the `libpng` lead from the previous session's dead end. Found the string references for two known
libpng messages (`"a background color must be supplied..."`, `"Can't set both read_data_fn..."`) landing
in code matching `png_set_background`/`png_set_read_fn`/`png_set_write_fn` exactly (fixed struct offsets
`0x1a0`=io_ptr, `0x198`/`0x19c`=read/write_data_fn, `700`=error_fn — a `png_error()`-shaped function
confirmed at `FUN_200d3e14`, complete with libpng's `"#nnnnnn "` error-code-prefix parsing convention).
Traced from there to `FUN_200d494c` (`png_create_read_struct`, allocates a `0x468`-byte struct, sets
`zbuf_size`/`flags` fields) → `FUN_200ce4d0` (`png_create_struct_2`, builds a template on the stack, then
calls the real allocator) → `FUN_200d488c` (`png_malloc`-shaped: allocate-or-`png_error("Out of memory")`)
→ `FUN_200d4678` (**`png_malloc_base`, confirmed exactly**: checks a user-supplied `malloc_fn` at struct
offset `0x3b4` first, PNG_USER_MEM_SUPPORTED-style, falls back to a platform default) → **`FUN_20186230`,
the platform default allocator**.

**`FUN_20186230` is a real, general-purpose `malloc()`.** Lazy-initializes a free list spanning a genuine
**static heap region, `0x20587b64`-`0x205dcb60` (347,132 bytes / ~339 KB)** on first call, then searches it
via `FUN_20186bc8` — a classic first-fit-with-split free-list allocator (block header = `{size, next}`,
8-byte-aligned). **Confirmed general-purpose, not PNG-specific**: 14 call sites total, spread across
completely unrelated code — a large cluster at `0x2007a000`-`0x2007e000`, another at `0x20144xxx`, plus
internal use from `realloc`. Also found its siblings, completing the full triad:
- **`free()` = `FUN_20184b5c`** — textbook address-ordered free-list insertion with coalescing (merges with
  both the previous and next block if adjacent). Its free-list-head global (`DAT_20184bb4`) and `malloc`'s
  (`DAT_20186278`) are two separate literal-pool copies of the *same* address (`0x20390b00`, verified by
  reading both) — correctly shared state, not a bug.
- **`realloc()` = `FUN_20187228`** — found via a call site right next to the `itron_act_tsk` trampoline
  table from the previous session (`0x20187266`); handles the `realloc(NULL, size) == malloc(size)` case
  explicitly by calling `FUN_20186230` directly.

**Does this resolve the [[multi-cpu-images]] chunk4/5 destination-table mystery?** Checked directly:
**no** — `0x2018d224` (that table's address) falls well outside this heap's bounds (`0x20587b64`-
`0x205dcb60`), so it isn't backed by this allocator. That specific structure is still some other kind of
static/reserved buffer, not explained by finding this malloc. But this is still a major, reusable find:
**any future "is this a dynamically-allocated buffer" question in this firmware now has a real answer to
check against** — read the candidate pointer, see if it falls in `0x20587b64`-`0x205dcb60`, and if so this
whole call chain (`FUN_20186230`/`FUN_20186bc8`/`FUN_20184b5c`/`FUN_20187228`) is exactly what produced and
manages it.

## Systematic search for remaining ARM/Thumb disassembly-context bugs (17th session)

User's idea: rather than stumbling on these one at a time, use Ghidra's own analysis-time error markers to
enumerate every candidate at once, then check which are still actually broken before asking for any GUI
fixes. Ghidra auto-creates a bookmark (`type: Error, category: Bad Instruction`) every time its analyzer
hits a disassembly conflict — `annotate.list_bookmarks` surfaces these directly, no guessing needed.

**Enumerated all of them**: 139 total `Bad Instruction` bookmarks across the whole program. 130 carry the
exact phrase `"possibly due to inconsistent context"` — literally Ghidra's own diagnosis of the ARM/Thumb
context-propagation bug already known from `reset_handler`/`swi_handler`/`base_dat_reset_vector_target`
(see [[base-loader]]). Clustering these 130 by address proximity (gap > `0x800` = new cluster) collapses
them to **23 distinct regions** — a single confused function generates many bookmarks, one per flow into
it, not one bug per bookmark. The remaining 9 are 4×`"Unable to resolve constructor"`, 1×`"non-existing
memory"`, 4×`"conflicting instruction/data"`.

**Checked all 32 candidates (23 clusters + 9 others) against `objdump` ground truth, not just the bookmark
list.** This mattered: a bookmark only records that a conflict happened *during* analysis, not that the
*current* disassembly is still wrong — Ghidra can (and mostly did) self-resolve to the correct
interpretation despite the historical conflict. **31 of 32 already match `objdump`'s ARM decode exactly** —
these are stale markers, not live bugs, and not worth any further attention.

**Found exactly one still-genuinely-broken spot**: `0x200054c8`-`0x200054e7` (32 bytes), the source of the
`"non-existing memory"` bookmark at `0x200054d6`. Sits immediately after `reset_handler`'s own `bx lr`
(`0x200054c4`) — a separate function, not `reset_handler` itself. Ghidra currently shows this span as
undefined bytes followed by one badly-misdecoded instruction (`bl 0x20d074da` — a branch target far outside
the entire 10 MB RAM window, an immediate tell). The real ARM decode (verified via `objdump`, both as
straight ARM and cross-checked against forced-Thumb decoding of the same bytes to make sure ARM was
genuinely the better fit) is a small, complete, sensible routine:
```
mrs  r1, CPSR
cps  #0x1f          ; switch to System mode
mov  sp, r0          ; set System-mode stack pointer (from param in r0)
msr  CPSR_c, r1      ; restore original mode
isb  sy
bx   lr
cps  #0x10          ; switch to User mode
bx   lr
```
**A per-CPU-mode stack-pointer setter** — sets up the System-mode SP (and has a User-mode entry point
too), classic early-boot stack initialization, called from somewhere near `reset_handler`/`mmu_init_body`.
Disassembly correctly resynchronizes on its own right at `0x200054e8` (`cps #0x10`, matches `objdump`
exactly), so the broken span is exactly these 32 bytes, nothing more. **Worth the user forcing ARM
disassembly over `0x200054c8`-`0x200054e7` via the GUI** — small, cheap fix, and it's genuine boot-sequence
detail (which mode gets its own stack, and from where) not yet in [[base-loader]] or here.

**Honest bottom line**: this systematic sweep mostly closes out the "how many more ARM/Thumb bugs are
lurking" question rather than opening up new mysteries — 138 of 139 flagged spots are already fine. One
small, real fix remains, and it's a nice, self-contained boot-sequence detail rather than anything touching
the open `chunk4`/`chunk5`/DSP mysteries elsewhere in this project.

## Fixed and confirmed: `set_sys_mode_stack_pointer` / `enter_user_mode` (18th session)

User forced ARM re-disassembly over `0x200054c8`-`0x200054e7` via the GUI. Confirmed clean: every
instruction now matches the `objdump` prediction from the previous session exactly, no more undefined
bytes or garbled branch.

**One small refinement**: `0x200054c8` (`0x00086060`) itself is not part of the new function — it's a
literal-pool constant belonging to the *preceding* function (`FUN_20005458`, a VFP-register-clear/FPSCR-
mask routine that loads it via `ldr r3,[0x200054c8]` as an FPSCR mask), which merely happens to also decode
as a valid-looking `andeq r6,r8,r0,rrx` instruction by coincidence — classic "literal pool sitting right
after a function's `bx lr`" artifact, harmless but worth not misreading as real code. The genuine function
starts at `0x200054cc`.

**Named and typed both halves**:
- **`set_sys_mode_stack_pointer(void *sp_value)`** (`0x200054cc`) — switches to System mode, sets the
  System-mode banked SP to `sp_value` (8-byte aligned), restores the caller's original mode, ISB. Real
  early-boot stack initialization.
- **`enter_user_mode(void)`** (`0x200054e8`, previously `FUN_200054e8`) — switches to User mode and
  returns. **Found its real caller**: `FUN_20186d58` — already known from the very start of this file as
  one of the three calls `FUN_20005298` makes right after `itron_act_tsk` activates the first task
  (`FUN_20186d2c(); itron_act_tsk(...); FUN_20186d58();`). Decompiling `FUN_20186d58` shows it checks the
  current CPU mode and a "scheduler started" flag, and calls `enter_user_mode` specifically when already in
  System mode with that flag clear — **this is the scheduler-start privilege drop**, the actual moment
  execution transitions from privileged boot code into the first task. Ties `set_sys_mode_stack_pointer`/
  `enter_user_mode` directly into the already-documented early-boot call chain rather than leaving them as
  an isolated fix.

Both functions commented (PLATE) and left renamed/typed in the live Ghidra project for future sessions.

## Boot-chain completeness audit (19th session) — traced through to the real first task, one gap identified

User asked "how complete is our understanding of the boot process" while chasing what eventually brings
the DSP out of reset (see [[ic7300-signal-chain]]'s `DRESD` finding). Walked the whole chain end-to-end
against the live Ghidra project rather than trusting prior notes at face value — found and fixed one
analysis artifact, and disassembled a genuinely never-before-analyzed function (the first task's actual
body). Full chain, current state:

1. **Boot ROM / `base.dat`** (flash, XIP) — ✅ solid, see [[base-loader]]: MMU setup, SPI flash bring-up,
   LZSS-decompress the chosen body variant to RAM at `0x20005000`, `VBAR` repoint, jump in.
2. **`body.bin`'s own vector table → `reset_handler`** — ✅ solid: cache/branch-predictor cleanup,
   `mmu_init_body()`, `FUN_2002b878()` (a port-register read/modify/write sequence, not yet individually
   named — minor, low-priority gap), then two indirect calls resolved this session:
   `DAT_200050c4` → `thunk_FUN_200b8690` (a tiny thunk running `FUN_200b848c()`/`FUN_200b8630()` — some
   pre-kernel hardware bring-up, not decompiled further; low priority) and `DAT_200050c8` → **`kernel_start`
   itself** (`0x20005290`) — confirms `reset_handler`'s last act really is handing off into the sequence
   below, closing what was an open item as of last check. Never returns.
3. **`kernel_start` (`0x20005290`)** — ✅ now fully re-verified against the raw ARM listing (it's plain
   ARM code, `blx` calls throughout, cleanly disassembled — no ARM/Thumb confusion here). **Found and
   fixed a Ghidra artifact**: a spurious second `Function` object, `FUN_20005298`, existed starting at
   `kernel_start`'s *second instruction* — not a real function at all, just an analyzer mis-split (PLATE-
   commented at `0x20005298` explaining this, `kernel_start` itself cross-references it). The real,
   single, unbroken sequence, with real literal values pulled directly from the listing (previously only
   named, never dumped):
   ```
   sp = *0x200052b4                  ; = 0x205DCC60 -- the initial kernel boot stack pointer
   run_ctors_and_start_kernel()        ; walks a C++ static-ctor table (0x2017cd14-0x2017cd18,
                                        ; {arg0,arg1,arg2,fnptr} per entry) -- confirms a real
                                        ; C-runtime-init step DOES exist, answering an until-now
                                        ; unasked question ("is there a ctor/BSS-init stage at all?")
   FUN_20186d2c()                       ; kernel/RTOS bootstrap (static heap-region setup, etc.
                                        ; -- already documented above, 14th session)
   r0 = *0x200052b0                     ; = 0x203907C4 -- a runtime-populated descriptor slot
                                        ; (confirmed blank/0xff in the static image, per this
                                        ; file's "Open questions" #3)
   itron_act_tsk(r0, 0)                  ; activate a task -- **correction, 24th session: NOT
                                          ; first_task_entry, see below** -- this slot's real
                                          ; task is still unidentified
   FUN_20186d58()                         ; scheduler-start dispatch -> enter_user_mode() (18th
                                          ; session, privilege drop into the first task)
   b .                                    ; halt loop, unreachable once the first SWI context
                                          ; switch fires
   ```
   **No BSS-zero step was found separately** — worth flagging honestly rather than assuming: either it's
   folded into the ctor-table walk (plausible, some `libgcc`/startup variants do this), or `body.bin`'s
   decompressed image already has BSS pre-zeroed as shipped (this codebase's whole image comes from a
   single LZSS-decompressed blob, not a separate flash-to-RAM copy + zero-fill, so "already zero" is a
   perfectly reasonable outcome here, not a specific gap needing more searching) — not chased further this
   session, low priority.

4. **The first task's actual body — ✅ NEW, disassembled for the first time this session.** The task
   descriptor at `0x2033605c` (`entry_point=0x201871f0|1` (Thumb), `priority=2`, `flags=1`) pointed at an
   address Ghidra had *never analyzed at all* — still raw undefined bytes despite being a live,
   runtime-reached entry point (a genuine analysis gap, same general family as the ARM/Thumb
   disassembly-context bugs elsewhere in this project, though this one is "never disassembled" rather
   than "mis-disassembled"). Created the function (`first_task_entry`) and decompiled it — a clean,
   generic **ITRON/FreeRTOS message-dispatch loop**, not itself the hardware-init code:
   ```
   loop:
     msg = queue_receive(*puRam20187224, INFINITE)     ; FUN_20186de4 (itron trampoline) ->
                                                         ; FUN_20186c74, a real ring-buffer-backed
                                                         ; queue-receive implementation
     if status != RECEIVED: retry
     handler = msg_dispatch_lookup_trampoline(msg.param) ; 0x2018711c -> resolve_and_invoke_msg_callback,
                                                          ; which validates the message record
                                                          ; (validate_msg_record), checks a
                                                          ; "has-registered-callback" flag, and
                                                          ; resolves the callback pointer
     if handler != NULL: handler(msg.param)
   ```
   This is a real, previously-undocumented piece of the boot picture: **the first task isn't the hardware-
   init code itself — it's a generic dispatcher that waits for messages and routes them to registered
   handlers.** `*puRam20187224` (the queue handle) is itself runtime-populated (holds `0x203907d8` at the
   point checked), consistent with everything else in this codebase that needs a fresh per-boot system
   table.

   **Correction (24th session)**: the text above previously implied `first_task_entry` is activated by
   `kernel_start`'s own `itron_act_tsk(r0, 0)` call (step 3). **That's wrong.** Prompted by a direct question
   ("did we miss any tasks?"), checked `references_to` on `FUN_201888f4` (`itron_act_tsk`'s real inner
   function) directly, not just on the `itron_act_tsk` trampoline — found exactly 2 callers: the trampoline
   itself, and `FUN_20188574` (the kernel bootstrap's own lazy-init routine, called from `FUN_20186d2c`,
   i.e. **earlier** in `kernel_start`'s sequence than its own `itron_act_tsk` call). `FUN_20188574` calls
   `FUN_201888f4` **directly, bypassing the trampoline entirely** (it already runs in a privileged context,
   so it skips the trampoline's mode-check/SWI-trap logic) — with argument `0x2033605c`, confirmed by
   reading the literal directly: **this is `first_task_entry`'s own descriptor.** Same function also
   creates, in the line right before, the message queue `first_task_entry` waits on (`FUN_20188650`,
   writing the new queue handle to `0x203907d8` — the exact address `*puRam20187224` resolves to at
   runtime, confirmed by reading both literals) — a clean, closed loop: **`FUN_20188574` both creates
   `first_task_entry`'s queue and activates `first_task_entry` itself, in that order, before `kernel_start`
   reaches its own `itron_act_tsk` call.** `kernel_start`'s own call therefore activates some *other*,
   still-unidentified task via the runtime-populated slot `0x203907C4` — genuinely open, not
   `first_task_entry` as previously written. This also means the "11 call sites" count from the 21st
   session (verified exhaustively for calls to the *trampoline*) was never claimed to cover direct
   inner-function calls — checked that gap now too: `FUN_201888f4` has only the 2 callers just described,
   so no further direct-call activations are being missed.

5. **The still-open gap**: `FUN_2002b29c` (the cold-boot-vs-power-state dispatcher that leads to
   `FUN_2002afc0`'s hardware init — `port_bulk_gpio_init_pass2`, the `DRESD`/DSP-reset write, etc. — see
   [[ic7300-signal-chain]]) has **zero direct callers anywhere in `body.bin`**. Given the dispatch
   mechanism just found in step 4, the obvious reading is that it's registered as a callback and reached
   through exactly this message-dispatch loop, not called directly — but **which message ID reaches it,
   and who posts the very first message that kicks off the rest of the boot sequence, hasn't been found
   yet.** This is now the concrete, well-scoped next step for "how does execution get from the scheduler
   starting to real hardware init running" — and, per the reason this audit started, it's also the most
   likely place to eventually find whatever (if anything, in software) releases the DSP from reset.

**Honest completeness verdict**: the chain from power-on through to the scheduler running its first task
is now solid and gap-free (steps 1-4). The one real, unresolved link is step 5 — a classic "callback
registered somewhere, dispatched by ID, static analysis can't easily enumerate the ID→handler table
without either finding the registration call sites for every handler or getting live/JTAG visibility into
the queue's actual traffic." Two small, low-priority loose ends noted along the way (`FUN_2002b878`'s
purpose, and confirming what `DAT_200050c4`/`DAT_200050c8` point at) — neither blocks the picture above,
both cheap to close out if picked up.

## `FUN_2002b29c`'s real caller found and confirmed (20th session)

Followed up on step 5 above. **`references_to` was blind here for the same reason it's been blind
elsewhere in this project**: the caller was never disassembled by Ghidra at all, so no xref existed to
find. Fell back to the project's established `objdump`-ground-truth technique (`arm-none-eabi-objdump -D
-b binary -m arm --adjust-vma=0x20005000`, plain ARM mode, over the full `body.bin`) and grepped for
`2002b29c` as a branch target across the whole image — found a real `bl 0x2002b29c` at `0x2003bb70`,
inside a small, complete, sensible-looking ARM function:

```
2003bb48: blx 0x201870ac      ; call, store result into *0x2039020c
2003bb54: mov r4, #0
2003bb58: ldr r5, [0x2039030e]; ...
2003bb5c: strb r4, [r5]        ; *0x2039030e = 0
2003bb60: mov r7, #1
2003bb64: ldr r6, [0x20390311]
2003bb68: strb r4, [r6]        ; *0x20390311 = 0        <- loop target
2003bb6c: bl 0x20062c64         ; (probably a wait/yield primitive, not yet examined)
2003bb70: bl 0x2002b29c          ; *** the call we were chasing ***
2003bb74: strb r7, [r5]          ; *0x2039030e = 1
2003bb78: b 0x2003bb68            ; loop forever
```

This loop is entered via an unconditional jump (`b 0x2003bb48`) from `0x200b950c`, which is itself the
tail of a function starting around `0x200b94e8` that — per the same raw-disassembly reading — writes two
entries into what looks like a small ID-indexed handler table (via a bounds-checked "`table[id] = ptr`"
helper at `0x200b9490`: entry `id=0 -> 0x20005960`, entry `id=0x86 -> 0x200059b4`), then executes `svc
0x1` (a different SVC immediate than the usual `SWI(0)` reschedule trap — matches this file's earlier
note about a separate, narrow SWI-immediate-indexed table with "only one real entry"), then falls straight
into the loop above.

**Confirmed by the user forcing ARM disassembly via the GUI over the two affected ranges** (same fix as
`reset_handler`/`swi_handler`/`set_sys_mode_stack_pointer` before) — both now decompile cleanly and match
the hand-derived reading exactly, no surprises:

- **`sys_monitor_task_entry`** (`0x200b94e8`, renamed from the placeholder `sys_monitor_task_setup_probe`)
  — a real task, statically activated via the descriptor at `0x20361318`
  (`{entry_point=0x200b94e8, priority=3, flags=1, stack_size=0x800}`):
  ```c
  FUN_200b9490(0, DAT_200b968c);      // handler-table[0]    = 0x20005960
  FUN_200b9490(0x86, DAT_200b9690);   // handler-table[0x86] = 0x200059b4
  software_interrupt(1);               // SVC #1 -- the "one real entry" in the separate
                                        // SWI-immediate-indexed table this file's "Confirmed:
                                        // a real, ITRON-shaped preemptive kernel" section
                                        // already documents (base+bound via 0x20184850)
  sys_monitor_task_loop();              // tail-call, never returns
  ```
- **`sys_monitor_task_loop`** (`0x2003bb48`, renamed from `sys_monitor_task_loop_probe`) — the task's main
  body, confirmed as a genuine unconditional loop:
  ```c
  do {
      select_active_slot_resources();  // FUN_20062c64 -- re-checks the "SX3765 V1.00-003"
                                        // literal (the SAME string base.dat's own boot-time
                                        // A/B slot picker checks, see [[base-loader]]) and
                                        // refreshes a couple of resource-pointer pairs
                                        // accordingly -- an application-level echo of the
                                        // boot loader's own slot-selection logic, not
                                        // previously connected to anything at this level
      FUN_2002b29c();                   // the cold-boot/power-state dispatcher itself
  } while (true);
  ```
  (`FUN_201870ac()` at the loop's top, which the earlier hand-reading flagged as an unknown "wait/yield"
  call, turned out to be trivial: just the usual kernel-context check + `SWI(0)` trap if not privileged,
  no actual wait — so `FUN_2002b29c` really is called **unconditionally, every single loop iteration**,
  not gated on any queue/message content.)

**Net result**: `FUN_2002b29c` — and everything downstream of it (`FUN_2002b1c8`, `FUN_2002afc0`,
`port_bulk_gpio_init_pass2`, the `DRESD`/DSP-reset write — see [[ic7300-signal-chain]]) — runs inside its
own small, dedicated, statically-activated **system monitor task**, not via the message-dispatch loop
`first_task_entry` implements.

**Update, 2026-08-29 (new session)**: `FUN_2002b29c` turns out to be more central than this entry's own
Ghidra plate comment (still saying "which message ID reaches it isn't found yet" — stale, not updated after
this session resolved it) suggests. It's also the direct caller of both halves of a newly-found
firmware-update-restart marker mechanism — `fup_autoend_marker_check_and_clear` near its start,
`fup_autoend_marker_write` (via `FUN_20029ca4`) near its end — found by extending Ghidra's memory map to the
RZ/A1H's real 10 MB on-chip RAM extent. Full writeup, since it's really a firmware-update-thread finding,
in [[firmware-update]]'s new `"Fup_AutoEnd_3765"` section.

## Chasing the two remaining loose ends (21st session)

**Loose end 2 resolved at the mechanism level: `FUN_200b9490` is a generic, ~50-call-site-wide event/ISR
handler registration primitive, not anything specific to the system monitor task.** Renamed
`register_event_handler(event_id, handler_ptr)` — bounds-checked write into a global `id`-indexed table
(bound `DAT_200b9684`, table base `DAT_200b9688`). `references_to` turned up **49 call sites** (with more
beyond the first page) spread across the entire firmware — including, tellingly, the already-documented
front-panel UART init (`FUN_20036ee8`, registers IDs `0xe9`-`0xec` alongside `FUN_200b83d0`/
`FUN_200b8244`/`FUN_200b8308`/`FUN_200b8328` — the *same* generic RTOS event-flag utilities this project
already found gating the front-panel driver and the `chunk4`/`chunk5` ring-buffer consumer, see
[[multi-cpu-images]] and [[ic7300-signal-chain]]). This is clearly the shared event/ISR-dispatch
infrastructure underlying a large fraction of this firmware's driver architecture — `sys_monitor_task_entry`
registering IDs `0`/`0x86` is just two more ordinary entries in the same table, nothing exotic. Sanity-
checked one of the UART's own registered handlers (`0x20036c68`, target of `DAT_200375ac`) — it's real,
sensible ARM code (`stmdb sp!,{r3,r4,r5,r6,r7,lr}`, a normal handler prologue) that **also isn't yet
defined as a full Ghidra `Function`**, for the same structural reason as our two targets: reachable only
through this table, invisible to call-graph-based function discovery. This substantially de-risks the
earlier worry about `0x20005960` specifically — it's very likely just an ordinary small handler in this
same widespread pattern, not something uniquely dangerous to disassemble; still not force-fixed this
session (no new information changed the specific "sits right next to `swi_handler`'s literal pool" caution
from before), but the risk read is now better-calibrated: low, not "genuinely uncertain."

**Loose end 1, exhaustively checked, ends in a real (not lazy) static-analysis dead end.** Cross-validated
three independent ways that `itron_act_tsk` (`0x20187044`) has **exactly 11 real call sites in all of
`body.bin`** — Ghidra's own `references_to`, an `objdump` ARM-mode grep, and an `objdump` Thumb-mode grep
all agree on the same 11 addresses, no more. Checked every single one's first argument: none resolves,
statically, to the system monitor task's descriptor (`0x20361318`) — most are direct `DAT_` literals
pointing at a *different* cluster of descriptors (`0x2019 88xx`-`0x2019 89xx` range, several distinct
application tasks including the UI/display task `FUN_2007ef5c` and one more at `0x200b9c00`), one is
`kernel_start`'s own single-purpose runtime-populated slot (`0x203907C4`, already known to be blank in the
static image), and one (`FUN_2007ea68`/`thunk_FUN_2007ea68`) takes a caller-supplied pointer whose own
caller **also has zero references anywhere, in either ARM or Thumb disassembly** — the same invisible-
caller situation `FUN_2002b29c` was in before the GUI fix, except here there's no `bl`/`blx` instruction
anywhere in the image to even point at (checked via the same `objdump` grep technique, clean negative).
**Honest conclusion**: this task's activation is reached through either a computed/register-indirect branch
(not a plain immediate `bl`, so invisible to text-based disassembly search entirely) or a genuinely
different, not-yet-identified creation primitive — not a disassembly-context bug like the one that blocked
`FUN_2002b29c`'s caller, and not fixable by the same "force ARM disassembly at address X" technique, since
there's no single address to fix. Matches this file's own long-standing, already-accepted position that
task/TCB activation is a real static-analysis dead end elsewhere too (see "Open questions" #3 above) —
correctly a low-priority loose end, not worth further static effort; would resolve immediately with live
JTAG visibility into the one dynamic call site.

This closes the "boot-chain completeness audit" section's one open gap for practical purposes: the full
path from power-on through the scheduler starting, into the system monitor task, into `DRESD` being
driven low, is now traced end-to-end.

## Full boot-time task catalog (23rd session) — answering "have we looked at all tasks?"

Answer going in: **no** — only 3 of at least 11 statically-locatable tasks had been examined
(`first_task_entry`, the UI/display task, `sys_monitor_task_entry`). Enumerated the rest properly.

**Every `itron_act_tsk` call site found (11 total, exhaustively confirmed in the 21st session via 3
independent methods — see above)**, each with its task descriptor read directly from RAM
(`{entry_point, priority, flags, stack_size}`, same 16-byte shape throughout):

**Table last brought current 2026-08-29 (much later session)** — the version below reflects every
rename/retraction from the 25th/26th/29th sessions (see the sections following it); if you're
reading an old copy of this file, the version that follows is the one to trust.

| Caller | Descriptor | Entry point (current name) | Priority | Stack | Status |
|---|---|---|---|---|---|
| `FUN_20188574` (kernel bootstrap, direct inner-function call, **not** a trampoline call — see the 24th-session correction below) | `0x2033605c` | `first_task_entry` (`0x201871f0`) | 2 | 0x320 | ✅ generic ITRON/RTOS message-dispatch loop |
| `kernel_start` (`0x200052a4`) | `0x203907c4` — **still genuinely unidentified**, still blank/`0xFF` in the static image | ? | ? | ? | ❌ open — real task, unknown identity, needs live JTAG |
| `FUN_200096c8` (`0x200096f0`) | `0x201988ec` | `status_poll_task_200095d8` | **-2** | 0x400 | ✅ real body confirmed (26th session, GUI ARM-disasm fix) — polls a status byte, dispatches to small helpers; purpose not identified |
| `FUN_2001439c` (`0x200143b8`) | `0x201988fc` | `periodic_poll_task_20014384` | 0 | 0x800 | ✅ confirmed — trivial `itron-trampoline-delay(5) → sample → store` loop |
| `FUN_2001627c` (`0x2001631c`) | `0x20016800` | `queue_driven_task_2001745c` | 1 | 0x2000 (largest stack in the catalog) | ✅ confirmed — queue-driven (`FUN_20186de4`), two-state message dispatch + a flag-toggle side effect (`FUN_200c6374`); purpose not identified |
| `FUN_20027740` (`0x200277f0`) | `0x2002784c` | `sd_menu_dispatch_task` | 0 | 0x1800 | ✅ **fully resolved** — the SD-card operations menu's central 42-case dispatcher; case `0xb` calls `firmware_update_main` directly, confirming the update flow starts from routine SD-menu interaction, nothing more exotic |
| `cold_boot_hw_init` (`0x2002b02c`, renamed from `FUN_2002afc0`) | `0x2019889c` | `FUN_2007ef5c` (the UI/display task — entry point itself never renamed) | — | — | ✅ examined — allocates screen objects, runs a message loop |
| `FUN_2006c4a8` (`0x2006c584`) | `0x201988cc` | `audio_buffer_task_2006bb58` | 0 | 0x800 | ✅ confirmed real state machine — ring-buffer wraparound arithmetic found; leaning circular audio buffer manager (plausibly SD-card WAV record/playback), not fully confirmed |
| `FUN_2006c4a8` (`0x2006c594`, **same caller as above — spawns 2 tasks together**) | `0x201988dc` | `audio_buffer_task_2006c2c4` | 0 | 0x800 | ✅ confirmed real state machine — same subsystem as above, shares state at `0x2006c3d4` |
| `thunk_FUN_2007ea68` (`0x2007ea84`) | *dynamic, caller-supplied* | *unresolved* | — | — | 🟡 **mechanism traced, peripheral identity still open, 2026-08-29 (much later session)** — an initial "USB subsystem" guess was checked against the real RZ/A1H manual and retracted; see the section below |
| `FUN_200aa5d4` (`0x200aa5c8`) | `0x2019890c` | `bmp_capture_task` | **-1** | 0x1000 | ✅ **fully resolved** — the BMP screen-capture-to-SD-card feature (real `BITMAPFILEHEADER`/`BITMAPINFOHEADER` construction) |
| `FUN_200b995c` (`0x200b999c`) | `0x201988ac` | `sdcard_file_rpc_dispatch_task` (renamed **twice**: `task_probe_200b9c00` → `civ_command_dispatch_task` (wrong guess) → `sdcard_file_rpc_dispatch_task`, see the 2026-08-29 "civ_command_dispatch_task retraction" section) | 1 (highest priority in the catalog) | 0x1800 | ✅ **fully resolved, then corrected** — **not** CI-V; a generic internal SD-card file-access RPC service (open/read/write/close/rename/list), dispatched through a function-pointer table by command ID |
| *(no direct call site found — genuine static-analysis dead end, not yet fixed)* | `0x20361318` | `sys_monitor_task_entry` (`0x200b94e8`) | 3 | 0x800 | ✅ examined — runs the `cold_boot_hw_init` chain (`DRESD`/GPIO init); its own **caller**, `sys_monitor_task_loop` (`0x2003bb70`), *is* known — called unconditionally every iteration by `FUN_2002b29c` — but what activates `sys_monitor_task_entry` itself remains unresolved |

**Bottom line: 8 previously-unexamined tasks found, and every single one hits some form of disassembly
trouble** — either Ghidra's own explicit "Bad Instruction"/garbage-decompile pattern (6 of 8), or (more
concerning) a **silent wrong decode with no error at all**, caught only by cross-checking against
`objdump` (confirmed for 2 of 8 — `0x200095d8` and `0x20014384` — not yet checked for the rest). This is a
substantially bigger batch than the earlier "1 genuinely broken spot out of 139 bookmarks" sweep found —
because, like `first_task_entry` and `sys_monitor_task_entry` before them, **these addresses were never
touched by Ghidra's auto-analysis at all** (no direct caller in the static call graph → no bookmark ever
created → invisible to the bookmark-based sweep method used in the 17th session). Left all 8 as
placeholder-named (`task_probe_<address>`), un-renamed `Function` objects with this status — **don't trust
any of their current decompiled bodies**.

**Superseded, 26th session (see below): all 8 were subsequently GUI-fixed and now decompile cleanly** —
this "don't trust the decompile" warning and the `task_probe_<address>` placeholder names are historical,
not current. The table above already reflects the final, correct state; read the "All 8 remaining tasks
resolved cleanly" section below for the full resolution before assuming anything in this paragraph still
applies.

## Going through the new tasks via `objdump` ground truth, no GUI fix yet available (25th session)

Rather than wait for each address to get the GUI fix, read every remaining task's real ARM disassembly
directly via `objdump` (the established, trustworthy fallback used throughout this project) to classify
them without depending on Ghidra's decompiler at all.

**`bmp_capture_task` (`0x200aa580`) — fully resolved, no disassembly issue here at all.** Turned out
`0x200aa580` itself decompiles perfectly cleanly (Ghidra was never confused about *this specific address*
— the garbage-decompile symptom reported earlier came from creating the `Function` boundary right at the
task entry before checking whether the entry instruction itself was even part of the problem; here it
wasn't). Body is a trivial infinite loop calling two already-clean functions:
```c
loop:
    bmp_capture_signal_done();   // FUN_200aa548 -- signals a queue/semaphore
    bmp_capture_write_file();    // FUN_200aa3c0 -- see below
```
`bmp_capture_write_file` (`FUN_200aa3c0`) is unambiguous: it builds a real **Windows BMP file** —
constructs a 14-byte `BITMAPFILEHEADER` (magic `"BM"` = `0x424d`, file-header size field = `54` =
`0x36`) immediately followed by a 40-byte `BITMAPINFOHEADER` (`biSize` = `40` = `0x28`, standard fields
including a 24-bit-depth-shaped value), then calls two more functions to actually write pixel data and
polls for completion before signalling done. **This is the IC-7300's screen-capture-to-SD-card feature**
— renamed and PLATE-commented in Ghidra (`bmp_capture_task`/`bmp_capture_write_file`/
`bmp_capture_signal_done`), no GUI fix needed.

**The `FUN_2006c4a8` pair (`0x2006bb58`/`0x2006c2c4`) — real shape confirmed, purpose only partially
pinned down.** Both are genuine ARM state-machine tasks (not garbage) reading a state byte from a **shared**
global struct at `0x2006c3d4` (`+4` for one task, `+5` for the other) and jumping through a
`addcc pc,pc,r0,lsl#2` table — 9 states for the first, 11 for the second. Their shared setup functions
(`FUN_2006c45c`/`FUN_2006c410`, already cleanly analyzed, called once before either task starts) initialize
near-identical 0x1a-byte descriptor structs — `{ready=0, ready=0, buf_size=0x40, count=0, mode=3,
sentinel=-1, 0, tag_byte, tag_byte}` — differing only in the last two tag bytes (`0x20`/`0x40` for one,
`0x60`/`0x60` for the other). One of the first task's states calls `FUN_2006bc84` → `FUN_200bc6a4`, **the
same generic "read N bytes from an open file" primitive `firmware_update_main` uses for SD-card reads** —
a real, if partial, clue. **Two plausible readings, not settled either way**: the `0x40`-byte chunk size
matches both a classic SD/FAT sector-adjacent buffering size *and* a USB full-speed endpoint max-packet
size — don't over-read the tag bytes as confirming either. Given the confirmed file-read call, buffered
SD-card I/O (plausibly the WAV recorder/player, which the IC-7300 has) is at least as well-supported as a
USB-endpoint-pair guess — recorded as open rather than asserting the more "interesting"-sounding option.

**`0x20027528` — real code, the largest state machine found this session (42 states, `cmp r0,#0x29`),
purpose not yet classified.** Same general shape as the pair above (calls `FUN_20186f60`, zeroes fields in
a per-task struct first) but substantially bigger — worth a dedicated look on its own before guessing what
it is.

**`0x2001745c` — real code, not yet classified.** Calls `FUN_2017d454` first, conditionally
`FUN_20186e68` (a different itron-cluster trampoline than the `FUN_20186f60`/`FUN_20186e98` pair seen
elsewhere), and reads/writes small structs before its own dispatch. Has the largest stack of any task
found (`0x2000` = 8192 bytes) — worth noting as a hint toward something with deep call chains or large
local buffers.

**`0x200095d8`/`0x20014384` — real bodies now confirmed via `objdump` (already noted last session), still
not classified beyond "periodic/loop-driven, calls into the itron trampoline cluster".** `0x20014384`'s
loop (`blx 0x20186d0c` with `r0=5`, `bl 0x20015628`, store result, loop) reads as a genuine
"do-something-every-5-ticks" polling task; `0x200095d8`'s body is longer and not fully read yet.

**Status after this session**: 1 of 8 fully resolved (`bmp_capture_task`), 2 of 8 have their real shape
confirmed but purpose only partially pinned down (the `FUN_2006c4a8` pair), 1 of 8 confirmed real but
uncharacterized (`0x20027528`, the biggest one), 3 of 8 confirmed real but not yet deeply read
(`0x2001745c`, `0x200095d8`, `0x20014384`), and `0x200b9c00` unchanged from last session (mixed
garbage/real, not re-checked this pass). The GUI ARM-disassembly fix would still help all of these decompile
properly in Ghidra, but per `bmp_capture_task`'s example, `objdump` alone is enough to make real progress
without waiting for it.

**Two priorities for next time**:
1. **Force ARM disassembly via the GUI** over all 8 new addresses (same fix pattern used successfully for
   `sys_monitor_task_entry`/`sys_monitor_task_loop` in the 20th session) before re-examining any of them —
   given the silent-wrong-decode risk demonstrated here, don't trust a "clean" decompile without an
   `objdump` cross-check either.
2. **`FUN_2006c4a8` is the most interesting lead**: it's the only caller spawning *two* tasks together
   (`0x2006bb58`/`0x2006c2c4`), and its own setup work (clearing a 220-byte buffer, a distinct 8-entry ×
   24-byte table, calls to `FUN_2006c45c`/`FUN_2006c410`) has the shape of a real paired
   producer/consumer or client/server subsystem — worth checking first once the disassembly is fixed.

Also worth remembering: the descriptor's `priority` field takes small **negative** values in three cases
(`-2`, `-1`, and (indirectly, `first_task_entry`'s own activation path uses a runtime-populated slot, not
checked for sign) — `FUN_201888f4` (`itron_act_tsk`'s real inner function) explicitly allows priority in
`-3..3`, confirmed already in this file's very first section — so negative priorities are a real, valid,
used range in this firmware, not a sign of a misread field.

**Follow-up (24th session) — user asked "did we miss any tasks?", and yes, in a specific way**: not a
missing *task* (all 12 rows above were already in the catalog), but a wrong *attribution* — `kernel_start`'s
own `itron_act_tsk` call had been miscredited as activating `first_task_entry`, when it actually activates
a genuinely separate, still-unidentified task (see the corrected boot-chain sequence and the table above).
Caught by checking `references_to` on `itron_act_tsk`'s *inner* function directly (`FUN_201888f4`) rather
than only on the public trampoline — this also confirmed there's exactly one such "direct, trampoline-
bypassing" activation in the whole image (inside the kernel bootstrap, for `first_task_entry`), so no
*additional* hidden activations of that kind are being missed either. **Net effect: the task count actually
went up by one** — `kernel_start`'s own slot is a real 12th/13th task (on top of the dynamic
`thunk_FUN_2007ea68` case), just with its identity still unknown, exactly like that other one.

## All 8 remaining tasks resolved cleanly — the user had already done the GUI fixes (26th session)

Went the `objdump`-ground-truth route in the 25th session without re-checking whether Ghidra's decompiles
had changed — they had. **The user had already forced ARM disassembly over all 8 remaining addresses**;
every one now decompiles cleanly, no garbage, no silent-wrong-decode. Re-examined all of them properly.
Two genuinely significant finds:

**`sd_menu_dispatch_task`** (`0x20027528`, renamed from `task_probe_20027528`) — the big 42-case dispatcher
turns out to be the **SD-card operations menu's central task**, driven by a command-ID field read from a
shared struct after each queue-wait:
```c
switch (cmd_id) {
    case 0xb: iVar2 = firmware_update_main();   // *** confirmed direct call ***
    case 0xc/0xd/0x11/0x15/0x17-0x28: ~20 distinct FUN_2002xxxx handlers
      (format, save/load settings, memory-keyer file ops, etc. — not
      individually identified)
    ...
}
```
This is a genuinely important, concrete confirmation: `firmware_update_main` is invoked as one command
among many from this ordinary SD-card-menu task, not from any special/separate path — useful context for
anyone picking the `chunk4`/`chunk5` mystery back up, since it confirms the whole update flow starts from
routine user-menu interaction on this one task, nothing more exotic.

**`sdcard_file_rpc_dispatch_task`** (`0x200b9c00`, renamed from `task_probe_200b9c00`, then from
`civ_command_dispatch_task` — **see the 2026-08-29 "civ_command_dispatch_task retraction" section near the
end of this file for the full story**) — a structured command-protocol handler: waits on a queue for a
command ID (`FUN_20186de4`, the same queue-receive primitive `first_task_entry` uses), reads a framed byte
sequence one byte at a time via a retry loop until the accumulated length matches the expected ID, then
**invokes the command through a function-pointer table indexed by that ID**
(`(**(code**)(g_file_rpc_handler_table_ptr + id*4))(...)`), and waits for completion before looping. This
byte-framed, opcode-indexed shape originally looked like a plausible CI-V command processor (hence the old
name), but turned out on full inspection to be a generic internal SD-card file-access RPC service
(open/read/write/close/rename/list), unrelated to CI-V — not confirmed by any CI-V-specific evidence, and
now positively disconfirmed by cross-checking its full handler table against the real thing.

**The `FUN_2006c4a8` pair** (`audio_buffer_task_2006bb58`/`2006c2c4`) — confirmed real state machines
sharing state at `0x2006c3d4`. Went one level deeper into their sub-handlers this session:
`FUN_2006b99c` does position/seek-style arithmetic and calls `FUN_2006ad30`; other sub-calls show buffer-
position math wrapping against a size field at `DAT_2006c404+0x30` — a classic ring-buffer wraparound
shape. **Leaning towards a circular audio buffer manager (plausibly the SD-card WAV record/playback
feature)** rather than the USB-endpoint-pair guess floated last session, though still not fully confirmed
either way — recorded as the better-supported of the two readings, not as settled fact.

**The smaller three** (`status_poll_task_200095d8`, `periodic_poll_task_20014384`,
`queue_driven_task_2001745c`) — all confirmed real, none deeply chased for *purpose* this session:
- `periodic_poll_task_20014384` matches last session's `objdump` prediction exactly: a trivial
  `itron-trampoline-delay(5) → sample → store` loop.
- `status_poll_task_200095d8` polls a status byte and dispatches to a handful of small helper calls —
  purpose not identified.
- `queue_driven_task_2001745c` (largest stack in the catalog, `0x2000`/8 KB) is genuinely queue-driven
  (same `FUN_20186de4` primitive again) with a two-state message-type dispatch and a flag-toggle side
  effect (`FUN_200c6374`) — purpose not identified, but the large stack is a hint worth remembering if this
  gets picked up again.

**Every task in the catalog is now either fully examined or has a real, disassembly-confirmed body** —
this closes out the "have we looked at all tasks" thread from the 23rd/24th sessions structurally (all
bodies are real code now, nothing left showing garbage), even though a few purposes remain open questions
rather than disassembly problems. The two still-genuinely-unresolved *identities* are `kernel_start`'s own
mystery task (`0x203907C4`) and the fully-dynamic `thunk_FUN_2007ea68` case — both need live/JTAG
visibility, not more static reading, per the reasoning already laid out earlier in this file.

**Follow-up: does any catalogued task touch the DSP or `DRESD` directly? No.** Checked systematically:
- `DRESD` (`P2_6`): the exhaustive literal-pool search in [[ic7300-signal-chain]] already established only
  `port_bulk_gpio_init_pass1`/`pass2` ever reference the whole P2 register block — and those are only
  reached via `sys_monitor_task_loop → FUN_2002b29c → FUN_2002b1c8/FUN_2002afc0`. **`sys_monitor_task_entry`
  remains the only task that touches `DRESD`**, exactly as already documented — none of the newly-examined
  8 tasks add to this.
- **DSP-adjacent hardware** (SSIF0/1 audio-DMA registers, RSPI2): checked `references_to` on the SSIF/DMAC
  transfer function (`FUN_200b5dc0`/`FUN_200b5cdc`) — all 6 callers sit in the `0x200b1xxx`-`0x200b7xxx`
  driver cluster (reached via `FUN_200b0f68`'s case `2`, i.e. through the same ISR/event-handler mechanism
  as `rspi2_transmit`, not from inside any application task's own code). **None of the 12 catalogued tasks
  call into SSIF or RSPI2 driver code directly** — that hardware is touched only from the ISR/event-handler
  layer sitting below the task layer.
- `audio_buffer_task_2006bb58`/`2006c2c4`: their own globals (`DAT_2006c3d4`, `DAT_2006c404`, etc., all read
  and confirmed this session) resolve to **plain RAM addresses**, not hardware registers — these two tasks
  manage buffers only, with no direct register-level touch found. If they really are the WAV
  record/playback subsystem (still unconfirmed), any actual DSP/SSIF interaction would happen one layer
  further down, through the same shared event/queue mechanism `FUN_200b0f68` drains — not visible in these
  two tasks' own code.
- **The one real DSP connection at the *task* level**: `sd_menu_dispatch_task`'s case `0xb` calls
  `firmware_update_main`, whose "3 extra chunks" mechanism (`FUN_20025044` → the `0xb0`/`0xe2`-tagged ring
  buffer) is [[multi-cpu-images]]'s standing hypothesis for how **DSP Program/DSP Data firmware** actually
  reaches its destination during an update — but that ring buffer's real consumer is still not found (RSPI2/
  SSIF-audio/front-panel-UART were ruled out last session). So the honest answer is: **one task
  (`sd_menu_dispatch_task`) is the trigger point for the one mechanism suspected of reaching the DSP, but
  no task's own code — including that one — has been shown to touch DSP hardware directly.**

## `civ_command_dispatch_task` retraction, full CI-V transport confirmation (2026-08-29, 29th session)

User's explicit ask this session: dig into `civ_command_dispatch_task` (`0x200b9c00`) and see if it exposes
any publicly undocumented CI-V commands, per the 4-step plan recorded at the end of the previous session's
entry. Worked all 4 steps. **Bottom line: this task is not the CI-V command processor at all** — renamed to
`sdcard_file_rpc_dispatch_task`. The real CI-V transport, separately, is now proven at the code level (not
just pins). Both results below; the task's own Ghidra plate comment carries the same summary.

### Step 1 — transport confirmed at the code level, not just pins

Traced `sdcard_file_rpc_dispatch_task`'s own byte source: it drains a ring buffer (`DAT_200ba16c`) via
`file_rpc_queue_pop_byte` (renamed from `FUN_200b972c`). The only function that ever *pushes* into that
ring buffer is `file_rpc_queue_push_byte` (renamed from `FUN_200b96c4`), and — see Step 2 — that push path
turned out to be purely internal/software, not hardware-driven.

Separately, and this part is a real, solid confirmation: found SCIF0's real interrupt-driven receive path
and it **does** implement genuine CI-V byte framing.
- RZ/A1H manual (`REN_r01uh0403ej0600_rz_a1h_MAT_20210129-2931443.pdf`, port function tables) confirms
  `P6_9`/`P6_10`'s alt-functions are `TxD0`/`RxD0` — **SCIF channel 0**, register base `0xE8007000`
  (`SCSMR_0`..`SCEMR_0`, `SCFRDR_0` receive-data register at `+0x14`). This is the exact pin pair the user
  transistor-level-traced to CI-V (`CTXD`/`CRXD`, see [[ic7300-signal-chain]]).
- `scif0_civ_driver_init` (renamed from `FUN_20010c68`) configures SCIF0's registers and calls
  `register_event_handler(0xdf, ...)` / `(0xdd, ...)` / `(0xde, ...)` — the ISR-registration primitive
  documented earlier in this file (`FUN_200b9490`, 49+ call sites). The registered handler pointer
  (`DAT_200115ec`) resolves through a 4-byte jump stub to `scif0_civ_rx_isr` (renamed from `FUN_20010b6c`),
  confirmed by direct disassembly at `0x20010c64` (`b 0x20010b6c`).
- `scif0_civ_rx_isr` reads `SCFRDR_0` (channel-base `+0x14`, i.e. literally `0xE8007014` for this
  statically-bound channel-0 instance — confirmed the channel context global `DAT_200115dc` holds the raw
  image value `0xE8007000`) and calls `civ_frame_rx_statemachine` (renamed from `FUN_2001099c`).
- `civ_frame_rx_statemachine` is unambiguously a CI-V frame parser: `param_1==0xFE` sets frame-sync state;
  at frame position 1 it compares the byte against `*(byte*)(DAT_200115d4+0x59)` (the radio's own CI-V
  address, with a broadcast-mode flag at `+0x5a`) and aborts the frame on mismatch — genuine CI-V
  destination-address filtering; `param_1==0xFD` (with length ≥4) copies the whole frame body into a
  driver-owned buffer (`DAT_200115c8`) and sets a "frame ready" flag. The TX-side sibling (`FUN_200110a8`,
  not renamed) explicitly writes two `0xFE` preamble bytes when building outgoing frames, matching CI-V's
  two-byte preamble exactly.
- **Exhaustively searched for who reads `DAT_200115c8`'s "frame ready" flag and forwards the parsed command
  byte onward** (the natural next link, which would either confirm or refute that
  `sdcard_file_rpc_dispatch_task` is fed by real wire traffic). All 4 direct readers of that address stay
  inside the same low-level SCIF0 driver file (`0x20010xxx`-`0x20012xxx`); none reach
  `sdcard_file_rpc_dispatch_task`'s queue or ring buffer, nor any other task-level dispatch found this
  session. **Genuine open item, not resolved**: the real consumer of completed CI-V frames — i.e. the actual
  frequency/mode/etc. command processor implementing the documented CI-V feature set — was not located.
  Static analysis dead-ended the same way task-activation searches have before (see this file's earlier
  sections); a live JTAG trace of `DAT_200115c8`'s flag byte would settle it quickly.

**Verdict**: SCIF0 = CI-V is now proven by matching protocol behavior (address filtering, FE/FD framing),
not just by pin tracing. What consumes its parsed frames is still unknown.

### Step 2 — the "civ_command_dispatch_task" handler table dumped, and it isn't CI-V

`g_file_rpc_handler_table_ptr` (renamed from `DAT_200ba194`) is itself a pointer variable; its held value
(read directly from the image) is `0x20336090` — that address is the real table base, 27 populated 4-byte
entries (command IDs `0x00`-`0x1a`), terminated by a null entry at `0x1b`:

| ID | Address | What it calls | Read as |
|----|---------|----------------|---------|
| 0x00 | `0x200b9e4c` | — | `mov r0,#0; bx lr` — no-op/ping |
| 0x01 | `0x200b9e54` | `vfs_open_ex` (mode 2/0x100 or 0x180 flags) | directory-entry read (find-first style) |
| 0x02 | `0x200b9e90` | `vfs_open`, then loops `vfs_read_dir_entry` | list directory |
| 0x03 | `0x200ba244` | shared helper `FUN_200b9fc8` (itself: `vfs_open_ex` + `vfs_read_record`/`vfs_write_record`) | open + read/write |
| 0x04 | `0x200ba298` | tail-call `vfs_rename` (2 paths) | rename/move |
| 0x05 | `0x200ba2ac` | `vfs_read_record` then `vfs_write_record` | read-modify-write a 0x34-byte record |
| 0x06 | `0x200ba340` | `vfs_open_ex` (mode 0) | open/stat |
| 0x07 | `0x200ba378` | tail-call `vfs_close` | close |
| 0x08 | `0x200bb1cc` | bulk directory scan, dispatches per-entry by file-extension class (via a family of helpers at `0x200ba580`/`680`/`710`/`82c` etc., each keyed by a string-table offset) | typed bulk directory listing/copy (e.g. building an SD-card file-browser list by file type) |
| 0x09 | `0x200bb794` | `vfs_read_dir_entry` loop | find-next entry |
| 0x0a | `0x200bb7c8` | tail-call `FUN_200cb04c` | — |
| 0x0b | `0x200bb7dc` | same body as 0x01 | directory-entry read variant |
| 0x0c | `0x200bb818` | tail-call `vfs_open` | open |
| 0x0d | `0x200bb82c` | tail-call `vfs_rename` | **same target as 0x04** — duplicate alias |
| 0x0e | `0x200bb840` | same body as 0x05 | **same as 0x05** — duplicate alias |
| 0x0f | `0x200bb8d4` | `vfs_open_ex` (mode 0x180 hardcoded) | open in write/create mode |
| 0x10 | `0x200bb90c` | tail-call `vfs_close` | **same target as 0x07** — duplicate alias |
| 0x11 | `0x200bb958` | thin wrapper, `FUN_200c9bec` | — |
| 0x12 | `0x200bb98c` | thin wrapper, `FUN_200c9d0c` | — |
| 0x13 | `0x200bb9c0` | thin wrapper, `FUN_200c9e9c` | — |
| 0x14 | `0x200bb9f4` | reads file info, on a specific error re-derives a name/extension, classifies it against 2 fixed sets of type codes (`{1,4,6,0xb}`/`{0xe,0x1b,0x1c,0x1e}`), then a create/rename-style call (`FUN_200c3f98`) | file-extension-gated create/rename (best guess) |
| 0x15 | `0x200bbc68` | `FUN_200c9634`, `FUN_200ca02c`, sets a flag field | set persistent flag/state |
| 0x16 | `0x200bbcc0` | reads back that same flag field, small state machine | query/clear counterpart of 0x15 |
| 0x17 | `0x200bbd28` | thin wrapper, `FUN_200cc148` | — |
| 0x18 | `0x200bbd58` | wildcard-style path sanitization (`'*'` insertion), then the SAME 2-set extension classification as 0x14, then 3 separate `FUN_200c5758` category checks setting 3 output flags | filename classifier — is-type-1/2/3 |
| 0x19 | `0x200bc00c` | thin wrapper, tail-call `FUN_200cb8d8` | — |
| 0x1a | `0x200bc020` | thin wrapper, `FUN_200c5dd0` | — |

The shared primitives (`vfs_open`/`vfs_open_ex`/`vfs_read_record`/`vfs_write_record`/`vfs_close`/
`vfs_rename`/`vfs_read_dir_entry`, all `0x200caxxx`-`0x200ccxxx`, renamed this session) all resolve a
path string through `FUN_200ca70c` to a device object with its own operations vtable at `obj+0x10`
(slots at `+0x24`/`+0x28`/`+0x2c`/`+0x30`/`+0x34` for rename/read/write/lock/readdir-style operations) —
a textbook small VFS layer, not a ham-radio command set.

**Cross-checked against the real, published CI-V command table** (`IC-7300_ENG_FM_12b.pdf`, pages 19-3
through 19-10, commands `0x00` through `0x28`, the user's freshly-supplied manual copy): the documented
set is frequency/mode read-send, VFO/memory operations, scan, split, tuning step, attenuator, levels,
meters, CW message send, power on/off, transceiver ID, memory/band-stacking/keyer contents, a huge `0x1A
0x05` sub-table of settings, tone/RTTY/scope settings, etc. — **nothing resembling open/read/write/close/
rename/list-directory anywhere in the full documented range**. If `sdcard_file_rpc_dispatch_task`'s IDs
were literally the raw CI-V wire command byte, sending real command `0x03` ("read operating frequency")
would instead open-and-read-or-write a file — contradicted by the radio's well-known, working CI-V
behavior. So this table's ID space is not the CI-V wire command byte.

### Step 2b — confirmed as a generic, CI-V-unrelated internal file-RPC service (this settled it)

Found the real callers. Every one of the 27 handlers is *also* directly reachable — no UART involved at
all — through 26 tiny per-ID wrapper functions at `0x200bc0fc`-`0x200bca08` (each is a fixed 0x58-byte
stub hardcoding one ID 1-26 and calling `file_rpc_post_command`, renamed from `FUN_200bc048`, which stages
the packed args into the task's own ring buffer via `file_rpc_queue_push_byte` and posts to its queue —
this is the *entire* path that ever feeds that ring buffer; no hardware ISR reaches it). Traced
`references_to` on the "open" wrapper (ID 6, `FUN_200bc2b4`): **14 call sites scattered across completely
unrelated subsystems** — `0x20017xxx`, the `0x2002xxxx` SD-menu cluster, `0x2006xxxx`. One of them
(`FUN_20017000`) opens the literal path **`"C:\IC-7300\Voice\..."`** (string literal at `0x20016fec`,
read directly from the image) — the SD-card voice-memory-message feature — and drives it through open
(id 6) → read (id 5, via a sibling wrapper `FUN_200bc3e4`) → close (id 7) exactly per this table.

This is conclusive: `sdcard_file_rpc_dispatch_task` and its 27-entry table are the firmware's **generic,
shared, single-threaded SD-card file-access RPC service** — used by ordinary unrelated features (voice
memory playback confirmed; SD-menu and other `0x2006xxxx`/`0x2002xxxx` subsystems likely too, not
individually chased) that need serialized file open/read/write/rename/list access, going through one task
so file-system state stays consistent. It has no established connection to CI-V beyond a superficial
shape resemblance (byte-framed queue receive + ID-indexed function-pointer table) that misled the naming
in an earlier session. Retracted the name; renamed the task and its main supporting functions in Ghidra
(`sdcard_file_rpc_dispatch_task`, `g_file_rpc_handler_table_ptr`, `file_rpc_post_command`,
`file_rpc_queue_push_byte`/`pop_byte`, `vfs_open`/`vfs_open_ex`/`vfs_read_record`/`vfs_write_record`/
`vfs_close`/`vfs_rename`/`vfs_read_dir_entry`, `scif0_civ_driver_init`/`scif0_civ_rx_isr`/
`civ_frame_rx_statemachine`); full plate comment on the old `civ_command_dispatch_task` address records
this retraction for anyone who lands there from an old note or an old Ghidra bookmark.

### Steps 3/4 — moot given the above, but worth stating explicitly

Step 3 (cross-reference against the published CI-V table) is done above, as the evidence that disconfirmed
the hypothesis rather than confirming an undocumented-command list. Step 4 (decompile any undocumented-
looking candidates before calling them "hidden") — there are no candidates to decompile *as CI-V commands*,
since the table isn't CI-V's. Reframed as an ordinary internal-API question instead, the file-RPC service's
own handlers (0x08, 0x11-0x14, 0x17-0x1a in the table above) are still only partially characterized —
listed as open items below, not urgent.

### Open items for next time, no priority order

1. **The real CI-V command dispatcher is still unfound.** `civ_frame_rx_statemachine` proves SCIF0 parses
   genuine CI-V frames and stores them at `DAT_200115c8`, but nothing that reads that flag was found to
   forward the parsed command byte to a frequency/mode/etc. handler. This is now the concrete next step if
   "undocumented CI-V commands" is still the goal — needs either a deeper static sweep of the 4 known
   readers' callers (all inside `0x20010xxx`-`0x20012xxx`, not yet each individually decompiled) or live
   JTAG (watch `DAT_200115c8`'s flag byte, or the SCFRDR_0 register directly, while sending a real CI-V
   command from a PC).
2. A handful of the 27 file-RPC handlers (`0x08`, `0x11`-`0x14`, `0x17`-`0x1a`) weren't individually
   decompiled to full clarity this session (only their immediate call targets were identified from raw
   ARM ground-truth disassembly, all hitting the known ARM/Thumb Ghidra disassembly-context bug — see this
   file's "Known Ghidra project quirk" section — since this whole table region had never been examined
   before). Low priority unless the file-RPC service itself becomes independently interesting.
3. Two exact-duplicate table entries found (`0x0d`≡`0x04` both `vfs_rename`; `0x0e`≡`0x05` the
   read-modify-write pair; `0x10`≡`0x07` both `vfs_close`) — plausibly just compiler/linker artifacts from
   two source call sites sharing a common small wrapper, not investigated further.

## SCIF1 service-mode protocol — a second, parallel CI-V-shaped bus, not CI-V itself (2026-08-29, 30th session)

Follow-up to the retraction above: while chasing which physical pin SCIF1 (`0xE8007800`, found servicing
alongside SCIF0 in `main_idle_loop`) is wired to, the user asked to look at the *behavior* of whatever
services it instead of the pin. That turned into a real, substantial finding — not the pin, but a second
CI-V-shaped protocol running on this second channel, structurally similar to real CI-V but functionally a
calibration/self-test handshake, not a remote-control link. Kept separate from `civ_frame_rx_statemachine`/
SCIF0 throughout — nothing here changes that section's conclusions.

**Structurally, SCIF1's driver is a parallel CI-V implementation.** `scif1_svc_build_frame_header`
(`0x200122c0`) writes the exact same `0xFE 0xFE <dst> <src> <cmd>` preamble as real CI-V — but with its own
"own address" byte read from a *different* config offset than SCIF0's, i.e. a separately-addressed bus, not
a mirror of the same one. `scif1_svc_frame_rx_statemachine` (`0x20012594`, renamed from `FUN_20012594`) is a
near line-for-line structural duplicate of `civ_frame_rx_statemachine`. `scif1_svc_driver_init`
(`0x20011df4`) registers **4** interrupt IDs (`0xe1`-`0xe4`) versus SCIF0's 3 — one extra, not yet
individually chased. Servicing runs from `main_idle_loop` exactly like SCIF0 (`scif1_svc_rx_service`,
`0x20012854`, called right after `civ_frame_rx_statemachine`'s own servicer in the same loop body) — so at
the *driver* level this looked, at first, like it might just be a second physical CI-V-capable port. It
isn't, per the command-level behavior below.

**The command set is calibration-shaped, not remote-control-shaped.** `scif1_svc_command_dispatch`
(`0x20012f5c`, renamed from `FUN_20012f5c`) range-switches a command byte `0x00`-`0x32` into 6 sub-handlers.
Decompiled all of them (`scif1_svc_status_field_switch`/`0x20012ddc` plus `FUN_20012ba4`/`c00`/`c5c`/`ce8`/
`d34`/`d84`) — every single one is a **threshold or bit-flag comparator**: read a "measured" byte or 16-bit
field from the received frame's own payload (`DAT_20013088`, offsets `0x18`-`0x1f`) and compare it against
a target value carried in the outgoing command (`DAT_20013080+2`/`+4`), returning pass/fail or a small
enum, sometimes testing specific status bits instead of a numeric threshold
(`FUN_20012d34` tests two individual bits of a 16-bit status word). Nothing here resembles frequency/mode/
level get-or-set — this is the shape of a calibration or self-test handshake with whatever's connected,
not a documented-or-undocumented CI-V *command*. `DAT_20013088`'s "measured" fields are read-only
everywhere in `body.bin` outside this cluster — never written by any other traced function — consistent
with them being populated by real received frames from the wire, not synthesized internally.

**When it runs is gated behind a system-wide "service mode."** Traced the trigger back to
`system_mode_request_dispatch` (`0x2002a6b8`, renamed from `FUN_2002a6b8`), which runs every iteration of
`sys_monitor_task`'s own polling loop (via `FUN_2002b1c8` — the same function chain that holds the DSP in
reset at boot, see the "DRESD" sections above). It reads a "mode request" byte (`DAT_2002a158`, values seen:
`1`-`5`, `6`-`9` as a group, `0xb`) and switches `DAT_2002a4a4`, which selects which of several idle-loop
variants runs next (`0`=`main_idle_loop`, `1`=`FUN_20053154`, `4`=`svc_mode_idle_loop`/`0x20053270`,
`5`=`FUN_20053418`). **Request values `6`/`7`/`8` all select mode `4`** (`svc_mode_idle_loop`, which
services *only* SCIF1, not SCIF0/CI-V) **and inject a synthetic starting command** (`0x00`/`0x1a`/`0x28`
respectively) into SCIF1's dispatcher via `scif1_svc_post_synthetic_command` (`0x2001305c`) — so those three
request values look like three distinct sub-operations of the same service mode (a `2001302c`/`13048`/
`1306c` triple of call sites, one per starting command, already found earlier). Entering this state is
heavyweight: it also re-activates essentially the entire task set (`sdcard_file_rpc_dispatch_task`,
`sd_menu_dispatch_task`, the `audio_buffer_task` pair, `periodic_poll_task`, `queue_driven_task`, etc.) and
reopens *both* SCIF0 and SCIF1 — a full subsystem restart, not a lightweight feature toggle.

**Genuine dead end, not pushed further this session**: who writes `DAT_2002a158` to actually request modes
6/7/8 (i.e. what triggers this service mode) was not found. Checked two ways: `references_to` on the
address returns only 5 hits, all reads, all inside `system_mode_request_dispatch`'s own small cluster; and a
full-image `objdump` ARM disassembly grepped for any `movw`/`movt` pair or literal-pool word building
`0x2002a158` anywhere in `body.bin` — zero hits. Same class of static-analysis wall this project has hit
before on "what activates task X" questions (e.g. `sys_monitor_task_entry`'s own activator, still unresolved
per the "Chasing the two remaining loose ends" section above) — most likely populated through a message/
event mechanism rather than a direct memory write, not traced this session.

**Working hypothesis, not confirmed**: given the CI-V-shaped framing + own address + calibration/threshold
comparator command set + full-system reinit + reached only through what looks like a deliberate, rarely-used
mode, the most likely explanation is a **factory/service test or calibration link** — either to an internal
test point or an external factory jig — rather than anything end-user-facing (no evidence tying it to the
documented `1A 05 00 73` "CI-V Output for ANT" tuner feature, or to anything else in the public manual).
Not settled; flagged as a hypothesis, not fact, per this project's usual standard.

**RETRACTED, 2026-08-29 (next session) — SCIF1's physical pin is now resolved, and the claim below that "the
firmware's own driver init doesn't set the pin-mux itself" was wrong.** The prior sweep only checked for a
literal-pool-built port address referencing a single fixed register; it missed that `scif1_svc_driver_init`
*does* configure port-mux registers, just via the same base-pointer-plus-computed-offset idiom
`port_bulk_gpio_init_pass1`/`pass2` use (not a fresh literal per register). See the new section below,
"SCIF1 and SCIF5 physical pins resolved via each driver's own port-mux code", for the full trace: the real
pins are **`P6_13` + `P7_12`** — not any of the 5 same-port adjacent pairs this session's candidate list
assumed (`P9_3`/`4`, `P2_5`/`6`, `P6_12`/`13`, `P4_12`/`13`, `P7_3`/`4`); the two halves of the UART sit on
*different* ports, which is why the pair-based search never found it.

~~**Also still unresolved from the prior session's thread**: which physical pin(s) SCIF1's `RxD1`/`TxD1`
alt-function actually uses. All RZ/A1H datasheet candidate pin pairs (`P9_3`/`P9_4`, `P2_5`/`P2_6`,
`P6_12`/`P6_13`, `P4_12`/`P4_13`, `P7_3`/`P7_4`) are already claimed by other confirmed nets in the existing
CPU pinout table (boot flash QSPI, `DRESD`/`PSTB`, USB, SD-card, tuner respectively) — a real, unreconciled
conflict. The firmware's own driver init doesn't set the pin-mux itself (checked); it would live in the
generic `port_bulk_gpio_init_pass1`/`pass2` bulk-config functions, which use pointer-index arithmetic off a
single base rather than per-register literals, so a literal-pool search (which worked for the dead end above)
doesn't apply here either — resolving this needs the same kind of manual per-port pointer-offset decode that
the `DRESD`/`P2` trace took real, dedicated effort to do, or the schematic.~~ (superseded above)

**Resume point if this thread continues**: (a) decompile `scif1_svc_command_dispatch`'s remaining 4-interrupt
detail (the extra `0xe4` ID vs. SCIF0's 3) for a possible clue about what's on the other end; (b) try tracing
`DAT_2002a158` via the RTOS event/message primitives instead of direct memory writes (check which
`register_event_handler` IDs feed into structures near this cluster); (c) ~~do the SCIF1 pin-mux decode~~ done,
see below; (d) live JTAG, once available, would likely resolve the mode-6/7/8 trigger question quickly by
watching `DAT_2002a158` during radio operation.

**Cross-link found 2026-09-20, from the completely separate front-panel/SCIF3 thread — this partially
answers this section's own "not proven connected to any documented feature" caveat.** `scif1_svc_status_
field_switch` (`0x20012ddc`, already named/decompiled above) has a `case '2'` this section's own writeup
didn't call out individually: it calls `scif3_status_svcmode5_flag_set` (`0x20041d8c`, named that session),
which sets offset+0 of the *SCIF3* front-panel outbound status buffer (`0x203dca54`) — the same buffer
`scif3_driver_pump_tick` diff-encodes and transmits to the front-panel MCU (`IC501`) over `SCIF3`. So: this
SCIF1 calibration/self-test link's own dispatcher, on at least one specific command, **does have an observable
downstream effect** — it's echoed outward to the front panel as a status bit. Doesn't resolve the "who
triggers service mode" dead end above, but it does mean this protocol isn't fully isolated/dead-ended the way
this section originally framed it. Full derivation (live QMP pointer resolution, the 3-way `DAT_` alias
confirmation, and the sibling `scif3_status_svcmode5_flag_clear`) in
`notes/front-panel-protocol-handout.md`'s 2026-09-20 follow-up sections — not repeated here.

## SCIF1 and SCIF5 physical pins resolved via each driver's own port-mux code (2026-08-29, next session)

Picked up the user's tangent suggestion: rather than keep guessing pins from the schematic/datasheet
candidate-pair approach, go find the actual SCIF *initialization* code itself — it has to set the RZ/A1H
port mux registers somewhere, and that would nail the pin down directly from `body.bin`.

**First, found a register family missing from this project's own port-register-map notes.** The established
table (`Pn`/`PSRn`/`PPRn`/`PMn`/`PMCn`/`PFCn`/`PFCEn`/`PNOTn`/`PMSRn`/`PMCSRn`/`PIBCn`/`PBDCn`/`PIPCn`, see
[[ic7300-signal-chain]]'s `DRESD` section) turned out to be incomplete: there's also a **`PFCAEn`** family at
`PORTn_base + 0xA00` (RZ/A1H's third alt-function-select bit, "Alternate Enable" — `PFCn`+`PFCEn`+`PFCAEn`
together form a 3-bit code selecting 1 of 8 peripheral functions per pin, only enabled when `PMCn`'s
matching bit is also 1). Found it the same way the rest of the table was found originally: cross-referencing
a computed address against the expected offset pattern, this time inside a driver function rather than the
bulk-init sweep — confirmed independently 3 times (once per driver below), so this is solid, not a guess.

**The method: every SCIF driver's own `_driver_init` writes the same 6-register pattern for its own port
bit(s)** — `PBDCn`, `PFCn`, `PFCEn`, `PFCAEn`, `PIPCn`, and finally `PMCn` (the one that actually *enables*
peripheral mode) — each a read-modify-write clearing then re-setting the target bit(s). This is on top of,
and independent from, `port_bulk_gpio_init_pass1`/`pass2`'s own generic bulk pass (which sets baseline
`PMCn`/`PMn`/`Pn`/`PIBCn` values for every port at boot but never touches `PFCn`/`PFCEn`/`PFCAEn` at all —
confirmed by fully hand-decoding both passes' assembly, address-family by address-family). Concretely, for
each driver (`iVarN` below is that driver's own literal-pool copy of the `PBDCn`-family base pointer,
`0xFCFE7100`; offsets are exactly `port_bulk_gpio_init`'s established family deltas):

- **`scif0_civ_driver_init`** (`0x20010c68`, already known-good — `P6_9`/`P6_10` = CI-V `RxD0`/`TxD0`, the
  cross-check for this whole method): sets bits 9+10 of `PBDC6`/`PFCAE6`/`PIPC6`/`PMC6` to 1 and bits 9+10 of
  `PFC6`/`PFCE6` to 0 — function code `(PFCAE,PFCE,PFC)=(1,0,0)=4`. Matches the schematic-confirmed pins
  exactly, validating the method.
- **`scif1_svc_driver_init`** (`0x20011df4`): two *separate* single-port-bit blocks, not one pair on the same
  port. Block 1 (port 6, bit 13 — `iVar & 0x18` offset pattern) sets `PBDC6`/`PFCAE6`/`PIPC6` bit 13 to 1,
  `PFC6`/`PFCE6` bit 13 to 0, and **`PMC6` bit 13 to 1** (function code 4, same code SCIF0 uses) — bit 12 of
  the same registers gets touched too but `PMC6` bit 12 is explicitly left 0 at boot (see below — it's
  enabled dynamically at runtime instead). Block 2 (port 7, bit 12 — offset `+0x1c`) sets **all six** of
  `PBDC7`/`PFC7`/`PFCE7`/`PFCAE7`/`PIPC7`/`PMC7` bit 12 to 1 — function code `(1,1,1)=7`. **Both blocks are
  real** (`PMCn` enabled in both) — so **SCIF1 = `P6_13` + `P7_12` (both, the same signal — RX) + `P6_12`
  (TX, enabled separately at runtime, see below)** — the RX half splits across two different ports, which
  is exactly why the earlier same-port-pair candidate search above never found it. This also resolves
  [[ic7300-signal-chain]]'s "`P7_12` (`UDRXD`/`UDBSY`) — same name as `P6_13`, likely an alias/transcription
  duplicate" note from the port-pinout sweep: **it isn't a duplicate — both are real, distinct pins,
  deliberately activated together by the same driver.** **User-confirmed 2026-08-29 (PCB layout check,
  see "SCIF1 TX/RX pin turnaround" section below)**: `P6_13` and `P7_12` really are the *same net*, tied
  together on the PCB — both are `SCIF1`'s RX line (`UDRXD`/`UDBSY`, into `IC641` `CP2102` pin 26/`TXD`),
  not a TX+RX pair as first guessed here. `P6_12` (`UDTXD`, into `CP2102` pin 25/`RXD`) is the real TX line,
  and is *not* enabled by this boot-time driver at all — see the dedicated section below for why.
- **`scif5_dsp_link_driver_init`** (`0x200b2bb0`): one block, port 8, bits 0+1+2 (offset `+0x20`) *and* bit 11
  in the same instruction sequence. Bits 0/1/2: `PFC8`/`PFCE8`/`PMC8` set to 1, `PFCAE8` set to 0 — function
  code `(0,1,1)=3`, all three with `PMC8` enabled. Bit 11: `PFCAE8` set to 1, `PFC8`/`PFCE8`/`PMC8` left 0 —
  function code 4 prepped but **not enabled** (`PMC8` bit 11 stays 0, so this pin stays plain GPIO/unused by
  this driver). **So SCIF5 = `P8_0`/`P8_1`/`P8_2`** — three pins, not the usual two, consistent with a
  clock/handshake line alongside `TxD5`/`RxD5` (or possibly RTS/CTS-shaped flow control).

**This closes `notes/multi-cpu-images.md`'s handoff item 4 (SCIF5's physical pin) and this file's own
long-open SCIF1 pin question, both from the same method** — go find the driver's own port-mux writes
instead of guessing from datasheet candidate pairs. **Correction to `notes/ic7300-signal-chain.md`**:
`P8_0`/`P8_1`/`P8_2` (schematic names `DSPCK`/`DSPR`/`DSPX`, DSP-side McASP1 pins) were flagged there as
"❌ no CPU-side reference found" — that's now resolved (**found**, this is SCIF5), which also means the
"second independent DSP audio-serial link via McASP1" characterization for those 3 pins was very likely
wrong: the CPU side genuinely drives them as a UART (SCIF5), not an audio serializer. The DSP's own pins
being nominally McASP1-capable doesn't mean the DSP uses them that way — TI DSP pins are commonly
multiplexable between McASP and UART/GPIO, and this design apparently picked UART for boot/control traffic
over `IC901`'s own boot-flash-adjacent link. See `notes/ic7300-signal-chain.md`'s pinout table update and
`notes/multi-cpu-images.md`'s handoff section for the corresponding corrections.

## SCIF1 TX/RX pin turnaround, and a real PCB-level ground truth from the user (2026-08-29, same session, continued)

**User-supplied hardware ground truth** (direct schematic + PCB layout check, not a guess): `P6_13` (physical
pin 12) and `P7_12` (physical pin 34) are schematic-labeled `UDRXD`/`UDBSY`, **and are confirmed tied together
on the PCB** — genuinely the same net, not just a same-named coincidence. `P6_12` (pin 11) is `UDTXD`. Both
nets connect to `IC641` (`CP2102GMR`, the USB-to-UART bridge already confirmed for CI-V) but on **different**
pins from CI-V's own: `UDRXD`/`UDBSY` → `CP2102` pin 26 (`TXD`, bridge transmits → CPU receives — consistent
with `P6_13`/`P7_12` being an *input*), `UDTXD` → `CP2102` pin 25 (`RXD`, CPU transmits → bridge receives —
consistent with `P6_12` being an *output*). This is independent, direct confirmation that `SCIF1`'s
calibration link really is reachable over USB (via this second CP2102 channel), not just the REMOTE jack.

**This raised a real puzzle worth chasing**: `scif1_svc_driver_init` (see above) only enables `PMC6` bit 13
and `PMC7` bit 12 at boot — `PMC6` bit **12** (`P6_12`/`UDTXD`) is left explicitly disabled (GPIO mode) by
that function. If `P6_12` is really the TX line, why does the boot-time driver never turn its alt-function
on?

**Answer, found via a full `references_to` sweep on `PMC6`'s address**: two more functions touch it, both
already reachable from `system_mode_request_dispatch`'s own tail (i.e. they run on **every** iteration of
`sys_monitor_task`'s poll loop, not just at boot or on a mode transition):

- **`scif1_pin_mode_toggle(int)`** (`0x20011bb8`) — gated on a state flag (`*(char*)(DAT_20012514+0x5d)`):
  one branch clears `PMC6` bits 12+13 together (both alt-functions off), the other sets both together (both
  on). Also masks/unmasks SCIF1's own IRQ IDs (`0xe1`/`0xe2`/`0xe3`) in the same branches, and touches `PSR6`
  (port *set* register — a write-1-to-set sibling of the plain data register, not previously seen in this
  project) and `PM6` bit 11. 13 call sites across the firmware — a generic reusable utility, not something
  built only for this one link.
- **`scif1_switch_to_tx_mode(void)`** (`0x200120a8`) — unconditional: sets `PMC6 = (PMC6 & ~0x3000) | 0x1000`
  — **`P6_12` alt-function ON, `P6_13` alt-function OFF** (the exact opposite split from the boot-time
  state) — and flips several bits (5 set, 4/6/3/7 cleared) of SCIF1's own hardware register at `0xE8007808`
  (offset `+8` from `SCSMR_1`), plausibly `TE`/`RE` (transmit/receive enable) in `SCSCR_1`, not confirmed
  against the exact RZ/A1H bit layout yet.

**Both are called from the very end of `system_mode_request_dispatch`** (which runs every poll iteration
regardless of mode, per the existing "Factory/service mode" section below), selected by one status byte:
```c
if (*(char *)(DAT_2002a0ec + 0x60) == 0) scif1_pin_mode_toggle(1);
else                                     scif1_switch_to_tx_mode();
```

**Working hypothesis, not fully proven**: this is a **half-duplex TX/RX turnaround** for `SCIF1` — the
firmware never leaves both `P6_12` (TX) and `P6_13`/`P7_12` (RX) alt-function-enabled at the same time,
switching between "listening" and "transmitting" states on (very likely) every poll iteration. This gives a
clean mechanical explanation for the user's PCB finding: the RX side needs only passive listening, so tying
two candidate input pins to one net is harmless and maybe deliberate (board flexibility or signal integrity);
the TX side needs exactly one active driver, so it's toggled on only when actually transmitting, which is
also consistent with why the *boot-time* driver (`scif1_svc_driver_init`) leaves `P6_12` off — the link
starts in "receive/idle" mode and only switches to TX when something is actually being sent. **Not yet
traced**: who/what sets `DAT_2002a0ec+0x60` (the mode-select byte driving the turnaround itself), and the
exact RZ/A1H bit meaning of the `0xE8007808` register writes in `scif1_switch_to_tx_mode`. Both are natural
next steps if this specific thread continues; full detail in the Ghidra plate comments on
`system_mode_request_dispatch`/`scif1_pin_mode_toggle`/`scif1_switch_to_tx_mode`.

## Factory/service mode — a real, external fact confirms the shape, third independent piece of evidence found (2026-08-29, 30th session, continued)

**User-supplied ground truth**: the IC-7300 has a real, documented-by-experience service mode — enter it by
shorting the contacts in the REMOTE (CI-V) plug, then powering on while holding MENU and FUNCTION. This
directly explains why the SCIF1 investigation above found what it found: the REMOTE jack is exactly
`CTXD`/`CRXD`/`CBSY` (SCIF0's own pins), so "short the REMOTE contacts" is a physical condition readable as
raw GPIO state on the same pins SCIF0 uses — and MENU/FUNCTION are front-panel keys reported over SCIF3
(the separate front-panel-MCU link). Went looking for the exact boot-time detection code for this condition
and for who requests `DAT_2002a158`'s "mode 6/7/8" — did not find either (see below), but found a **third,
independent, very concrete piece of evidence** for a real factory/service subsystem while looking.

**Found: a real "factory data" file and a full MD5-verified load/save mechanism.** A string search for
plausible service-mode text turned up `"C:\IC-7300\IC-7300_factory"` (literal path at `0x20025620`, no
extension visible in the image) — a real SD-card file, not a menu label. It's used by three consecutive,
previously-unidentified cases in `sd_menu_dispatch_task`'s existing 42-case switch:
- **case `0x26`** → `factory_file_load` (renamed from `FUN_200253f4`): opens the file via the same
  open/read/seek/close file-RPC primitives `sdcard_file_rpc_dispatch_task` exposes, reads a 3-field header
  (4 bytes each, `+0`/`+0xd`/`+0x1a` stride) and compares each field against a fixed reference table,
  recording a pass/fail byte per field. **Confirmed 2026-08-29 (DSP comms thread)**: that "fixed reference
  table" is actually the DSP's own currently-queried identity/version records (`DAT_200b1ca0`, populated by
  `dsp_identity_query_record0`/`1`/`2` at every boot) — the exact same `+0`/`+0xd`/`+0x1a` offsets are the 3
  identity records' own layout. So this file's header really is checked against the DSP's live identity —
  see `notes/multi-cpu-images.md`'s "DSP command API, continued" section for the full trace.
- **case `0x27`** → `factory_file_verify_md5` (renamed from `FUN_20025650`): a full, real **MD5 checksum
  validator** over the file's 3 segments — reads each segment in up to `0x8000`-byte chunks through
  `md5_init`/`md5_update`/`md5_final`, compares the computed digest against a stored 16-byte MD5 per
  segment, and maintains a live 0-255 progress value (`*(DAT_20024a04+0x50)`) while doing it — i.e. this
  is built to run under a visible progress bar, not silently in the background.
- **case `0x28`** → `factory_file_case28_report` (renamed from `FUN_20025300`, purpose least certain of the
  three): references the same path string and the per-segment pass/fail bytes case `0x26` records; reads
  as some kind of report/log/summary step, not fully traced.

This is a genuine, deliberately-engineered **factory calibration/settings backup-and-restore mechanism with
real integrity checking** — not a stray leftover. Exactly the shape you'd expect behind a documented
short-and-hold service-mode entry: load calibration constants back onto a radio after a board/EEPROM
replacement, with MD5 verification so a corrupted or wrong-model file gets rejected before it's trusted.

**Three independent findings now point at the same real subsystem, not yet proven wired together in the
traced call graph**: (1) SCIF1's parallel CI-V-shaped-but-calibration-behaved protocol (previous section);
(2) this MD5-verified `IC-7300_factory` file mechanism; (3) the `DAT_2002a158` "mode request" byte whose
values `6`-`9` trigger a full-system reinit through `system_mode_request_dispatch`. All three are exactly
the pieces a real factory/service mode would need (a calibration data channel, a backup/restore file with
integrity checking, and a distinct system-wide operating state) — treated as a strong, well-supported
working picture, not asserted as a proven single mechanism.

**Still not found, despite specifically looking with the user's new fact in hand**:
- The boot-time code that reads the REMOTE jack pins (`P6_9`/`P6_10`/`P7_11`) as raw GPIO to detect a short,
  and/or the MENU+FUNCTION-held report from the front panel over SCIF3, and combines them into a "enter
  service mode" decision. Checked the cold-boot dispatcher (`FUN_2002b29c`, decides between
  `FUN_2002b1c8`/cold-boot-init and `FUN_20029ca4`/power-state-loop) and its own condition functions
  (`FUN_20029224`/`FUN_20029270`/`FUN_200291d8`) — these turned out to be ordinary EEPROM regional-setting
  checks (parameter IDs `16000`/`16000`/`0x3fc0`), not GPIO/key reads; not the right place.
  `references_to`/string search for "SERVICE"/"TEST MODE"/"FACTORY"/"ADJUST" found only the factory-file
  path (useful) and ordinary menu-string-table hits (not useful) — no smoking-gun boot-time check located.
- Who sets `DAT_20027840+0x44` (`sd_menu_dispatch_task`'s own command-ID field) to `0x26`/`0x27`/`0x28` —
  same "genuine dead end" class as `DAT_2002a158`'s writer: `references_to` on the containing struct's base
  address returns only reads clustered inside `sd_menu_dispatch_task` itself, no external poster found. This
  would be the natural place to find whether these 3 menu cases are UI-gated behind a "service mode active"
  check, or freely reachable — not resolved.
- Whether the front-panel MCU (`IC501`) itself detects the key-hold condition and reports a distinct status
  to the main CPU, versus the main CPU polling ordinary key-state and combining it with GPIO itself — not
  determined; would need the front-panel SCIF3 packet format decoded (33-byte packets, framing already
  confirmed in [[ic7300-signal-chain]], key-code table not yet extracted).

**Resume point if this thread continues**: decode the front-panel SCIF3 33-byte packet's key-code field
(would let all boot-time "held key" checks be searched for directly by value, likely the single highest-
leverage next step); trace `factory_file_case28_report`'s output destination (display buffer vs. log file)
to settle its exact purpose; check whether `sd_menu_dispatch_task`'s case `0x26`-`0x28` are reachable from
the *ordinary* SD-card menu UI or only from a separate, service-mode-only menu screen (would need the
SD-menu's own item-visibility table, not yet located — likely separate from the 216-item general menu table
already documented); live JTAG would very plausibly resolve the actual boot-condition check in minutes by
just watching GPIO/SCIF3 traffic during a real service-mode entry.

**Same session, continued — user's hunch on the REMOTE-jack-short detection mechanism, and a start on the
SCIF3 packet-dispatch structure.** User suggested the short probably isn't read as raw GPIO but detected by
the SCIF0 UART hardware itself (through the level converters) — worth noting `FUN_200108b0` (SCIF0's retry/
echo-verify path, reached when a specific status bit is set during RX) does exactly this shape of check:
compares a just-received byte against `DAT_200115c0[7]` ("last transmitted byte") and counts mismatches —
but this reads as CI-V's ordinary bus-collision/echo-verify logic (a real, standard part of single-wire
CI-V arbitration), not an obviously special boot-time short-detector; not confirmed either way.

Went to look at the front-panel (SCIF3) side as suggested and found its own frame-receive machinery for the
first time: `scif3_frame_rx_statemachine` (`0x20036c68`, found via its `register_event_handler` IDs
`0xe9`-`0xec`) is a **third independent implementation of the exact same `0xFE`/`0xFD` framing** used by
CI-V (SCIF0) and the service-mode link (SCIF1) — strong confirmation this whole firmware has one shared
low-level driver template reused across all three internal serial links. Once a full frame arrives, control
passes to `scif3_frame_dispatch_by_type` (`0x20036bb8`): the packet's first content byte is a "type" (up to
32 values), and the rest of the frame gets copied into a shared status buffer at an offset determined by
that type (`DAT_20037590 + type` — different types can write overlapping regions of one larger front-panel
status struct, not fixed independent slots). This is almost certainly where keypad/encoder state lands, but
**the exact type→offset→field mapping, and which bit is MENU vs. FUNCTION, was not decoded this session** —
a real, scoped-out next step (comparable in size to the diode-matrix or `DRESD` traces), not a quick lookup.
Both functions renamed and commented in Ghidra.

**Same session, continued — found the real boot-time button-combo mechanism.** Pushed into
`cold_boot_hw_init` (renamed from `FUN_2002afc0`, already known for `port_bulk_gpio_init_pass2`/`DRESD`)
and found, right near its end, exactly the kind of check being looked for: three functions, each testing
the front-panel status buffer (`DAT_2002b4d8`, populated from real received SCIF3 packets via
`scif3_frame_dispatch_by_type`) for a specific held-button/reported condition, each setting a different
outcome:
- **`boot_check_mode1_combo`** (renamed from `FUN_2002ae18`): bits 3+4 (`0x18`) of buffer offset `0xd` both
  set, plus a separate status word's bit clear → sets `DAT_2002a4a4 = 1`.
- **`boot_check_mode5_combo`** (renamed from `FUN_2002add0`): bit 3 of offset `0xd` AND bit 4 of offset
  `0xe` (a *different* byte) both set → sets `DAT_2002a4a4 = 5`.
- **`boot_check_challenge_response`** (renamed from `FUN_2002ad18`): an exact 3-byte match (`0x04`, `0x01`,
  `0x21`) at offsets `0xd`/`0xe`/`0xf`, **then a 10-byte checksum verification** against a stored reference
  (`*(byte*)(DAT_2002a0ec+i+0x70) + (i+1)*3`, compared byte-for-byte against `DAT_2002b4dc+i`) — this reads
  as a real challenge/password check, not a simple button-hold, and sets a different flag entirely
  (`DAT_2002a130` bit `0x40`, not `DAT_2002a4a4`).

All three share one extra gating condition, `*DAT_2002b4d4 == 1` — traced this and it looks like an
ordinary "hardware already brought up once" flag (read-only everywhere found, consistent with a natural
`.bss` zero → set-once pattern across the boot sequence), not a REMOTE-jack-short indicator specifically;
no explicit SCIF0/CI-V/REMOTE state check was found feeding into any of the three conditions above. Whether
the physical REMOTE-jack short is required by hardware design (e.g. it changes what the front panel itself
reports) or is checked completely separately wasn't resolved.

`cold_boot_mode_dispatch` (renamed from `FUN_2002b1c8`) is the caller: runs `cold_boot_hw_init` once, then
reads `DAT_2002a4a4` to pick which idle-loop variant to enter (`0`=`main_idle_loop`, `1`=`svc_mode1_idle_loop`,
`5`=`svc_mode5_idle_loop`) — **this is a separate mechanism from `DAT_2002a158`'s mode 4** (previous
section's `system_mode_request_dispatch`/`svc_mode_idle_loop`), reached only at cold boot via these
button-combo checks, not via the runtime mode-request byte.

**Strong supporting evidence `svc_mode1_idle_loop` (mode 1) is the real service mode**: unlike
`main_idle_loop`'s ~90 peripheral-service calls, it services almost nothing *except* SCIF0
(`civ_frame_rx_statemachine`'s driver) **and** SCIF1 (`scif1_svc_rx_service`) — a genuine reduced-
functionality state keeping both CI-V and the SCIF1 calibration-shaped link alive while dropping nearly
everything else. This is a coherent, well-supported picture, not proven: a real factory/service mode would
plausibly look exactly like this (minimal peripheral set + both special-purpose serial links live).

**MENU+FUNCTION identification — CONFIRMED, same session.** Front-panel CPU (`IC501`, `R5F104LCAFB` RL78 —
this project doesn't have its own firmware dumped/analyzed, main-CPU `body.bin` only) pin data the user
supplied shows 8 buttons wired as **direct, individual GPIO inputs** (not matrixed) on consecutive pins
`P70`-`P77`: `P70`=`TRSK` (transmit), `P71`=`TUNK` (tuner), `P72`=`AMPK` (p.amp/att), `P73`=`MENUK`
(**MENU**), `P74`=`SCPEK` (labeled "scope" on the schematic — see correction below), `P75`=`MPADK`
(labeled "mpad" on the schematic — same correction), `P76`=`QMENUK` (quick menu), `P77`=`XFCK` (xfc) —
plus a 4×4 resistor-multiplexed matrix on `KI10`-`KI13` (`P20`-`P23`, 16 more buttons: clear/notch/nr/nb,
set/speech/auto-tune/ts, m-ch-dn/m-ch-up/a-b/v-m, split/rit/dTX/clear) and two "twin" dial-encoder pairs.

Under the natural "bit index = pin number − `P70`" convention, buffer offset `0xd` bit 3 (`0x8`) = `P73` =
MENU, and bit 4 (`0x10`) = `P74`. No button in the schematic-derived pin list above is literally named
FUNCTION, so this looked unresolved — **until the user found the schematic itself is wrong**: physical PCB
silkscreen has switch `S10` = FUNCTION and `S11` = M.SCOPE, but the schematic mislabels them as `S10` =
SCOPE and `S11` = MPAD (a real schematic authoring error — "made by a summer trainee" per the user, not a
firmware or reasoning error on this project's part). `P74`'s `SCPEK` net goes to `S10`, which is really
**FUNCTION**, not scope — so buffer bit 4 = FUNCTION. **`boot_check_mode1_combo`'s condition (bits 3+4 of
offset `0xd` both set) is therefore literally "MENU + FUNCTION held together"** — an exact match to the
user's real, external service-mode entry procedure. (Corollary, not independently confirmed: `P75`/`MPADK`,
wired to `S11`, would by the same correction be the real M.SCOPE key rather than MPAD — the schematic's
`S10`/`S11` labels read as swapped as a pair, not each independently wrong.)

**REMOTE-jack-short condition — also CONFIRMED, same session.** `boot_check_mode1_combo`'s *second*
condition (`*(ushort*)(DAT_2002a0d0+0x18) & 0x400) == 0`) resolves cleanly: `DAT_2002a0d0` holds the literal
value `0xFCFE3200` — the RZ/A1H's `PPRn` (port pin-**read**) register family base (already established in
[[ic7300-signal-chain]]'s `HSK1` finding). `+0x18` = `+6×4` = `PPR6`, Port 6's raw pin-read register; bit
`0x400` = bit 10 = **`P6_10`, the main CPU's own `CRXD`** (CI-V receive) pin. The condition requires this
bit **clear**, i.e. `CRXD` reads **low**. CI-V idles high on an unshorted bus, so `CRXD` reading low means
the REMOTE jack's contacts are shorted — exactly the user's described hardware condition. Renamed
`DAT_2002a0d0` → `g_ppr_register_base` in Ghidra. Confirms (closer to) the user's own hunch from earlier in
this thread: the short *is* detected at the hardware level through the pins SCIF0 already uses for
CI-V — just via the GPIO block's own pin-read capability (which reflects the real electrical level
regardless of the pin's peripheral-mode configuration) rather than through SCIF0's UART status registers
directly. This is also why an exact-address literal search for this earlier came up empty: the code
computes the offset from one stored base pointer at runtime rather than using a separate hardcoded literal
per register — the same pattern seen elsewhere in this firmware's driver code.

**This closes the main thread of the investigation that started with the `civ_command_dispatch_task`
retraction two sessions ago, completely**: `boot_check_mode1_combo` requires **MENU + FUNCTION held on the
front panel, AND the REMOTE/CI-V jack's contacts shorted (`CRXD` pulled low)** — both halves of the user's
real, external service-mode entry procedure, now both identified and matching exactly. Reached from
`cold_boot_hw_init` at cold boot, selecting `svc_mode1_idle_loop` (services almost nothing except CI-V/SCIF0
and the calibration-shaped SCIF1 link — independently consistent with a real factory/service mode). Also
independently reachable at *runtime* (not just cold boot) via `DAT_2002a158` == `1` or `10`, handled the
same way inside `system_mode_request_dispatch` — a cross-link between the two mode-selection mechanisms
documented separately in the previous two sections, not previously connected.

**Genuinely open, lower priority, not investigated further this session**: `boot_check_mode5_combo` and
`boot_check_challenge_response`'s own exact roles beyond their trigger conditions; `boot_check_challenge_response`'s
result flag (`DAT_2002a130` bit `0x40`) has **no reader found anywhere** (checked its containing byte's
full `references_to` — 4 total hits, all either the write itself or unrelated bits of the same byte) —
possibly vestigial/leftover from development, possibly missed; what runtime-requesting mode 1/10 via
`DAT_2002a158` is actually for (vs. the boot-time path); and `boot_check_challenge_response`'s 10-byte
reference data (`DAT_2002a0ec+0x70`) isn't readable statically — it's plain uninitialized RAM in the image
(confirmed: a direct read attempt at that computed address failed as inaccessible), consistent with it
being populated at runtime (EEPROM or similar) rather than a firmware-embedded constant, but not confirmed
further.

## Session handoff (2026-08-29, end of 30th session) — candidates for next session, static-analysis-first

This 3-part session (`civ_command_dispatch_task` retraction → SCIF1 → factory/service mode) is now closed
out end to end. JTAG hardware is still not in hand, so the list below is deliberately ordered
**static-analysis-tractable first**, saving the JTAG-only items for last.

**Good static-analysis candidates, roughly this session's own leftover threads**:
1. **`boot_check_mode5_combo`'s own role** — its trigger condition is known (bit 3 of front-panel offset
   `0xd` = MENU, AND bit 4 of offset `0xe` — a *different* status byte, not yet identified against the
   front-panel pinout) but `svc_mode5_idle_loop`'s own behavior beyond "services SCIF0+SCIF1, posts a
   `FUN_2002b818(0xb)` request under one more condition" wasn't characterized as deeply as mode 1's.
2. ~~A handful of the 27 file-RPC handlers~~ — **done, see new section below.**
3. **`factory_file_case28_report`'s exact purpose** — least-characterized of the three `IC-7300_factory`
   file cases; traces the same path string and per-segment pass/fail bytes but its output destination
   (display buffer? log file? something else?) wasn't traced.
4. **Whether `sd_menu_dispatch_task`'s cases `0x26`-`0x28`** (the factory-file load/verify/report trio) are
   reachable from the *ordinary* SD-card menu UI, or gated behind service mode — would need the SD-menu's
   own item-visibility/label table (separate from the already-documented 216-item general menu table),
   not yet located.
5. **The front-panel SCIF3 packet's full type→field mapping** — `scif3_frame_dispatch_by_type`'s dispatch
   mechanism is understood, but only 2 of up to 32 message types (`0xd`/MENU+FUNCTION-adjacent, used this
   session) have any field meaning attached. Decoding more of this table would likely resolve
   `boot_check_mode5_combo`'s second bit and other loose ends fast.
6. **The real CI-V command dispatcher** (frequency/mode/etc. — the actual documented feature) is still
   unfound. `civ_frame_rx_statemachine` proves SCIF0 parses real CI-V frames and stores them at
   `DAT_200115c8`, but nothing that reads that flag was found to forward the parsed command byte onward.
   Only the 4 direct readers (all inside `0x20010xxx`-`0x20012xxx`) were checked at the top level — their
   own callers weren't individually walked. Plausibly the single highest-value item on this list if picked
   up, since it's the one piece of the original "undocumented CI-V commands" question genuinely still open.

**Older standing candidates, not touched this session, still open** (see [[ic7300-signal-chain]]/
[[multi-cpu-images]]/[[diode-matrix]] for detail): the firmware-update restart trigger (check the SCIF3
front-panel driver for a reload/reset command); settling the `audio_buffer_task` pair's exact purpose
(leaning WAV record/playback, not confirmed); re-checking `HSK0`/`FRWT`/`RTD` against the `PPRn` family now
that `HSK1`/the REMOTE-short bit both turned up there — worth a systematic PPRn sweep of the remaining
signal-chain unknowns while this register family is fresh; identifying `kernel_start`'s own mystery task
(descriptor `0x203907C4`, activated but never matched to a real function); `chunk4`/`chunk5`'s real
consumer in the multi-CPU-image update mechanism; D408/D411/D414/D417 (4 of 19 diode-matrix positions,
exhaustively searched across all 10 firmware versions already, genuinely no consumer found — would need a
fresh angle, not more of the same search).

**JTAG-dependent, deliberately last** — static analysis has hit genuine, well-documented walls on these,
confirmed dead ends via `references_to` and whole-image literal/`objdump` searches, not just "not found
yet": exact bit-to-button mapping beyond MENU/FUNCTION (would need the front-panel MCU's own firmware, not
dumped, or watching `DAT_2002b4d8` live while pressing buttons); SCIF1's physical pin (every RZ/A1H
candidate already claimed by another confirmed net — a real conflict, resolvable by watching the SCIF1
register block live, or by the user checking the schematic for an unlabeled secondary alt-function);
`DAT_2002a158`'s writer and other task-activation questions (`sys_monitor_task_entry`'s own activator,
`kernel_start`'s mystery task); confirming `boot_check_challenge_response`'s 10-byte reference data's
runtime source.

## File-RPC table fully disassembled and decompiled (2026-08-29, follow-up session)

Closed out handoff item 2 above. User force-ARM-disassembled the 9 confirmed-broken entry points from the
earlier session, then — after a systematic re-check found the fix was incomplete (most of the table's
*internal* branches and several small shared helper functions between entries were still garbage, since
fixing only an entry point doesn't make Ghidra's auto-analysis walk forward through every branch) — force-
ARM-disassembled the whole table range `0x200b9e40`-`0x200bc350` as one contiguous block. That resolved
all but **7 tiny 4-byte islands**, each sitting exactly where two branch paths converge (a known limitation
of bulk-range disassembly: it walks the dominant path through a merge point but doesn't always split the
few bytes the *other* incoming edge lands on): `0x200ba7dc`, `0x200ba8f8`, `0x200ba918`, `0x200bab74`,
`0x200baca8`, `0x200bae10`, `0x200bb2d0`. Left un-fixed (cosmetic only, four-byte gaps don't block reading
the surrounding logic) — worth a quick pass if this area gets revisited.

**Follow-up (same day): whole-program Thumb-conflict hunt.** User's own bulk Ctrl-A "set `TMode`=0 across
the whole program" fix (attempted to finish off any stray Thumb-context regions program-wide in one shot)
failed with "Context register change conflicts with one or more instructions" — Ghidra refusing to
silently overwrite bytes *currently* disassembled as genuine Thumb. Swept all 174 "Bad Instruction"
bookmarks program-wide (Ghidra auto-creates one on every disassembly conflict encountered during analysis —
this project's established proxy for finding these bugs) and checked each address's *current* disassembly
state individually. Result: **only 4 addresses in the whole program are still genuinely live Thumb-context
conflicts**, and all 4 are exactly 4 of the 7 "tiny islands" listed above — the merge-point bytes the bulk
file-RPC-table fix skipped:

- `0x200ba8f8` → real ARM instruction is `ldrh r0,[r5]` (`e1d500b0`)
- `0x200ba918` → real ARM instruction is `ldr r0,[r6]` (`e5960000`)
- `0x200baca8` → real ARM instruction is `ldr r1,[r8]` (`e5981000`)
- `0x200bae10` → real ARM instruction is `str r0,[r1]` (`e5810000`)

(cross-checked against `objdump -m arm --adjust-vma=0x20005000` ground truth). The other 3 islands
(`0x200ba7dc`, `0x200bab74`, `0x200bb2d0`) are **not** conflicts — currently just undefined single bytes,
harmless to a `TMode` bulk set. Every other bookmark checked program-wide (the full remaining ~167) is
stale: either a proper ARM function/instruction already, or genuinely undefined bytes. So the whole-program
`TMode=0` Ctrl-A fix should succeed once these 4 addresses are individually cleared (Clear Code Bytes) and
re-disassembled as ARM — no other blockers exist anywhere else in `body.bin`.

Created `Function` objects at all 27 table entries (named `civ_table_id00`-`civ_table_id1a`) plus the
shared helper functions between them (`civ_table_shared_open_iterate`, `civ_table_str_copy_helper`,
`civ_table_trim_helper`, `civ_table_hexaddr_decode`, `civ_table_helper_580`/`680`/`710`/`82c`/`930`/`938`/
`aa9c`/`ac58`/`ad10`/`ae34`/`af64`/`b148`, `civ_table_notify_helper`) so the decompiler produces real C
instead of raw disassembly. Decompiled the handlers that were previously only characterized from raw
`objdump` reading or not at all:

- **`civ_table_id08`** (`0x08`, previously "large, not fully chased") — a genuine **bulk directory scan**:
  loops `vfs_read_dir_entry`, and for each entry dispatches by a "mode" byte (`uStack_178 & 0xff`, values
  0-9) into a family of helper functions (`civ_table_helper_580`/`680`/`710`/`82c`, each called with a
  distinct large offset literal — `0x4b0`, `0x3520`, `0x44c0`, `0x92e0` — almost certainly indices into a
  string table of known file extensions). Reads as the mechanism behind an SD-card file browser/list — "give
  me every file of type N", not a single-file operation like most of the table.
- **`civ_table_id14`** (`0x14`, previously guessed as "set-parameter-by-name") — reads file info
  (`FUN_200cc1ec`), and on one specific error path re-derives a name/extension and classifies it against two
  fixed sets of type codes (`{1,4,6,0xb}` vs `{0xe,0x1b,0x1c,0x1e}`) before a create/rename-style call
  (`FUN_200c3f98`). Reads as a file-extension-gated create-or-rename, not a settings operation — revises the
  earlier guess.
- **`civ_table_id18`** (`0x18`) — confirms the earlier wildcard-path-sanitization read, and goes further:
  after the `'*'` insertion it runs the **same** two-set extension classification as `0x14`, then does 3
  separate `FUN_200c5758` checks (values 1/2/3) that each set one of 3 output flags — reads as "classify
  this filename into up to 3 category flags" (e.g. is-it-audio/is-it-text/is-it-something-else), most likely
  feeding into the same file-browser mechanism `0x08` drives.
- `civ_table_id11`/`id12`/`id13`/`id17`/`id19`/`id1a` all confirmed as thin one-line wrappers around a
  single deeper function (`FUN_200c9bec`/`FUN_200c9d0c`/`FUN_200c9e9c`/`FUN_200cc148`/`FUN_200cb8d8`/
  `FUN_200c5dd0` respectively) — not pursued further into those deeper functions this pass.

**RETRACTED (2026-08-29): "zero genuine Thumb instructions anywhere" was wrong.** The tip below was written
before checking whether the whole program is really pure ARM — it isn't. There's a real, sizeable Thumb-2
code block, and the user's own attempt to apply the blanket fix below is what surfaced this (see "Whole-
program Thumb-conflict hunt, part 2" further down) — do **not** follow the struck-through advice.

~~this project's Ghidra language module has a `TMode` context register controlling ARM-vs-Thumb disassembly
per address, which auto-analysis is free to flip when it thinks it's found a Thumb-interworking branch.
Since this whole firmware is confirmed pure ARM (zero genuine Thumb instructions found across the entire
project), presetting `TMode = 0` across the whole `body.bin` memory range (Listing → select range →
right-click → **Set Register Values...** → `TMode` → `0`) should stop *fresh* auto-analysis from guessing
Thumb in never-before-touched territory going forward — worth doing once, proactively, rather than
continuing to hit this bug address-by-address as new code gets examined. Doesn't undo already-broken
analysis (still a one-time cleanup where it's already happened), and won't stop a genuine odd-address
`BX`/`BLX` target from switching context at that one spot — but this firmware doesn't appear to do genuine
ARM/Thumb interworking anywhere, so that caveat shouldn't matter in practice.~~

## Whole-program Thumb-conflict hunt, part 2: real Thumb code found, "zero Thumb" retracted (2026-08-29)

Follow-up to the bookmark sweep above. User tried the whole-program `TMode=0` Ctrl-A fix suggested by the
(now-retracted) tip above; Ghidra correctly refused. While investigating why, the user noticed Ghidra
decoding parts of the program around `0x2015xxxx` sensibly in Thumb mode but as garbage in ARM mode —
directly contradicting the "pure ARM" claim. Verified with `arm-none-eabi-objdump` ground truth in both
modes (`-M force-thumb` forces Thumb decode of a raw binary), and confirmed:

- **Real, coherent Thumb-2 code exists**, roughly `0x2014b000`-`0x2017d400` (~200 KB) — clean function
  prologues/epilogues (`push {r4,r5,r6,lr}` / `pop {r4,r5,r6,pc}`), sensible in-range `bl`/`b.w` targets,
  `cbz`/`it`/32-bit Thumb-2 encodings throughout. This is the statically-linked **FreeType** library body —
  matches the `TxtRender_FT2_Init`/`_Create`/`_Destroy`/`_setSize`/`_LoadGlyphData`/`_GetFonInfo` wrapper
  functions and the `truetype`/`postscript-cmaps`/`sfnt-table`/`postscript-font-name` string tables already
  known nearby (e.g. `FUN_20108cc8`'s FreeType internals, `notes/` references to font rendering). One ~14 KB
  **ARM**-mode sub-block sits embedded inside it at `0x20158400`-`0x2015bc00` (confirmed by the same
  ground-truth method — clean ARM function bodies, calls back into the Thumb region and out to known ARM
  helpers around `0x200f3890`/`0x200f4af0`/`0x200f6474`/`0x2017c766`) — plausible per-object-file ARM/Thumb
  mix within one statically-linked library, not unusual for a real-world build.
- **Ghidra's own auto-analysis already has this region correct** — checked live: `0x201544a0` currently
  disassembles in Ghidra's listing as `push {r4,r5,r6,lr}` (Thumb), matching ground truth. That's *why* this
  never showed up in the 174-bookmark "Bad Instruction" sweep above: auto-analysis correctly propagated
  Thumb context here from the start (almost certainly via `BLX`/interworking-branch detection into this
  region), so no conflict was ever recorded. **No fix is needed here** — this was purely a documentation
  error, not a live bug.
- **This is exactly why the blanket Ctrl-A `TMode=0` fix was the wrong tool**: applying it program-wide
  would have silently converted this entire correct, real Thumb-2 library into garbage ARM. The user's
  instinct to test first ("i guess the ctrl-a is not very feasible") caught this before any damage was done.
  The bookmark-based per-address sweep remains the right approach precisely *because* the rest of the
  program (outside this one library) really is ARM-only, so Ghidra's own conflict bookmarks are a reliable
  proxy there — the file-RPC table's 4 genuine islands identified above are still the only real, actionable
  fix outstanding.
- **False-positive trap, worth remembering**: a first-pass coarse scan (`tools/arm_thumb_scan.py`, see
  below) flagged huge additional swaths of the image as "Thumb" — megabytes of it, mostly beyond
  `0x20185000`. Spot-checking several samples (`0x201ad000`, `0x20225000`, `0x202c1000`, `0x202f9000`, …)
  showed these are **font/glyph bitmap data** (highly repetitive byte patterns like `ff ff 00 ff` or
  `85 85 00 85`), not code in either mode — Thumb's denser 16-bit encoding space makes random/structured
  *data* statistically far more likely to "decode clean" than ARM's 32-bit space, so a bare bad-instruction-
  count heuristic produces false positives on data-heavy regions. Only trust a "looks like Thumb" verdict
  after eyeballing actual code-flow coherence (real prologues, in-range branch targets, non-repeating
  bytes) — which is why the FreeType boundaries above were hand-verified, not just heuristic output.

**Tooling built from this**: `tools/arm_thumb_scan.py` — a local, Ghidra-independent ground-truth scanner
(objdump-based, both ARM and forced-Thumb decode, windowed bad-instruction-count classification). Explicitly
a **locator, not an auto-fixer** — it never touches the live Ghidra project, and given both near-misses above
(almost corrupting a correct Thumb region via blanket Ctrl-A; the data-vs-code false-positive trap) it's
staying that way. Use it to narrow down where to look; verify by hand before changing anything in Ghidra,
same as every other fix in this project.

## Session handoff update (2026-08-29, later same day) — read this before the section above

The "Session handoff" section further up this file is from earlier the same day and is now partly stale.
Status update, no need to re-derive:

- **Still genuinely pending, low effort**: the file-RPC table's 4 real Thumb islands identified above
  (`0x200ba8f8`/`0x200ba918`/`0x200baca8`/`0x200bae10`) — exact ARM replacement instructions are documented
  above, just need Clear Code Bytes + re-disassemble in the GUI. Not yet confirmed done.
- **New major thread opened, not on the old handoff list at all — this is the active thread for the next
  session**: DSP interaction. `SCIF5` identified as the DSP's real command/data link (full transport chain
  traced, MTU2-timer-paced, down to `SCFTDR_5`); confirmed DSP Program/DSP Data get written **live** during
  `firmware_update_main`, almost certainly via the DSP reprogramming its own boot flash (`IC902` — corrected
  this session from an earlier, wrong "FPGA config flash" call; its pins trace directly to the DSP's
  `BOOT[4:0]`/SPI0 strapping pins). `DRESD`'s release is still unfound despite the DSP clearly running (live
  `SCIF5` parameter-sync traffic proves it). **Full ranked next-steps list, what's already ruled out, and
  don't-re-derive orientation**: `notes/multi-cpu-images.md`'s "Handoff: DSP comms/firmware thread,
  continuing in a new session" section (end of file) — read that first, not this bullet, before resuming.
- **Closed this session**: the UI icon/bitmap resource format (`notes/bitmaps.md`) — was on the older
  standing-candidates list as "raw/uncompressed bitmap material", now fully solved with 150 icons
  individually identified and renamed.
- The rest of the older "Session handoff" section above (mode5_combo, `factory_file_case28_report`, SCIF3
  packet types, the real CI-V dispatcher, older standing candidates, JTAG-dependent items) is untouched —
  still accurate, still the list to work from once the two items above are resolved.

## Chased the two remaining mystery tasks without JTAG (2026-08-29, much later session)

User's ask: with only 2 genuinely unresolved task identities left in the whole catalog (`kernel_start`'s
own descriptor at `0x203907c4`, and the dynamic `thunk_FUN_2007ea68` case), and the total task count being
small, is there more to find via a wider static sweep before conceding both need live JTAG? Checked both
properly, with a real result on one of them.

**A genuine, previously-undocumented finding along the way: most of the catalog's task descriptors sit in
one compiled array.** Laying out all known descriptor addresses and sorting them revealed 9 of them —
`FUN_2007ef5c` (UI/display), `sdcard_file_rpc_dispatch_task`, `sd_menu_dispatch_task`,
`audio_buffer_task_2006bb58`/`2006c2c4`, `status_poll_task_200095d8`, `periodic_poll_task_20014384`,
`bmp_capture_task`, and `queue_driven_task_2001745c` — packed into a single 16-byte-stride array,
`0x2019889c`-`0x2019891c` (9 × 16 bytes), immediately followed by an unrelated data table that reads as a
literal HF **band-plan/frequency table** (`3500000`/`3580000`, `7000000`/`7200000`, `14000000`/`14350000`,
`21000000`/`21450000`, `28000000`/`29700000` — the 80/40/20/15/10m band edges in Hz), cleanly bounding the
array with no room for a hidden extra descriptor. Read the whole thing directly via `memory.read` and
parsed it in Python rather than trusting `references_to` alone — a useful confirmation that the "descriptor
per task" model this project has used throughout is accurate, but this specific array held no surprises:
every slot matched an already-known task, none pointed at either mystery.

**`kernel_start`'s own mystery task (`0x203907c4`) — re-confirmed as a genuine dead end, more rigorously
than before.** `kernel_start` calls `itron_act_tsk` with this address as a **plain literal**, not a computed
value (`itron_act_tsk(DAT_200052b0, 0)`, where `DAT_200052b0`'s own value is `0x203907c4`) — so a literal
search really should be exhaustive here, unlike some of today's earlier RAM-sweep surprises. Checked two
independent ways: a fresh `references_to` on `0x203907c4` (finds exactly the one reader, `kernel_start`
itself, no writer) and a raw 4-byte literal scan of the whole `body.bin` image (also exactly one match, the
same address). The surrounding 128 bytes are uniformly `0xFF` — not a compact table with one gap the way the
9-task array's "missing" slot first looked, just a genuinely blank reserved region. **This is about as
thoroughly re-confirmed as a static-analysis dead end can be** — there is no writer anywhere in the compiled
image; the real value only exists at runtime. Still needs live JTAG.

**`thunk_FUN_2007ea68` — the activation mechanism itself got fully traced, though the first guess at
*what* it activates didn't survive a check against the real manual (see below).** `FUN_2007ea68` itself is
a generic "activate whatever task descriptor the caller hands me" helper
(`itron_act_tsk(*param_1, param_1)`), unlike every other task's fixed-literal activation — explaining why it
looked like a dead end to begin with. Its caller isn't found by a normal reference lookup because it's
reached through a **chain of ARM/Thumb interworking veneers** (`bx pc` + `b <target>` pairs, the standard
linker-generated pattern for cross-mode calls — several links deep, each auto-named `thunk_FUN_2007ea68` by
Ghidra, which is why they all look identical at a glance). Walked the chain (`0x20184950` →`0x2015824c`
→ two further branches) down to 3 genuine, non-veneer call sites:
- **`FUN_2014ee46`** — touches a peripheral at `0xe8100000` with register offsets
  `0x4004`/`0x4010`/`0x4014`/`0x4018`/`0x401c` and small size constants `0x20`/`0x40`.
- **`FUN_201009d2`** — wraps `FUN_2014ee46` inside a connect/disconnect-shaped state machine, with sibling
  thunk calls (`thunk_FUN_2007ea28`/`thunk_FUN_2007e0f8`) that read as deactivate/queue-teardown
  counterparts — not examined yet.
- **`FUN_2014d146`** — a retry/completion-callback handler that lazily activates a task once a retry
  queue becomes non-empty, the same "activate on demand" shape.

**First guess: "USB device/host controller subsystem" — checked against the real manual and RETRACTED.**
The `0x20`/`0x40` size constants looked like classic USB max-packet sizes, so this session initially
renamed the two functions `usb_controller_configure`/`usb_connect_disconnect_handler` and labelled
`0xe8100000` as `USB_CTRL_BASE`. **User pushed back, correctly**: the only USB connectivity this project has
ever established is via dedicated external chips with their own USB silicon (`IC621` `TUSB2046BIVFRG4` hub,
`IC661` `PCM2901E` audio codec, `IC641` `CP2102GMR` serial bridge — see [[ic7300-hardware]]), none of which
need the main CPU to run a USB protocol stack at all. Checked directly against the real RZ/A1H hardware
manual (`R01UH0403EJ0600`, extracted and searched in full, ~213,000 lines): the actual, explicitly
documented USB2.0 host/function module register bases are `SYSCFG0_0 = 0xE801_0000` (channel 0) and
`SYSCFG0_1 = 0xE820_7000` (channel 1) — **neither matches `0xe8100000`** (easy to misread as the same address
at a glance; they aren't). Searched the whole manual for any register table documenting
`0xE810_0000`-`0xE813_FFFF`: **none exists** — the top-level bus address map (§5.4, Table 5.5) lists this
range only as a generic "I/O area, SLV5" bus-matrix slave, with no peripheral chapter naming what's actually
there. Also checked and ruled out as alternatives: Ethernet (`0xE820_3xxx`/`0xE820_4xxx`, a different bus
slave, SLV4), SD Host Interface (`0xE804_Exxx`, SLV2). **Reverted the Ghidra renames**: `FUN_2014ee46`/
`FUN_201009d2` are back to generic names (`slv5_periph_configure`/`slv5_periph_connect_disconnect_handler`
— kept the "SLV5 peripheral" framing since that bus-matrix fact is solid, dropped "USB" entirely since it
isn't), and `USB_CTRL_BASE` is now `UNIDENTIFIED_SLV5_PERIPH_BASE`.

**Net effect on the "2 mystery tasks" framing, corrected**: down to 1 genuine, thoroughly-reconfirmed
JTAG-only dead end (`kernel_start`'s own descriptor), and 1 where the *mechanism* is now understood (a
dynamic task activated on some connect/disconnect-shaped event touching an unidentified peripheral at
`0xe8100000`/SLV5) but the peripheral's actual identity is genuinely open again — not USB, not yet
replaced with a better-supported guess. **Concrete next steps if this is picked up again**: check whether
any already-traced CPU pin/net connects to a chip-select or control line that would explain what's wired to
this specific bus-matrix slave (SLV5), since the general RZ/A1H I/O bus-matrix slaves elsewhere in this
project have mapped cleanly onto specific on-board peripherals once the right net was checked; or read
`thunk_FUN_2007ea28`/`thunk_FUN_2007e0f8` and the earlier stages of `FUN_201009d2` for more contextual
clues before guessing a specific peripheral again.

## `thunk_FUN_2007ea68`/SLV5: indirection ruled out, and a much better identity lead found (2026-08-29, later session)

User's ask, prompted by the earlier RIIC1/RIIC2 xref-tool mislabeling caught during the SVD peripheral
sweep (see [[memory-map]]): before trusting `UNIDENTIFIED_SLV5_PERIPH_BASE` (`0xe8100000`) at all, rule out
any indirection — is this address reached via a mutable pointer cell that something else could have altered,
the same way the RIIC investigation nearly went wrong?

**Checked directly at the machine-code level, not just the decompiled pseudocode.** `slv5_periph_configure`
(`0x2014ee46`) loads the base through a standard ARM Thumb-2 PC-relative literal-pool read
(`ldr r6,[0x2014f25c]`), and the raw bytes at `0x2014f25c` are `00 00 10 e8` = `0xE8100000` exactly — a plain
compile-time constant sitting in the code section, not a RAM-resident global. **A `references_to` write-check
on `0x2014f25c` finds exactly one reference in the whole image: the single `READ` at `0x2014f174` (the load
itself) — zero writers anywhere.** This is about as unambiguous as a hardware address reference gets in this
codebase: nothing computes it, nothing patches it, and it can't have been altered by anything else at
runtime. The two low-level accessors this base flows into, `FUN_2007e1e0`/`FUN_2007e1d4`, are also confirmed
to be trivial raw pointer dereferences (`*(param_1 + (param_2 & ~3)) = param_3` / `return *(...)`) with no
further table lookup or handle-translation layer — so once the base is confirmed, so is every access through
it. **A hex search for the raw literal `00 00 10 e8` across the whole image found 18 independent copies**
(`0x2014ee00`, `0x2014f25c`, `0x2014f69c`, `0x2014f814`, `0x2014fc1c`, `0x20150074`, `0x201504d4`,
`0x20150934`, `0x20150d90`, `0x201511e8`, `0x201515f8`, `0x20151ac0`, `0x20151f90`, `0x20152418`,
`0x20152670`, `0x2015fc1c`, `0x20160068`, `0x20161394`) — standard ARM compiler codegen (each function keeps
its own literal-pool copy of constants it needs), not a single point of failure even in principle. **Verdict:
no missed indirection, no altered reference — the address is exactly what it appears to be.**

**Unplanned but far more useful discovery, made while characterizing the scope of this module for the check
above.** Listing every function between the first and last of those 18 literal-pool addresses (roughly
`0x2014ee00`–`0x20161394`) turned up **hundreds of functions**, not the 2-3 examined in the original trace —
this "peripheral driver" is a substantial subsystem, not a small isolated block. A `references_to` sweep on
the two raw MMIO accessors (`FUN_2007e1e0`/`FUN_2007e1d4`) found 100+ call sites just in the first page,
confirming real breadth. Pulling `ghidra://program/body.bin/strings` bounded to this address range turned up
**zlib's own verbatim internal error messages** (`"oversubscribed dynamic bit lengths tree"`, `"invalid
distance code"`, `"invalid block type"`, `"unknown compression method"`, `"incorrect header check"`, `"need
dictionary"`, a `"1.1.4"` version-shaped string, etc., clustered `0x2015970c`–`0x2015c124`) — genuine zlib
deflate/inflate algorithm code embedded in this firmware, entirely separate from the project's
already-established custom Okumura LZSS firmware-update compression ([[decompression-lzss]]). A second,
higher-level wrapper's error strings (`"unexpected zlib return code"`, `"zlib IO error"`, `"bad parameters to
zlib"`, `"unsupported zlib version"`, `"deflateEnd failed (ignored)"`) sit earlier and separately, at
`0x200cf038`–`0x200e7234`. **Not yet established whether this zlib/wrapper code is actually used by the SLV5
driver module or is simply linker-adjacent** (a statically-linked library commonly ends up placed near
whatever pulled it in, without that implying a direct logical relationship) — flagged as a real open question,
not asserted as connected.

**The actual identity breakthrough: traced the one external caller of the whole module.**
`slv5_periph_connect_disconnect_handler` (`0x201009d2`) has exactly one caller in the entire image:
`0x200792ac`, inside a function now renamed **`graphics_stack_startup_egl_openvg`** (`0x20079240`). That
function is a **real, unambiguous EGL + OpenVG (Khronos vector-graphics API) bring-up sequence** — not
inferred from shape, but named explicitly by its own embedded debug/log strings, each guarded by an
`"ERROR!! <name>"` printf on failure:
```
ERROR!! NCGSYS_FrameMemCreate (%d)
ERROR!! eglStartUp
ERROR!! initNativeResource
ERROR!! vgStartUp          <- this is the guard around slv5_periph_connect_disconnect_handler()
ERROR!! eglGetDisplay (0x%04X)
ERROR!! eglInitialize (0x%04X)
ERROR!! eglBindAPI (0x%04X)
```
The call sequence in `graphics_stack_startup_egl_openvg` is, in order: `NCGSYS_FrameMemCreate`-equivalent →
`initNativeResource`-equivalent → `eglStartUp`-equivalent → **`slv5_periph_connect_disconnect_handler`,
guarded by the `"vgStartUp"` error string** → `eglGetDisplay` → `eglInitialize` → `eglBindAPI(0x30A1)`.
`0x30A1` is the real Khronos EGL enum value for `EGL_OPENVG_API` (as opposed to `0x30A0`
`EGL_OPENGL_ES_API`) — confirms this specifically targets OpenVG, not OpenGL ES. `"NCGSYS"` is an
unidentified vendor/SDK codename, not yet matched to a specific commercial embedded graphics middleware
package (worth a web search if resumed) — but the EGL/OpenVG identification itself is not a guess, it's a
direct read of the code's own strings.

**Updated working hypothesis for `UNIDENTIFIED_SLV5_PERIPH_BASE`, replacing "not yet replaced with a
better-supported guess" above**: since `slv5_periph_connect_disconnect_handler` *is* (or is a required part
of) this graphics stack's `"vgStartUp"` hardware bring-up step, whatever lives at `0xe8100000` is very
plausibly a **dedicated 2D/vector-graphics rendering resource** — a hardware accelerator/compositor/blitter
distinct from the already-known `VDC5` display-timing-and-output controller ([[memory-map]]), or some
DMA/memory resource this graphics stack specifically needs at startup. **Not yet confirmed at the
register-bit level** — the offsets already known (`0x4004`/`0x4010`/`0x4014`/`0x4018`/`0x401c`) haven't been
individually matched against any known 2D-GPU-IP register layout. Renamed in Ghidra:
`graphics_stack_startup_egl_openvg` (`0x20079240`); `slv5_periph_configure`/
`slv5_periph_connect_disconnect_handler` kept their existing names (still accurate at the bus-matrix-slave
level) with PLATE comments added pointing to this finding. **Concrete next steps if this is picked up
again**: identify the `"NCGSYS"` SDK via web search (may directly document what hardware `vgStartUp` expects);
individually decode the `0x4004`/`0x4010`/etc. register offsets against common 2D-accelerator register
conventions (framebuffer address, stride, format, control/status); check whether the zlib code found nearby
is actually reachable from this graphics stack (e.g. for compressed vector-asset decoding) or is genuinely
unrelated linker-adjacent code.

## Theory tested, same day: is the "connect/disconnect" event an external monitor (DVI on sibling models)?

User's theory: other radio models sharing parts of this codebase reportedly have DVI display connectors —
could the connect/disconnect event this whole subsystem responds to be an external monitor being plugged in,
rather than something internal (which wouldn't need connect/disconnect semantics at all)?

**Supporting circumstantial evidence found**:
- The RZ/A1H genuinely has two independent display-timing channels, `VDC50`/`VDC51` (confirmed via the SVD
  import), and this firmware's own code treats them as a real, generic multi-channel capability, not
  single-channel with dead placeholder fields: found a literal-pool table at `0x2019eeb0`+ holding parallel
  per-channel register-offset arrays for both `VDC50` (base `0xFCFF7400`) and `VDC51` (base `0xFCFF9400`),
  and a channel-configure function (`FUN_20074a4c`) explicitly parameterized by channel index
  (`DAT_200753b8 + channel*0x20`) that indexes into that shared table — written to support N channels
  generically, not hardcoded to one. This is exactly the shape you'd expect if a shared codebase serves both
  single-screen and dual-output sibling models.
- A "connect/disconnect"-triggered bring-up genuinely fits an external, hot-pluggable device better than
  fixed internal hardware (the touchscreen is always physically present — it wouldn't need this framing).

**Not confirmed, real gaps**:
- Could not pin the actual runtime channel-index value(s) passed into `FUN_20074a4c` — its caller
  (`FUN_200713fc`) itself has **zero static references anywhere in the image**, the same "reached only through
  an indirect/dispatch-table call" dead end this project has hit repeatedly elsewhere (task activation,
  `sys_monitor_task_entry`, etc.). Can't yet say from static analysis alone whether `VDC51` is ever actually
  activated on real shipped IC-7300 units, or is dead capability on this specific model.
- **`VDC50`/`VDC51` are a completely different piece of hardware from the `0xE8100000`/SLV5 peripheral** this
  whole thread is actually about (different bus-matrix slave entirely) — even if `VDC51` turns out to be
  live, that wouldn't by itself prove the SLV5/EGL-OpenVG subsystem is what drives it. The two threads are
  thematically connected (both are display-adjacent) but not yet shown to be the same mechanism.
- **A negative result worth recording**: swept `body.bin`'s full string table for any leftover external-
  display/monitor-mode UI text (`DVI`, `HDMI`, `VGA`, `EDID`, `External Display`, `Second`/`Dual` display,
  common external resolutions) — zero hits. Settings menus in this firmware almost always leave a visible
  string even when gated off by a model check (see the diode-matrix regional-variant precedent), so this is
  a real (if not conclusive) point against a user-facing "external monitor" *feature* specifically — doesn't
  rule out a silent/fixed-purpose secondary output with no menu at all.
- No schematic/BOM evidence found in `notes/ic7300-hardware.md`/`notes/ic7300-signal-chain.md` of an actual
  DVI/HDMI/VGA connector or an LVDS-to-DVI/HDMI bridge chip on the IC-7300's own board (only the already-noted
  `IC1212`/`IC1315` `SN65LVDS1DBVR` LVDS transceivers, role "not yet traced").

**Verdict: plausible, genuinely worth keeping as the leading hypothesis, not confirmed.** Best concrete next
step if pursued: get a schematic/BOM for one of the specific sibling models the user has in mind and check
for an LVDS-to-DVI bridge IC — that would settle it far faster than continuing to chase indirect calls
through static analysis alone.

## Follow-up, same day: real hardware context from the user, and the "connect" check traced — it's not a hardware detect

**User-supplied hardware fact, IC-7610 (same era, different radio in this family)**: has a **TFP410PAP** (TI's
well-known parallel-RGB-to-DVI/TMDS transmitter) between its DVI connector and the rest of the system, and
uses a **separate sub-CPU dedicated to driving the display**, distinct from the main radio-control CPU.
**Confirmed, not a transcription slip**: both the main and display sub-CPU are genuinely the same part,
**`R7S721001VCBG`** — initially flagged here as a likely copy/paste error since it matched the main CPU's own
part number exactly, but the user's source PDF (the IC-7610 service manual) turns out to reverse character
order on copy-paste (a real, reproducible PDF text-extraction quirk in that specific document — worth
remembering if this project ever works with that PDF directly, e.g. via `pdftotext` or a similar
extraction tool, since a naive extraction would silently produce backwards part numbers/text throughout).
**`R7S721001VCBG` is the same specific RZ/A1 part already on record as the IC-9700's own main CPU**
([[ic9700-hardware]]) — notably **not** the same part as the IC-7300's own main CPU (`R7S721000`, a
different specific part within the same RZ/A1H family, see [[memory-map]]). So IC-7610 apparently uses two
full RZ/A1 SoCs of the IC-9700's exact main-CPU part, one purely for display/DVI duty — a genuinely
substantial dedicated graphics computer, which fits a real EGL+OpenVG stack being worth having far better
than a minor touchscreen driver would. **Checked, and it's a dead end for new SLV5 documentation, but turned up a directly relevant official fact
instead**: `R7S721001VCBG` and `R7S721000` are **both plain RZ/A1H parts** (confirmed via Renesas' own
product page and distributor listings) — different specific SKUs/package options within the *same* family
and the *same* hardware manual (`R01UH0403EJ0600`) already exhausted for the SLV5 search, not a different
chip family with its own separate datasheet to check. So there's no second manual to search here. **What the
search did surface, from Renesas' own RZ/A1H marketing copy**: *"With 10MB on-chip SRAM, the RZ/A1H supports
up to 2 Displays with WXGA (1280x800) resolution without the need for external memory."* — an official,
direct confirmation that dual-display output is a real, first-class, marketed capability of this exact chip
family, not a speculative reading of `VDC50`/`VDC51` existing in the SVD. Doesn't confirm the specific
`0xE8100000`/SLV5 register-level identity, but it's solid, independent support for the general
"this chip family is built for exactly this kind of dual-output graphics use case" framing this whole thread
has been assembling piece by piece.

**Is EGL/OpenVG itself open source, could that help trace this?** Nuance worth being precise about:
- EGL and OpenVG are **Khronos Group specifications** (free, public documents), not code. The specific
  function names this firmware calls that match the real spec (`eglGetDisplay`, `eglInitialize`,
  `eglBindAPI`) are standardized — any conformant implementation from any vendor uses those exact names, so
  matching them doesn't identify *which* implementation this is.
- Real open-source OpenVG *implementations* do exist (e.g. Ivan Leben's "Vincent", "ShivaVG") but these are
  software/OpenGL-backed rasterizers aimed at desktop Linux — nothing about their internals would explain a
  vendor-specific hardware bring-up sequence on an embedded ARM SoC.
- **The actual distinguishing names here — `NCGSYS_FrameMemCreate`, `initNativeResource`, `eglStartUp`,
  `vgStartUp`** — are *not* part of the Khronos EGL/OpenVG spec at all. They read as a vendor SDK's own
  **porting-layer hooks**: the small amount of platform-specific glue code an integrator (Icom, or whoever
  wrote this firmware) must implement to plug their own hardware into a portable, otherwise-closed-source
  commercial OpenVG driver. That glue code is normally NOT open source even when the SDK is well-documented.
- **Web search for the exact strings came up empty**: `"NCGSYS_FrameMemCreate"`, `"vgStartUp"` +
  `"initNativeResource"` together, and `"NCGSYS"` alone, returned nothing relevant anywhere indexed online —
  not matched to any known commercial embedded graphics SDK (AmanithVG, Vivante, Imagination, etc. context
  didn't turn up either). Genuinely unidentified; plausibly an obscure/Japanese-market SDK with no
  English-language footprint, or a fully in-house Icom codename. **Tracing this from "the EGL/OpenVG side"
  isn't productive right now** — there's no public source to diff against, and the standard API calls
  themselves don't reveal the vendor.

**More useful: actually traced the "connect" gate condition, and it isn't a hardware/GPIO check.**
`slv5_periph_connect_disconnect_handler`'s branch between "do the full bring-up" and "skip it" is decided by
`FUN_20156174()` — read in full, this function **does not touch any hardware register at all**. It checks a
plain RAM flag and, on first call, lazily allocates a small memory pool via the same generic allocator
(`FUN_20153e60`) used throughout this codebase for ordinary buffer/resource management (seen identically in
`riic1_driver_init` and the SCIF driver-init functions). The gate is "did my memory allocation succeed", not
"is an external cable/device physically present". **This weakens the literal "hot-plug" reading of
connect/disconnect** — it looks much more like this SDK's own generic terminology for "acquire" (connect)
and "release" (disconnect) of a rendering context's native resources, which would run identically whether or
not any physical external display exists. (Not exhaustively proven — `slv5_periph_configure`'s own internal
field checks against caller-supplied config values, and the deeper `FUN_200fe14e(0)` condition also gating
this handler, haven't been individually traced to rule out a hardware check further downstream.)

**Updated overall read, incorporating the IC-7610 fact**: if IC-7610 really does use a separate,
same-family sub-CPU to own its display + the TFP410/DVI path, the most likely explanation is that Icom
licensed or wrote this "NCGSYS" graphics middleware **once** and reused it across whichever CPU in a given
product actually owns the display — the main CPU on IC-7300 (no sub-CPU, drives its own touchscreen
directly), a dedicated sub-CPU on IC-7610 (drives its own panel and, via the TFP410, an external DVI output).
Under this reading, the EGL/OpenVG bring-up code found in **this image (`body.bin`, IC-7300's single main
CPU)** is likely genuine, functioning code for the IC-7300's *own* touchscreen — not dead/vestigial DVI
support — while the actual DVI-specific logic on IC-7610, if it exists as a distinct code path at all, would
live in **IC-7610's own firmware** (very possibly its separate sub-CPU's image, which this project doesn't
have). **This reframes the productive next step**: continuing to dig in the IC-7300 image for DVI-specific
evidence is now a weaker bet than it looked before this check — the natural place to look for real DVI
bring-up logic is a firmware dump for IC-7610 (or whichever sibling model), if one becomes available, as a
genuinely new side thread rather than a continuation of this one.

**What `0xE8100000`/SLV5 most plausibly is now, net of all sessions on this thread**: an internal RZ/A1H 2D
rendering/graphics-acceleration resource that this shared graphics middleware brings up as part of its own
generic startup sequence on *any* product using it — not confirmed to be tied to any specific external
connector on the IC-7300 specifically. Still not confirmed at the register-bit level; still open.

## `queue_driven_task_2001745c` fully resolved: the Voice-recording file-I/O task (2026-08-29, later session)

User's ask, after a triage of which catalogued tasks were only lightly analyzed: pick the best remaining
candidate and dig deeper. Picked this one specifically for its outlier stack size (`0x2000`/8 KB, the
largest in the whole catalog, never explained).

**Renamed `voice_recording_file_task`.** Decompiled the task entry point itself first (already had a plate
comment from the 26th session recording it as a real queue-driven state task, purpose unknown) — its own
body reads a queue for a status tag and toggles a flag via `FUN_200c6374`, unremarkable on its own. The real
identity came from following the data, not the control flow:

- **A literal path string, `C:\IC-7300\Voice`, sits inside this task's own small code cluster**
  (`0x20016fec`, well within the `0x20015e00`-`0x2001746c` span this task's code occupies). Checked its two
  references directly:
  - **`voice_file_check_todays_filename`** (renamed from `FUN_20016dd4`, `0x20016dd4`): builds a date-stamped
    filename via the already-named `rtc_shadow_read_atomic()`/`build_date_filename()` helpers, concatenated
    onto the `C:\IC-7300\Voice` path, then compares it against a candidate. Deriving a filename from "the
    current date/time" is a strong, specific signal for *starting a new recording* (playback would need to
    open a user-selected *existing* file, not one just computed from "now").
  - **`voice_file_io_state_machine`** (renamed from `FUN_20017000`, `0x20017000`): a real 4-state (open →
    process → close → idle) file-I/O state machine. Builds the full path (`C:\IC-7300\Voice` + an optional
    subdir/filename param), manages a 4-slot ring buffer of pending blocks (`param_1 + index*8`, index mod
    4), and — the key confirmation — **posts commands through `file_rpc_post_command`** (command IDs `6` and
    `9`, individual semantics not decoded) — **the exact same SD-card file-RPC service already established
    as `sdcard_file_rpc_dispatch_task`'s own dispatch mechanism** (see this file's `civ_command_dispatch_task`
    retraction section). This is a genuine, confirmed real *client* of that service — the RPC dispatcher's
    own investigation never identified a concrete caller, so this closes a real gap on both sides at once.
- **The flag-toggle helper `FUN_200c6374` (not renamed — still a shared/generic-looking primitive, not
  task-specific) sits inside a substantial, separate filesystem-driver module** (`0x200c6300`-`0x200cc300`ish)
  with its own internal debug-log strings: `"FS_TK"`, `"FS_CTL"`, and several `"GRP_FS: ..."` formatted trace
  messages (file/buffer reference counting, "file still busy", "file not blocked", block I/O with
  `blk_shift`). This is a real embedded filesystem driver layer sitting underneath the file-RPC service —
  not chased further this session (out of scope for identifying the task itself), but worth remembering as
  a distinct, substantial subsystem (à la the `SLV5` graphics module) if a future session wants to fully map
  the storage stack.

**Bottom line**: `voice_recording_file_task` is the file-I/O half of the SD-card voice-recording feature —
opens/creates a date-named file under `C:\IC-7300\Voice`, streams data to it in blocks through the
already-known file-RPC service. This directly strengthens (doesn't yet fully confirm) the `audio_buffer_task`
pair's long-standing "plausibly circular audio buffer manager for SD-card WAV record/playback" hypothesis —
the natural reading is now that `audio_buffer_task_2006bb58`/`2006c2c4` manage the live PCM ring buffer while
this task manages writing that buffer's content out to the SD card as a file, i.e. the two are very likely
two halves of one feature, not independently-uncertain guesses anymore. Not yet independently proven (no
direct call/queue link between the two subsystems has been traced) — a good next step if this thread is
picked up again: check whether `audio_buffer_task`'s ring buffer and this task's queue messages share a
common producer, which would nail the connection directly.

**Correction (2026-08-30, next session — see the `voice_tx_memory_*` section below)**: this "two halves of
one feature" reading turned out to be wrong. `audio_buffer_task_2006bb58`/`2006c2c4` read from a *different*
SD-card folder (`C:\IC-7300\VoiceTx`) than this task's own `C:\IC-7300\Voice` — they're sibling features
(TX voice-message playback vs. this task's own recording) sharing the same file-RPC plumbing, not two
halves of one feature. Recorded here rather than silently edited away, per how this project tracks
corrections.

## `audio_buffer_task` pair fully resolved: TX Voice Memory playback, not the record-side counterpart (2026-08-30)

User's ask, continuing the task-catalog triage: dig into the `audio_buffer_task` pair next.

**Renamed `voice_tx_memory_control_task`/`voice_tx_memory_stream_task`.** Decompiled both task entry points
fresh — each is a state machine reading its own state byte from a shared control struct (`DAT_2006c3d4`,
offsets `+4`/`+5`), dispatching to a distinct set of sub-handlers, confirming the existing "sibling state
machines sharing state" read from the 26th session. The real identity, again, came from a literal path
string rather than the control flow:

- **`"C:\IC-7300\VoiceTx"`** (`0x2006b39a`) sits inside `voice_tx_list_messages` (renamed from
  `FUN_2006b2c4`, `voice_tx_memory_control_task`'s state-5 handler) — **note: `VoiceTx`, not `Voice`** — a
  different SD-card folder from `voice_recording_file_task`'s own `C:\IC-7300\Voice`. This one function does
  a real directory listing: builds the path, calls `FUN_200bc8b4` (which posts file-RPC command `0x17`,
  "list"), then for each returned entry builds a full path and calls `FUN_2002232c` with two fields from a
  per-entry struct — populating some kind of message index.
- **`voice_tx_resolve_message_slot`** (renamed from `FUN_2006ad30`, reached from `voice_tx_memory_control_task`'s
  state 1 via `FUN_2006b99c`): converts an ASCII numeric string to packed nibbles, then **binary-searches a
  sorted lookup table** (`DAT_2006a560`-based) to resolve that number to a specific file — exactly the shape
  you'd expect for "resolve TX Voice Memory slot N (1-8, the IC-7300's real documented feature) to its
  backing file."
- **`voice_tx_read_block`** (renamed from `FUN_2006af28`, called from **`voice_tx_memory_stream_task`**'s
  states 1 and 5 — confirming task B, not task A, is the actual data-reader): wraps `FUN_200bc754`, which
  posts file-RPC command `0x13` ("read at offset"). The "ring-buffer wraparound" shape the 26th session
  originally flagged (position math against a size field at `DAT_2006c404+0x30`) is fully explained by this
  — it's buffered file-read position tracking (how far into the file the next read should start), not a raw
  PCM/hardware ring buffer.

**This also rounds out the file-RPC service's command map**, previously only partially known: `6` = open
(seen from `voice_recording_file_task`), `9` = a second write/append-shaped op, `0x13` = read-at-offset,
`0x17` = list directory. Individual field semantics within each command's payload still not decoded.

**Correction to last session's own speculation** (see the correction note added just above, in the
`voice_recording_file_task` section): this pair is **not** the ring-buffer/audio-hardware half of that
task's recording feature — it reads a *different* folder entirely. The real relationship: two sibling
features (TX voice-message **playback** vs. voice **recording**) that happen to share the same underlying
SD-card file-RPC infrastructure, not two halves of one feature. Good general lesson for this thread: a
shared mechanism (same RPC service, same "audio + SD card" flavor) doesn't imply the same feature — the
actual folder path settled it immediately once found, where the control-flow shape alone was ambiguous.

**Still open, not chased this session**: neither task's own code touches SSIF/DAC hardware directly
(consistent with the already-established pattern that hardware access happens only in the ISR/event-handler
layer below the task layer — see this file's "does any catalogued task touch the DSP or `DRESD` directly"
section) — so the actual "decoded WAV samples out to the transmit audio chain" step happens somewhere below
these two tasks, not found here. Also not decoded: the individual field layout of file-RPC commands `6`/`9`/
`0x13`/`0x17`'s payload structs, or exactly what `FUN_2002232c` (called per listed message) does with each
entry.

## `FUN_2007ef5c` fully resolved: the master graphics lifecycle task, and it's what starts the whole EGL/OpenVG thread (2026-08-30)

User's ask, continuing the task-catalog triage: look at the UI/display task next — the catalog's thinnest
entry ("allocates screen objects, runs a message loop", entry point never even renamed).

**Renamed `ui_graphics_lifecycle_task`.** Decompiled it fresh and immediately got the biggest single payoff
of this triage: **its very first action is calling `graphics_stack_startup_egl_openvg()`** — meaning this
task is the actual, concrete starting point of the whole EGL+OpenVG/SLV5 subsystem this file's earlier
sessions traced structurally but never tied to a specific caller. That gap is now closed.

**Two real EGL surfaces created, both confirmed via their own error strings (genuine standard EGL calls,
not guessed from shape):**
- **`egl_create_window_surface`** (renamed from `FUN_20079524`): creates the real, on-screen window —
  **480×272**, the IC-7300's actual documented touchscreen resolution. Full standard sequence:
  `eglChooseConfig` → `createNativeWindow` → `showNativeWindowEx` → `eglCreateWindowSurface` →
  `eglSurfaceAttrib` → `eglCreateContext` → `eglMakeCurrent`.
- **`egl_create_pixmap_surface`** (renamed from `FUN_2007a180`): creates an **off-screen** pixmap surface —
  **960×552**, exactly 2× the window's linear dimensions in both axes. Same EGL config/context sequence,
  `eglCreatePixmapSurface` in place of the window call.

**The main loop is a clean 2-state lifecycle, not really "a message loop" in the traditional sense** (that
framing from the original 26th-session note undersold it): blocks on an event flag each iteration, then:
- State 1 → **`ui_graphics_buffers_init`** (renamed from `FUN_2007ef08`): clears several fixed-size scratch
  buffers, sets 3 ready flags.
- State 2 → **`ui_graphics_present_frame`** (renamed from `FUN_2007ee68`): the actual frame present. Blits a
  region from the pixmap surface into the window surface (the blit call's width parameter, `0x3c0`/960,
  matches the pixmap's own width — confirms the pixmap really is the blit source), then calls what's very
  likely `eglSwapBuffers` (`FUN_20079a88`) on both surfaces. **If this fails while the task was in the ready
  state, the task deliberately exits its main loop** — a real, intentional error-exit path (surface-lost
  handling), not a bug or an unreached branch.

Loop exits on a byte flag reading `-1`, then both EGL surfaces/contexts are torn down cleanly
(`eglDestroySurface`/`eglDestroyContext`-shaped calls, not individually named).

**Open, not resolved this session**: the exact purpose of the pixmap being precisely 2× the window's
dimensions — genuinely ambiguous between "supersampled/anti-aliased offscreen render target, downscaled on
blit" and "a larger fixed canvas the window only ever shows one 480×272 corner of" (the observed blit call
passes the window's own dimensions as the copy size, not a scaled-down size, which is *consistent* with
either reading — a true downscale blit would typically take separate source/dest rectangles, which this
call's argument shape doesn't obviously show, but the relevant blit primitives weren't decompiled deeply
enough to be certain). Worth settling if this thread is picked up again by reading `FUN_200fffea`/
`FUN_200fff8e` (the two blit functions used, currently unnamed) in full.

**Bottom line**: this closes out the task-catalog triage's original four candidates
(`voice_recording_file_task`, the `voice_tx_memory_*` pair, and now this one) — the only task with a
real-world purpose still not pinned down is `status_poll_task_200095d8`.

## Traced the real display-hardware-adjacent init path: genuine multi-display architecture found, but not tied to the 960x552 pixmap (2026-08-30)

User's question, following the `ui_graphics_lifecycle_task` resolution: could the 960×552 pixmap surface be
intended for a planned external display, and did anything trace how the code initializes the actual
display/graphics hardware interface, checking for real dual-display signs there (not just the
`VDC50`/`VDC51` SVD-table-level evidence from the earlier "external monitor" theory session)?

**Traced several real layers below the EGL abstraction, all the way to a genuine architectural finding.**
Both `egl_create_window_surface`'s `createNativeWindow` and `showNativeWindowEx` calls, and
`egl_create_pixmap_surface`'s `createNativePixmap` call, route through a small (`3`-entry) category
dispatcher — renamed **`native_resource_dispatch`** — which looks up category `8` ("native platform
resource manager", registered during `initNativeResource`/`FUN_200fe2ec` via a call literally named
`FUN_2007d8e8(8, ...)`) and hands off to a **runtime-populated 16-entry jump table** at `0x20357414`,
indexed by sub-operation (`0`=create pixmap, `6`=create window, `10`=show window ex — this table itself
*is* present in the static image, unlike some of this codebase's other runtime-only tables).

- **`createNativePixmap` (sub-op 0) → `native_pixmap_alloc`** (renamed from `FUN_200fe5e4`): confirmed to be
  a **plain memory allocation** — computes bits-per-pixel from a format code, aligns width, and allocates
  `width_aligned × height × bpp/8` bytes via the codebase's generic heap allocator (`FUN_201581c4`). No
  hardware register touched anywhere in this function. **This settles the specific "does the 960×552 pixmap
  feed a display" question: it can't, structurally** — pixmaps in this native platform are pure off-screen
  RAM, with no attachment mechanism to any physical output at all.
- **`createNativeWindow` (sub-op 6) → `native_window_link_context`** (renamed from `FUN_200fe8d6`): not a
  buffer allocator — validates format/dimension compatibility between two resource handles and registers the
  pairing into one of up to 8 general-purpose slots. Not display-count-specific.
- **`showNativeWindowEx` (sub-op 10) → `native_show_window_multi_display`** (renamed from `FUN_200feaae`):
  **this is the real find.** It takes a display-selection bitmask from the caller, ANDs it against
  `*(DAT_200fedb8+4)` — a global "which displays are currently available" mask — and then **iterates
  bit-by-bit over the result, calling a per-display attach function
  (`native_display_attach_window`, renamed from `FUN_200fe15a`) once for every set bit**, passing the
  display index each time. This is genuinely, structurally written to support attaching one window to more
  than one simultaneous display output — not hardcoded to a single display the way a single-screen-only
  design would be.

**Where this hits a real static-analysis wall, not a stopping point I chose**: `*(DAT_200fedb8+4)`
(`0x20390a34`) reads as blank `0xFFFFFFFF` in the static image — the exact same "runtime-populated, needs
live hardware" signature already established for `kernel_start`'s own mystery task descriptor
(`0x203907c4`) elsewhere in this file. There is no way to determine from the static image alone whether more
than bit 0 of that mask is ever actually set on real IC-7300 hardware — that's a live-JTAG question, not
something more careful static reading would resolve (consistent with this project's other confirmed dead
ends of this exact shape).

**Answer to the user's question, precisely**: yes, the native graphics platform genuinely supports multiple
simultaneous displays as a real architectural feature at this layer (a bitmask-driven attach loop, not a
single hardcoded display target) — this is stronger, more direct evidence for "they built this with
multi-display in mind" than the earlier `VDC50`/`VDC51` SVD-table argument, which only showed the *raw
timing peripheral* has two channels. But the specific **960×552 pixmap is not itself evidence of this** —
it's confirmed to be plain memory with zero path to any display-attach code. If IC-7300 (or a sibling model)
ever does drive two outputs, the mechanism is this bitmask/attach system operating on the *window* surface,
not the pixmap — and whether it ever actually does is now pinned on the same "needs live hardware" wall as
`kernel_start`'s task, not on anything left unexamined in the static image.

Renamed in Ghidra: `native_resource_dispatch`, `native_pixmap_alloc`, `native_window_link_context`,
`native_show_window_multi_display`, `native_display_attach_window`. Not chased further this session:
`FUN_2007d050` (what `native_display_attach_window` forwards each per-display attach/detach to — the next
candidate if this thread is picked up again, on the chance it reaches down toward real `VDC5`/hardware
register territory).

## Quick follow-up: does the BMP screen-capture feature use the 960x552 pixmap? No. (2026-08-30)

User's question, following the multi-display/pixmap trace above: does `bmp_capture_task` (the
already-resolved screen-capture-to-SD-card feature) draw from the 960×552 off-screen pixmap surface?

**Checked directly and conclusively — it doesn't.** `bmp_capture_write_file`'s `BITMAPINFOHEADER`
construction uses a width constant that decodes to exactly `480` (`0x1e0`, `egl_create_window_surface`'s own
width). More directly: `bmp_capture_convert_pixels_to_bgr24` (renamed from `FUN_200aa2e4`, the actual
32bpp→24-bit-BGR pixel converter) iterates a fixed pixel count, `DAT_200aa62c`, which reads as `130,560`
decimal — **exactly `480 × 272`**, not `960 × 552` (`529,920`). The screen-capture feature captures the real
window/touchscreen resolution, full stop; it has no connection to the pixmap surface at all.

This is one more data point against the pixmap being anything other than what it already looked like: an
internal render-side detail of `ui_graphics_lifecycle_task`'s own presentation pipeline, not a resource any
other examined subsystem (display-attach code, screen capture) treats as a second, higher-resolution "real"
canvas.

## `sys_monitor_task_entry` moved from "examined" to "fully resolved" (2026-08-30)

User's ask, finishing the task-catalog triage: get `sys_monitor_task_entry` (marked "examined" — its own
loop body was already well documented, but its own startup code sat behind the project's known ARM/Thumb
disassembly bug) to "fully resolved."

**Re-verified the activation dead end properly before doing anything else**, given the RIIC xref-tool
lesson from an earlier session: a fresh raw literal-byte search for `0x20361318` (this task's descriptor
address) across the whole image found **zero references anywhere** — confirms the existing plate comment's
claim rather than trusting it blindly. This really is a permanent static-analysis wall, the same class as
`kernel_start`'s own mystery task descriptor.

**The task's own startup code was the real remaining gap.** `sys_monitor_task_entry` registers two event
handlers and executes a one-time `SWI(1)`, but all three targets (`0x20005960`, `0x200059b4`, `0x200b940c`)
were sitting behind Ghidra's known ARM/Thumb disassembly-context bug — decompiles were either garbage or
(for `0x200b940c`) not even a defined instruction. Read all three manually via `arm-none-eabi-objdump`
against `scratch/unpacked/142/body.bin` first, which already gave a solid read:
- `0x200b940c` (`SWI(1)`'s target): clean ARM — `TLBIALL` → `ICIALLU` → a call to `0x200053ac` (a
  `CLIDR`/`CSSELR`/`CCSIDR`-walking full data-cache clean+invalidate, the textbook ARMv7 idiom) → `BPIALL`
  → read `SCTLR`, clear/set a couple of bits, then explicitly set `SCTLR.C`/`SCTLR.I`/`SCTLR.Z` (D-cache,
  I-cache, branch prediction enable). Read as the one-time boot-to-running cache/MMU state transition.
- `0x20005960`/`0x200059b4`: near-identical ARM shape each — a kernel-primitive call, a shared-struct
  store, a counter decrement, a second kernel-primitive call, then an `SPSR` restore. Read (correctly, as
  it turned out) as some kind of interrupt-handler epilogue, but under-read its actual significance.

**User then fixed the ARM/Thumb disassembly context at all three addresses via the GUI.** Re-decompiling
confirmed the manual reads exactly and revealed one of them to be far more significant than the objdump
shape alone suggested:
- **`irq_context_switch_id0`/`irq_context_switch_id86`** (renamed from `handler_id0_probe`/
  `handler_id86_probe`, registered for event ids `0`/`0x86`): **not simple IRQ epilogues — full FreeRTOS
  task context-switches, structurally identical to `swi_handler`'s own already-documented scheduler logic.**
  Same current-vs-next-task pointer pair at `0x20005954`, the same `coproc_moveto_Context_ID` (ASID) write,
  the same lazy-FPU `Coprocessor_Access_Control` handling, the same indirect jump into the new task's saved
  context. This means these two are a **second, hardware-IRQ-triggered entry point into the identical
  scheduler mechanism `SWI(0)` provides for the software-triggered case** — a completely sensible RTOS
  architecture (SVC-triggered reschedule + IRQ-triggered reschedule, both converging on the same core
  logic), and a genuinely new structural fact about how this firmware's scheduler actually gets invoked, not
  something this project had previously connected. Not confirmed: which physical peripheral/GIC line feeds
  event id 0 specifically (event id 86 similarly unconfirmed) — the natural guess is one or both are the
  OS-tick-timer interrupt, but that's inference from shape, not yet independently checked against a real
  timer peripheral's IRQ line.
- **`enable_mmu_caches_branch_predictor`** (created as a proper Function and named at `0x200b940c` — it had
  no Function/instruction defined in Ghidra at all before the fix): decompile matches the manual objdump
  read exactly, function-name for function-name (`coproc_moveto_Invalidate_unified_TLB_unlocked`,
  `coproc_moveto_Invalidate_Entire_Instruction`, `coproc_movefrom_Control`/`coproc_moveto_Control` for
  `SCTLR`). One genuinely new piece past what objdump alone could show: after enabling the caches, it also
  calls `FUN_200b9270`/`FUN_200b9288` and zeroes/sets several fields of a struct at `DAT_200b9384` —
  GIC-adjacent-looking bookkeeping, not chased further this session.

**Status moved to fully resolved.** The task's own behavior — event-handler registration, the `SWI(1)`
cache/MMU transition, and the already-documented forever-loop — is now completely characterized. Only its
activation trigger remains open, and that's accepted as a permanent static-analysis limit of the same kind
already standing for `kernel_start`'s task, not an unfinished thread. This closes out the task-catalog
triage entirely except for `status_poll_task_200095d8`'s real-world purpose.

## `status_poll_task_200095d8` fully resolved: the band-scope's real-time FFT engine (2026-08-30)

User's ask, closing out the task-catalog triage: look at the last remaining "purpose not identified" task.

**Renamed `spectrum_scope_fft_task`.** Decompiled the task entry and its two "small helper" dispatches from
the 26th session's plate comment. The identity came from actually reading `FUN_20008358` (one of the two
"status==0" branch calls, renamed `spectrum_scope_fft_and_dbscale`) in full — unambiguous, not inferred from
shape alone:

1. A bit-reversal permutation over 512 elements — the standard FFT input-reordering step.
2. A textbook radix-2 Cooley-Tukey butterfly loop (stage size doubling each pass, twiddle factors read from
   a nearby cos/sin table) over a 512-element interleaved real/imaginary float array.
3. Post-FFT: per-bin magnitude-squared (`real²+imag²`, using the real-FFT conjugate-symmetry pairing
   `bin[i]`/`bin[512-i]`), a sqrt/log-shaped scale (`FUN_20185810`) times 10 (classic `x·log10(power)`-style
   dB conversion), then clamped/mapped into a byte `0`-`255` against a **per-mode min/max threshold pair**
   (indexed by a mode byte) — 256 output bytes total.

**This is a real-time spectrum analyzer computation, full stop** — the actual FFT magnitude data behind the
IC-7300's band-scope display. The task's own loop (renamed function `spectrum_scope_fft_and_dbscale`'s
caller) turned out to be a clean **double-buffered producer/consumer pipeline**: waits on an event flag,
checks two status bytes gating "not ready" vs. "ready" paths, and when ready, picks one of two alternating
512-float (`0x800`-byte) sample buffers based on a flag the producer sets (avoiding a read/write race with
whatever fills the buffers — plausibly an ADC/DMA sample-capture ISR, not traced this session), runs the FFT
on it, and releases what looks like a lock afterward. A companion function
(renamed **`spectrum_scope_buffers_reset`**) clears all the related buffers — the 256-byte dB output array,
both `0x800`-byte sample buffers, and a couple of smaller ones — consistent with a scope on/off or
mode-change reset.

**Relationship to [[band-scope-state]], not yet nailed down but a natural fit**: that file documents the
scope's *frequency-axis* state (`g_scope_state_mode`/`g_scope_freq_low`/`g_scope_freq_high`, live in
`g_radio_ui_state_base` at `0x2040376c`) and the frequency→screen-position mapping
(`scope_freq_to_position`). This task's per-mode dB threshold table lives at a different base
(`0x203de174`, checked directly — not the same address as `g_radio_ui_state_base`), so the two structures
are confirmed *not* identical, but thematically these read as the two halves of the same on-screen feature:
this task computes each bar's *height* (dB-scaled magnitude), `band-scope-state.md`'s functions compute each
bar's *x-position* (frequency mapping) and the mode/span selection both evidently key off. Worth a future
session tracing whether they share a producer/trigger, but not asserted as the same struct.

**Bottom line**: this closes out the task-catalog triage in its entirety. Every task in the 12-entry catalog
now has both a fully-characterized body and a resolved real-world purpose, except the two genuine,
independently-reconfirmed static-analysis dead ends (`kernel_start`'s own descriptor,
`thunk_FUN_2007ea68`'s peripheral identity) that need live JTAG, not more static reading.

## `periodic_poll_task_20014384` fully resolved: it's the RTTY decode-log task, a real gap in the "triage complete" claim (2026-08-30)

User's prompt: `periodic_poll_task`'s name was still generic despite being marked "confirmed" — is there
something unverified there? Checked, and yes: the previous session's plate comment on this task literally
said "`FUN_20015628`'s exact purpose not chased" — "confirmed" only ever meant "the body is real code, not
garbage," never "the purpose is known." This slipped through the task-catalog triage's earlier "every task
now fully resolved" claim, which was premature.

**Renamed `rtty_decode_log_poll_task`.** The loop itself is trivial (`itron_trampoline_delay(5)` → call →
store one byte), so the real content is in what it calls, `rtty_decode_log_service` (renamed from
`FUN_20015628`) — a small state machine gating on a "done" flag, dispatching on a mode byte to one of two
handlers. Followed the mode-1 handler, **`rtty_decode_log_write`** (renamed from `FUN_20015358`), which
settled it immediately: builds a path under a literal string, `"C:\IC-7300\Decode\Rtty"`, appends a
per-format filename suffix from a small table, and does FatFS-shaped open/write/close calls (the same
`0x2003bXXX` helper cluster and `0x44`/`0x46` command-ID family already seen in `bmp_capture_write_file`) to
write a decoded-text log file.

**Checked the format-suffix table directly rather than guessing**: its two populated entries resolve to
literal `".txt"` and `".htm"` strings — confirms the RTTY decoder can log to either a plain-text or an HTML
file (the mode byte selects output *format*, not a different digital mode as first guessed from the shape
alone).

**This is the IC-7300's real, documented RTTY-decode-to-SD-card logging feature.** Every 5 ticks, this task
services the decode log state machine and records whether work happened; the actual file write only fires
when the log service's internal conditions are met (new decoded content ready, presumably signaled by
whatever runs the actual RTTY demodulation — not traced this session, a natural next thread if this general
area is revisited).

**Correction to last session's own "triage complete" claim**, recorded rather than silently fixed: the
bottom-line summary in `notes/kernel-rtos.md` previously stated every task had a resolved purpose once
`spectrum_scope_fft_task` was done — this task was the miss, caught only because its name was still
generic and the user asked about it specifically. Good general lesson for this thread: a task marked
"confirmed" purely because its *body* decompiles cleanly is not the same claim as its *purpose* being
known — worth checking generic-looking names even after a triage is declared complete.

## `first_task_entry` looked at again: deepened, a wrong 24th-session claim corrected, but genuinely kernel-internal (2026-08-30)

User's prompt: `first_task_entry`'s status ("generic ITRON/RTOS message-dispatch loop") is the vaguest
description left in the catalog — worth a closer look too?

**Yes, and it turned up a real correction, not just more depth.** The 24th session's plate comment already
had a fairly deep read of this task (queue-receive loop, looks up a handler via
`msg_dispatch_lookup_trampoline` → `SWI(0)`, calls it) and named the trap's target
`resolve_and_invoke_msg_callback`, plus flagged a good, concrete open question: `FUN_2002b29c` (the
cold-boot/power-state dispatcher with zero direct callers anywhere) might be reached as a registered
callback through this exact mechanism.

**Followed that thread and found the specific attribution doesn't hold up.** `resolve_and_invoke_msg_callback`
only ever returns small integer status codes (`0`/`0x80`/`0x81`) — never anything resembling a function
pointer. `first_task_entry`'s own loop treats the trampoline's return value as a callable code pointer
(`(*pcVar2)(...)`) — calling through a raw `0x80` or `0x81` as a code address would crash immediately at
boot, which this task evidently doesn't do. So the specific claim "`msg_dispatch_lookup_trampoline` resolves
to `resolve_and_invoke_msg_callback`" is wrong, or at minimum unproven — the real answer needs the same
"how does `SWI(0)` select which kernel operation to run" question this file's own "Open questions" section
already lists as project-wide unresolved, not something newly broken here.

**What the re-examination did establish solidly**: `resolve_and_invoke_msg_callback` and
**`ready_list_requeue_by_priority`** (renamed from `FUN_201881d0`, which it calls) are genuine
FreeRTOS/ITRON-shaped **scheduler-internal bookkeeping** — validates a "message record" struct, then walks
and requeues linked-list nodes across a priority-indexed table (`DAT_20188344`, bounded by a max-priority
constant), using the same `0x20187xxx` kernel-internals helper cluster `itron_act_tsk`'s own real
implementation (`FUN_201888f4`) lives in. This is real, low-level kernel service-task machinery — plausibly
analogous to FreeRTOS's own Timer/Daemon service task (a dedicated task that waits on a queue and executes
deferred kernel-level work per message, exactly matching this task's own shape), though not confirmed to
literally be that same mechanism.

**Net effect on the open `FUN_2002b29c` caller question**: weaker, not stronger. The dispatch mechanism
doesn't look like a generic "register any function pointer as a callback here" table on closer inspection —
it looks like fixed, specific scheduler bookkeeping (priority/ready-list management), which makes "an
arbitrary hardware-init dispatcher gets invoked through this same path" a less natural fit than the 24th
session's comment assumed. Still a live open question; just without the concrete path to an answer that
comment implied.

**Where this leaves `first_task_entry`, honestly**: genuinely deepened — this project now understands its
two real callees far better than "a generic message-dispatch loop" suggested — but what's underneath is
real kernel-internal machinery, not a nameable application feature the way `voice_recording_file_task` or
`spectrum_scope_fft_task` turned out to be. Recording this as a distinct, legitimate category (kernel-internal,
not mystery, not a feature) rather than forcing it into "fully resolved" or leaving the old "generic loop"
description standing uncorrected.

## The real CI-V command dispatcher found, and a genuine undocumented command (0x2A) confirmed (2026-08-30)

User's ask: find the CI-V command table/handler and check for undocumented commands — picking up exactly
where the 29th session's "civ_command_dispatch_task retraction" section left off (see above): "Only the 4
direct readers [of the RX-ready flag global] were checked at the top level — their own callers weren't
individually walked." This session walked that chain to the end.

**The chain**: `civ_frame_rx_statemachine` stores a completed RX frame into a shared buffer pointed to by
`DAT_200115c8` (RAM `0x20396ad4`). That pointer is *also* held by a second, independent global,
`DAT_2000b210` (found by reading `DAT_200115c8`'s actual pointer *value* and searching for references to
that literal address rather than to the pointer-variable's own address — the earlier session's search only
covered the latter, which is why it stalled). `DAT_2000b210` sits in a cluster of ~20 sibling globals
(`0x2000b20c`-`0x2000b254`) belonging to a completely different code region (`0x2000axxx`-`0x2000bxxx`,
far from the SCIF0 driver's own `0x20010xxx`-`0x20012xxx` cluster) — this is the actual application-level
CI-V consumer, not anything previously named.

- **`civ_rx_frame_stage_and_dispatch`** (renamed from `FUN_2000b258`, called from 3 sites in unrelated
  polling loops — serviced piggybacked on a periodic tick, not a dedicated CI-V task): on seeing the RX-ready
  flag set, copies the received frame's payload (`RX_buf+1` = src/cmd/subcmd/data) into a scratch buffer
  (`DAT_2000b228`) and the frame length into a small work struct, then calls the real dispatcher, then — if
  the dispatcher produced a reply — copies the reply back into the RX buffer at offset `0x66` with its
  length at offset `0xca`. This is exactly the `pcVar4+0x66`/`pcVar4[0xca]` pair the *TX* side
  (`FUN_20011384`, `0x20010xxx` cluster) was already known to read to build an outgoing frame — closes the
  loop between RX and TX that was previously only traced halfway from each end.
- **`civ_dispatch_lookup_validate`** (renamed from `FUN_2000b03c`): reads the frame's cmd byte
  (`g_civ_rx_copy_buf+1`), rejects anything `>= 0x2b`, then indexes **`g_civ_cmd_table`** (renamed from
  `DAT_2000b250`'s pointed-to table, base `0x2018aa2c`, 43 entries × 8 bytes, one per possible cmd byte
  `0x00`-`0x2A`): `{u8 handler_base_idx; u8 pad[3]; char *subcmd_list}`. `subcmd_list` is a byte string of
  accepted subcommand values terminated by `0xFD`; a leading `0xFE` sentinel means "this command doesn't
  validate a subcommand byte at all, always dispatch to `handler_base_idx`" (used for VFO-select/scan/
  split/send-CW-message — commands whose data isn't a simple enum). A real match adds the subcommand's
  position in the list to `handler_base_idx`, giving the final index into **`g_civ_handler_table`** (renamed
  from `DAT_2000b234`, same base region immediately following the first table — `0x2018ab84` — confirmed
  contiguous: `0x2018aa2c + 43*8 == 0x2018ab84` exactly): 16 bytes/entry, `{u8 permission_flags; 3 packed
  length-bound bytes; void *handler_fn}`.
- **`civ_dispatch_invoke_handler`** (renamed from `FUN_2000acd8`): permission-gates the call against a
  current-mode byte (`*DAT_2000b230`, 3 possible modes) and the entry's flag byte, then calls
  `handler_fn(remaining_length)` through the function pointer at entry+4, and on success/failure paths
  clears the two "reply pending" flags (`RX_buf[0xcb]`/`[0xcc]`) the earlier session had found written by
  `civ_frame_rx_statemachine` but never traced to a reader — that reader is this function, closing that
  loose end too.

**Cross-checked the whole table against the real manual** (user supplied the exact location this session:
`docs/IC-7300_ENG_FM_12b.pdf`, pages 19-2 through 19-13, full "Command table" and "Data
content description" sections). Every `handler_base_idx == 0` slot (meaning: `civ_dispatch_lookup_validate`
outright rejects the command, no handler at all) matches a **real gap in the manual's own command list**:
`0x0C`/`0x0D` (manual jumps `0B`→`0E`), `0x12` (jumps `11`→`13`), `0x1D` (jumps `1C`→`1E`), `0x1F`/`0x20`
(jumps `1E`→`21`), `0x22`/`0x23`/`0x24` (jumps `21`→`25`), `0x29` (manual's table ends at `28 00`, nothing
after). This is strong, independent confirmation that `g_civ_cmd_table`'s ID space really is the literal
CI-V wire command byte (unlike the earlier, retracted `sdcard_file_rpc_dispatch_task` false lead, whose
table shape looked superficially similar but whose IDs disagreed with the manual at command `0x03`). Every
implemented command's decoded subcommand list also matches the manual closely where checked in detail (e.g.
`0x28`'s single subcommand `0x00` — manual: "28 00, data 00 to 08" — matches exactly; `0x07`'s
`00/01/A0/B0` — manual: VFO A/VFO B/equalize/exchange — matches; `0x0E`'s 14-entry scan list matches the
manual's scan-mode table one-for-one).

**The one exception: `0x2A` is real and implemented, with no manual entry anywhere.** `g_civ_cmd_table[0x2a]`
has `handler_base_idx = 0x8f` and a genuine (non-`0xFE`) subcommand list accepting exactly one value,
`0x01` — not a stub, not a duplicate alias, not zeroed. The manual's command table (`IC-7300_ENG_FM_12b.pdf`
p.19-8) ends at `28 00` with no `0x29` or `0x2A` entry at all, in any sub-table, anywhere in the 12-page
command reference. **This is the undocumented CI-V command** the original investigation (28th/29th sessions)
set out to find.

**`civ_cmd_2a_handler_UNDOCUMENTED`** (renamed from `FUN_20010710`, the real `0x2A 01` handler,
`g_civ_handler_table[0x8f]`'s function pointer): takes one further data byte (min=max length 1, matching
the manual-style `00 to 0x03`-shaped commands), read from a small shared state struct
(`*(DAT_20010868+3)`, a struct also touched by 8 sibling handler functions in the same `0x20010xxx`
cluster — an ordinary "current handler state" scratch area, not `0x2A`-specific) — not yet traced back to
confirm it's literally the wire data byte verbatim, but the shape (0/1/2/3 four-way branch) matches every
other simple enum-style CI-V command in this firmware:
- `0`: calls `FUN_20066c14(0)` — "disable"
- `1`: runs a validation chain (`FUN_20066720`/`FUN_2005361c`/`FUN_200623bc` checked against a frequency
  ceiling at `DAT_200108ac+0x300`/`FUN_20062b3c`/`FUN_2001344c`) and only on success calls a 9-function
  subsystem re-sync (`FUN_200663d8`, itself calling `FUN_2002fd94(1)`/3 more `FUN_20033xxx` calls/
  `FUN_2005361c` again/`FUN_20065db8`/`FUN_20058fec`/`FUN_2004b74c`/`FUN_20061020`) then `FUN_20066c14(1)`
  — "enable, gated on a frequency check and several subsystem preconditions"
- `2`/`3`: call `FUN_20066c38(1)`/`FUN_20066c38(2)`, a sibling function with its own internal state check
  (`*(DAT_20066eac+3)`) and flag writes (`DAT_20066eac+1`/`+2`)

`FUN_20066c14` is a real hardware access, not bookkeeping: it bit-ORs two registers
(`DAT_2001f50c`/`DAT_2001f510`) in tandem — both get the same enable bit written into two different bit
positions each, the classic shape of driving two GPIO/peripheral pins together — and zeroes a 3-field
status struct (`DAT_2001f514`/`518`/`51c`). **Genuinely a guarded hardware enable/disable toggle, not a
no-op or an alias of a documented command.**

**What it does isn't identified yet.** `DAT_2001f50c`/`DAT_2001f510` are RAM addresses (`0x2001f5xx`, on-chip
RAM range), not raw MMIO — they're a shadow/staging copy of *something*, not directly a GPIO peripheral
register, so identifying the real pin needs tracing where this shadow state eventually gets flushed to real
hardware (a register write elsewhere, not found this session) or cross-referencing against the schematic
if a plausible candidate net turns up. The frequency-ceiling gate on the "enable" path (`DAT_200108ac+0x300`)
is the most promising lead for guessing *domain* (something that's only valid below some frequency —
consistent with, but not proof of, an antenna-tuner-adjacent or band-limited RF-chain control, distinct
from the already-documented `1C 01` tuner command since that one's fully accounted for separately) — not
confirmed.

**Open items for a future session**:
1. Trace `DAT_2001f50c`/`DAT_2001f510` to their real hardware sink to identify the actual pin/peripheral
   `0x2A 01` controls — the single most valuable next step, likely resolves what this command is *for*.
2. Confirm `*(DAT_20010868+3)` really is the verbatim CI-V data byte (walk the shared `0x20010xxx`-cluster
   struct-fill code that presumably runs before every sibling handler in that cluster, not just this one).
3. Decode the frequency-ceiling table at `DAT_200108ac+0x300` (what unit, what values) — would help confirm
   or refute the "band-limited" domain guess above.
4. Live JTAG (once a JTAG adapter works, see `notes/hardware-debug-access.md`) could settle this fast: send
   `FE FE <addr> E0 2A 01 01 FD` and watch for any visible radio behavior change, or breakpoint
   `civ_cmd_2a_handler_UNDOCUMENTED` and watch the two GPIO-shaped registers.

Also worth noting for anyone revisiting this: the manual PDF's real path is
`docs/IC-7300_ENG_FM_12b.pdf` (user supplied this exact path this session after the
28th/29th sessions apparently had a temporary copy that wasn't saved anywhere locatable — future sessions
needing the CI-V command table, or any other section of the full manual, should read directly from here
rather than re-deriving from notes).

### Cross-check against wfview (open-source multi-model CI-V control suite) — command 0x2A confirmed unknown there too (2026-08-30, same day)

User's ask: check whether `wfview` (github.com/wf-group/wfview — an actively-maintained, community-driven
CI-V rig-control application supporting ~40 Icom models, whose per-model command sets are hand-authored
against official manuals and community reverse-engineering, not auto-generated) knows about command
`0x2A`, and if not, see what its own command handling suggests.

Cloned the repo and found its real command definitions live in `rigs/*.rig` (INI-format files parsed by
`icomCommander::parseCommand`/rig-loading code in `src/radio/icomcommander.cpp`), not hardcoded in the C++
source — each model's supported CI-V commands are individually listed with hex command strings.
`rigs/IC-7300.rig`'s command set: `0x00`-`0x08`, `0x0B`, `0x0E`-`0x11`, `0x13`-`0x1C`, `0x21`, `0x25`-`0x27`
(plus the `FA`/`FB` NG/OK reply codes) — **no `0x28`, `0x29`, or `0x2A` at all** (`0x28`, real per the
manual, is apparently just a feature wfview hasn't implemented client-side; `0x29`/`0x2A` match this
firmware's own "not implemented for this model" findings, `0x2A` included). `IC-7300MK2.rig` (the newer
hardware revision) has the identical command set, same gap.

**Widened the check across all ~40 of wfview's supported Icom models' `.rig` files** (every model from the
1984 IC-R71 to the 2023 IC-905): grepped every file for a command string starting with byte `0x2A` —
**zero matches, on any model, anywhere in the whole rig database.** (The one incidental `0x2A` hit in the
repo, `CI-V.md`'s per-model bus-address reference table, is the IC-R9000's default *CI-V address*, an
unrelated 1989-vintage coincidence — not a command byte.)

**Conclusion**: this isn't a case of "third-party software just hasn't caught up yet" for one model — the
most complete open-source Icom CI-V implementation that exists, covering the entire modern CI-V-capable
lineup and built from official manuals plus years of community reverse-engineering across many radios,
has no record of command `0x2A` on *any* Icom radio it supports. Reinforces (doesn't newly prove, since the
official manual gap was already conclusive) that `0x2A` is genuinely obscure — consistent with, though not
proof of, a factory/test-only command never meant for end-user or third-party control-software consumption.
Doesn't add new information about what `0x2A` *does* (wfview's own command *names/domains* near it —
`0x21` RIT/`Δ`TX, `0x25`/`0x26` selected-VFO freq/mode, `0x27` scope — don't suggest a family that `0x2A`
would naturally extend), so the open item from the previous section (trace `DAT_2001f50c`/`DAT_2001f510`
to their real hardware sink, or test live via JTAG) is still the only way forward on "what does it do".

### Continued tracing of undocumented command 0x2A — converges on the antenna tuner engage hardware (2026-08-30, same day)

User's ask: continue tracing what `0x2A 01` actually does. Picked up from the previous section's open
item #1 (trace `DAT_2001f50c`/`DAT_2001f510` to their real sink).

**Found the frequency ceiling's real value**: `DAT_200108ac+0x300` (the u32 `civ_cmd_2a_handler_UNDOCUMENTED`
compares the current operating frequency against, via `FUN_200623bc` — confirmed to be a genuine
"read current VFO/operating frequency" helper, not something unrelated) is `0x03938700` =
**60,000,000 — 60 MHz exactly.** Notable: this sits *above* the IC-7300's normal 54 MHz TX ceiling but
*below* its 74.8 MHz RX ceiling — not a match for either documented band edge, consistent with a
generic "somewhere in the HF+6m coverage range" sanity check rather than a TX-specific limit.

**The real find**: traced `civ_cmd_2a_handler_UNDOCUMENTED`'s callees one level further and found they
converge on the exact same low-level primitives used by the **real, documented `1C 01`** command
(antenna tuner OFF/ON/tuning — manual p.19-7). Renamed the documented side's chain to make the parallel
explicit: **`civ_cmd_1c01_tuner_handler`** (`0x2000e318`, `g_civ_handler_table[113]`'s function pointer,
confirmed by computing the real table index for cmd `0x1C` subcommand `0x01`) → **`civ_cmd_1c01_tuner_dispatch`**
(`0x2000e0f4`) → on its own param==2 ("start tuning") path: **`tuner_freq_and_txstate_precheck`**
(renamed from `FUN_2001344c` — checks two status bits plus a band-edge-lookup pair,
`FUN_20013348`/`FUN_200133d8`, against the current frequency) then **`tuner_start_tuning_sequence`**
(renamed from `FUN_20066454`), which calls `FUN_200663d8()` (the same 9-function RF-subsystem re-sync
`civ_cmd_2a_handler_UNDOCUMENTED` also calls) and **`tuner_engage_gpio_toggle(1)`** (renamed from
`FUN_2001e720` — the function that bit-twiddles `DAT_2001f50c`/`DAT_2001f510` in tandem).

`civ_cmd_2a_handler_UNDOCUMENTED` reaches **the identical `tuner_engage_gpio_toggle(1)` call**, just
through its own shorter chain: data byte `2` → `civ_2a_state_engage_or_abort(1)` (renamed from
`FUN_20066c38`) → `tuner_engage_gpio_toggle(1)` directly — skipping `civ_cmd_1c01_tuner_dispatch`'s own
TX-state/split/mode gating (`DAT_2000e260`/`DAT_2000d240`/`DAT_2000f070` checks) entirely. Its data byte
`1` ("arm") independently calls `tuner_freq_and_txstate_precheck()` plus the frequency-ceiling and
`FUN_20062b3c()` checks — a *lighter* version of the same precondition `civ_cmd_1c01_tuner_dispatch`
applies before it will start tuning.

**Full 4-value semantics of `0x2A 01`'s data byte** (own private 4-byte state, `g_civ_2a_state`, renamed
from `DAT_20066eac` — NOT the same state var the documented `1C 01` path uses, this is a fully parallel,
independently-tracked state machine):
- `0` → `civ_2a_state_set(0)` (renamed from `FUN_20066c14`) — unconditional "off"
- `1` → if not already on: validates (freq < 60 MHz, `tuner_freq_and_txstate_precheck()==0`,
  `FUN_20062b3c()==0`) then `FUN_200663d8()` (RF resync) + `civ_2a_state_set(1)` — "arm". If *already*
  on: instead calls `civ_2a_state_engage_or_abort(0)` → `tuner_engage_gpio_toggle(0)` — a disable, not a
  re-arm (asymmetric, worth remembering if this is ever tested live)
- `2` → only accepted once armed: `civ_2a_state_engage_or_abort(1)` → **`tuner_engage_gpio_toggle(1)`** —
  the actual hardware assert, bit-identical to the real tuner's own engage call
- `3` → only accepted once armed: `civ_2a_state_engage_or_abort(2)` — sets an abort/cancel flag
  (`g_civ_2a_state+2`) only, no direct hardware touch — "abort"

**Conclusion, not yet 100% confirmed but well-evidenced**: `0x2A 01` is very likely an **alternate/bypass
trigger for the IC-7300's internal antenna tuner engage hardware**, reusing the tuner's own low-level
primitives (`tuner_engage_gpio_toggle`, the RF-resync call, `tuner_freq_and_txstate_precheck`) through an
independently-coded, more lightly-gated path that skips the documented command's TX-state/mode checks.
Plausibly a factory/production-test shortcut for exercising the tuner motor/relay hardware without
going through the front-panel- or `1C 01`-driven state machine and its safety interlocks — consistent
with (but not proof of) the "factory/test-only, never meant for end users" reading from the wfview
cross-check. Not the *same* command as `1C 01` (independent state, independent — lighter — gating), so
calling it simply "an alias for the tuner command" would overstate the finding; the accurate claim is
"reaches the identical tuner-engage hardware primitive by a different, undocumented, less-guarded path."

**Still open**: `DAT_2001f50c`/`DAT_2001f510`'s real hardware sink (RAM-shadowed, matches the
schematic-confirmed `TCLK`/`TDAT`/`TSTB1`-`4`/`TCON`/`IMPI`/`PHASEI` tuner-interface signal group from
`notes/ic7300-signal-chain.md`'s P7_1-6/P7_8/P7_9/P0_4/P6_2/P6_3 pins, but the write-back path from RAM
shadow to real MMIO/serial-shift-out hasn't been traced — would need either that trace or live JTAG to
turn "shares the tuner's engage primitive" into "confirmed to physically move the tuner network").
Renamed in Ghidra this session: `tuner_engage_gpio_toggle`, `tuner_start_tuning_sequence`,
`civ_cmd_1c01_tuner_dispatch`, `civ_cmd_1c01_tuner_handler`, `tuner_freq_and_txstate_precheck`,
`civ_2a_state_set`, `civ_2a_state_engage_or_abort`, `g_civ_2a_state`.

### Real tuner relay hardware map from the user + correction to the "GPIO shadow" guess (2026-08-30, same day)

User supplied a direct schematic/parts-list reading of the tuner unit: the 4 `BU2092FV-E2` ICs
(`IC2811`/`IC2821`/`IC2831`/`IC2841`) are serial-in/parallel-out relay drivers sharing `TDAT`/`TCLK`/`TOE`,
each individually latched by its own `TSTB1`-`TSTB4`, and each driving a fixed group of relays
(`NL0`-`NL9`/`NC1`-`NC9`/`NCIN`/`NCOUT`/`NCRED`/`NATT1`/`NATT2`, full mapping now in
`notes/ic7300-hardware.md`'s new "Tuner relay network" table) — confirms the tuner is a **relay-switched
stepped L-network**, correcting the service-manual-derived guess that these were "motor driver ICs" for a
motorized roller inductor.

Used this to push the code trace one step further: tried to find the runtime code that serializes a relay
pattern out over `TDAT`/`TCLK`/`TSTBn` (the P7 pins), to settle whether `tuner_engage_gpio_toggle`
(called identically by both the documented `1C 01` tuning-start path and undocumented `0x2A`) actually
drives this network. **Result: a real correction to the previous session's framing, not a confirmation.**
`DAT_2001f50c`/`DAT_2001f510` (the two addresses `tuner_engage_gpio_toggle` bit-twiddles) are themselves
pointer variables holding `0x203902d4`/`0x203902d6` — checking `references_to` on those two literal RAM
addresses turned up **60+ distinct call sites scattered across dozens of unrelated subsystems** (SD-card
menu, cold-boot init, mode dispatch, and many more, spanning `0x2000axxx` through `0x20034xxx`). That's
far too broad a fan-out for tuner-specific hardware state — these are a **generic, shared global
status/interlock flags byte pair**, not a GPIO register shadow as the previous session guessed.
`tuner_engage_gpio_toggle` most likely just asserts/clears a couple of shared "RF-chain busy"-style bits
alongside everything else that touches this byte pair, rather than driving real relay hardware directly
itself.

**Checked the actual P7 port data register** (`0xFCFE301C`, per the RZ/A1H port-register map
`notes/ic7300-signal-chain.md` already established, `PORTn_base=0xFCFE3000`, `Pn` stride 4 bytes/port) via
direct `references_to`: **exactly 2 hits, both inside `port_bulk_gpio_init_pass1`/`port_bulk_gpio_init_pass2`**
— the same generic one-time boot-time port-register initializer already fully documented from the
DRESD/`P2_6` chase (an earlier session found the identical "exactly one reference, the boot bulk-init"
signature for that pin too). `P6`'s data register (`0xFCFE3018`, carries `EKEY`/`ESTA`) shows the same 2
hits and nothing else. `PNOT7`/`P0`'s data register: zero hits at all. **Conclusion**: nothing in the
traced firmware pokes the raw P7/P6/P0 port data registers at runtime — the real relay-shift-out routine,
if it exists in the statically-traced image at all, must go through some other indirection (a computed/
table-driven register address, not a literal one) — possibly related to the already-named but
unexplored `g_ppr_register_base` (`0x2002a0d0`) from earlier signal-chain work, not yet checked against
this specific question.

**Net effect on the `0x2A` finding**: the core conclusion from the previous section stands — `0x2A`'s
"engage" data byte calls the exact same `tuner_engage_gpio_toggle(1)` the documented `1C 01` tuning-start
path calls, which remains real, meaningful evidence that `0x2A` is an alternate/bypass trigger for
whatever `tuner_engage_gpio_toggle` represents. But the previous session's implicit "and this
directly moves tuner hardware" extension is **not confirmed** — corrected the Ghidra plate comments on
both `civ_cmd_2a_handler_UNDOCUMENTED` and `tuner_engage_gpio_toggle` to state this precisely (shared
status-flags byte pair, not a GPIO shadow; real relay-drive code still unlocated). Open item updated
accordingly: find the actual `TDAT`/`TCLK`/`TSTBn` shift-out code (check `g_ppr_register_base`'s other
uses first) to close this out, or fall back to live JTAG once hardware arrives.

### Following the user's EKEY/PHASEI/IMPI/SWRL/TPWRL hint — found a third, hardware-triggered path into the tuner engage primitive (2026-08-30, same day)

User's tip: `IMPI`/`PHASEI` (the tuner interface's own phase/impedance-bridge feedback pins, also on `P7`)
and `SWRL`/`TPWRL` (`P1_15`/`P1_14`, PA-level SWR/TX-power sense) are plausible things the real tuner
control code would poll, worth checking directly.

**Checked `g_ppr_register_base`** (`0x2002a0d0`, already named from earlier signal-chain work — holds the
literal `0xFCFE3200`, the RZ/A1H's `PPRn` port-pin-READ register family base) and found the same literal
constant duplicated in ~22 separate global slots across the image (a `memory.search` hex hit list) — this
project's established "small per-subsystem private copy of a shared base pointer" pattern, same as the
CI-V RX buffer pointer earlier. One of those copies, `g_ppr_register_base_copy_tuner` (renamed from
`DAT_20066e74`), sits right in the middle of the tuner/`0x2A` cluster already being traced (`DAT_20066e6c`-
`DAT_20066eb8`) and has exactly 2 readers:

- **`tuner_jack_signal_precheck`** (renamed `FUN_20066154`): reads `*g_ppr_register_base_copy_tuner`
  (offset `+0`, `PPR0`) bit `0x10` = **`P0_4` = `TCON`**, and `g_ppr_register_base_copy_tuner[0xc]`
  (ushort-indexed, byte offset `0x18` = `PPR6`) bit `4` = **`P6_2` = `EKEY`** — both real `[TUNER]`-jack
  signals, both read via the genuine hardware pin-read register, not a software flag.
- **`tuner_jack_poll_and_autotrigger`** (renamed `FUN_2006672c`, called every idle-loop tick right after
  the tuner housekeeping function `0x2001f168`): re-checks the same `EKEY` bit (`PPR6` bit 2) as one of
  several gating conditions (alongside `tuner_freq_and_txstate_precheck()`), and on success calls
  **`tuner_engage_from_jack_trigger`** (renamed `FUN_20066474`) → **`tuner_engage_gpio_toggle`** — the
  *same* primitive both the documented `1C 01` command (`tuner_start_tuning_sequence`) and the
  undocumented `0x2A` command (`civ_2a_state_engage_or_abort`) already reach.

**This is the first real, hardware-pin-level confirmation tying this whole code cluster to the tuner** —
previously the only evidence was "these functions call the same primitive as each other," now one of them
independently reads a real, schematic-named tuner signal (`EKEY`) as its own trigger condition, with no
dependency on CI-V at all. Three independent paths into `tuner_engage_gpio_toggle` are now confirmed:
documented CI-V (`1C 01`), undocumented CI-V (`0x2A`), and hardware/jack-triggered (`EKEY`, i.e. plausibly
"external tuner accessory requests engage" or a physical tuner-key input). Added to
`notes/ic7300-signal-chain.md`'s port table (`P0_4`/`P6_2` rows) as the first code-level confirmation of
`TCON`/`EKEY`, alongside the already-schematic-confirmed pin identity.

**Open refinement, not yet resolved**: `TCON`/`EKEY`/`ESTA` are the *external* `[TUNER]` accessory jack's
own coordination signals, per the schematic — not confirmed to be the *internal* relay network's own
`TSTB1`-`4`/`TCLK`/`TDAT` bus (the `BU2092FV-E2` shift-register chain documented in
`notes/ic7300-hardware.md`). Plausible reading: this code level coordinates with whichever tuner (internal
or an external accessory on the jack) is currently active/selected, while the actual internal
relay-pattern shift-out (if the internal tuner also goes through this same code, which seems likely given
IC-7300 has a built-in tuner and doesn't obviously need a jack signal to drive its own relays) is a lower
level not yet located — worth deliberately separating "coordinates with the tuner subsystem" from
"physically drives the internal relay network" as two different, not-yet-equally-confirmed claims.

**The `SWRL`/`TPWRL` hint specifically didn't pan out on this pass**: `tuner_jack_poll_and_autotrigger`'s
own two threshold-check locals (`DAT_20066eb0`/`DAT_20066eb4`) were traced one hop further (their pointer
values, `0x203901f3`/`0x203903be`) and turned out to be, respectively, a very heavily-shared generic status
byte (50+ unrelated call sites, not tuner-specific) and a smaller but still not obviously power/SWR-shaped
counter (a handful of call sites near `main_idle_loop` and the frequency-read cluster) — an honest
non-finding for *this specific pair*, not a refutation of the user's underlying hypothesis. Also checked
`tuner_freq_and_txstate_precheck`'s own callees (`FUN_20013348`/`FUN_200133d8`) — these turned out to be
regional/band-plan validity checks (adjacent to the diode-matrix/region-gating code, `0x2003cxxx`-
`0x2003dxxx`), not SWR/power sensing either. **Still open, best next lead**: check `0x2001f168` (the
tuner housekeeping function paired with `tuner_jack_poll_and_autotrigger` in `main_idle_loop`, already
suspected of running an SWR-minimization-shaped search loop from its decay-timer structure) for a direct
`PPR1` (`0xFCFE3204`, carries `SWRL`/`TPWRL`) read — checked its own referenced globals
(`DAT_2001f558`/`560`/`564`/`568`) for a direct MMIO-range pointer value and found none, so if it reads
`SWRL`/`TPWRL` at all it's through yet another indirection hop not yet unwound.

## Tracing the RTTY decoder, for SSTV-app relevance (2026-08-30)

User's ask: `rtty_decode_log_poll_task` (`notes/kernel-rtos.md`'s task catalog) was previously marked
"fully resolved" only for its SD-card-logging half — the note itself flagged that the loop's own
sample/store call was never chased. Since App 4 (SSTV) in `sdk/app-requirements.md` has an open "where do
decoded/demodulated samples come from" question, and RTTY is architecturally the closest already-working
feature, picked this thread back up specifically to see what it reveals about the answer.

**Traced one level deeper into `rtty_decode_log_service` (`0x20015628`) and its callees, `rtty_decode_log_write`
(`0x20015358`) and `FUN_20014d18`.** Both write/close a log file through the same `0x2003bXXX`
VFS-adjacent cluster already known from other file-I/O work (`FUN_2003b9b0`/`FUN_2003bae4`/`FUN_2003ba64`/
`FUN_2003baac`/`FUN_2003ba94`, command bytes `0x44`/`0x46` — the same family `bmp_capture_write_file` uses)
— confirms this logging path is a real, if generic, file-write client, nothing more.

**Found the actual data-movement step**: `FUN_20014d18`, under an `disableIRQinterrupts()`/
`enableIRQinterrupts()` bracket, calls `FUN_2017c710(pbVar1 + 0x2d, DAT_200155ec, 0x13)` — a 19-byte copy
from `DAT_200155ec` (resolves to `0x2039bfdc`, i.e. offset `+0x18` of the same shared struct, base
`0x2039bfc4`) into the struct's own `+0x2d` "pending record" field, which `rtty_decode_log_service` later
clears (its own `FUN_2017c766(pbVar2 + 0x2d, 0x14)` call turned out to be a 2-arg helper —
`FUN_2017c758(param1, param2, 0)` — i.e. a **clear/zero** helper, not a copy, correcting an initial
misreading of that line). So the real shape is: something writes decoded text into the struct's own
`+0x18` "staging" area, `FUN_20014d18` promotes 19 bytes of it to `+0x2d` under a real IRQ-disabled
critical section (strongly suggesting the *staging* write itself happens from interrupt context, and this
critical section exists specifically to avoid tearing against that ISR), and `rtty_decode_log_service`'s
own poll loop (every 5 ticks) picks up and logs whatever's pending, then clears it.

**Genuine open item, not resolved**: **who writes the `+0x18` staging area itself** — the actual
character-by-character (or record-by-record) RTTY decoder — wasn't found. `references_to` on the
`DAT_200155ec` pointer variable itself only surfaced the two "promote" call sites already covered above,
both internal to this same `0x20014xxx`-`0x20016xxx` cluster; no external writer surfaced via that specific
search.

**One clean, useful negative result**: this entire cluster (`0x20014000`-`0x20016000`) **never references
the `SCIF5` DSP-link register base (`0xE8009800`) anywhere** — searched as a 4-byte literal across all of
`body.bin`, only the two already-known `SCIF5`-driver-init sites (`notes/multi-cpu-images.md`) show up,
nowhere near this cluster. So whatever demodulates RTTY tones into characters isn't reading a DSP-link
register directly *at this layer* — either it's further upstream through an indirection this sweep didn't
chase, or the DSP-side result reaches here through a RAM mailbox set up once elsewhere (matching the
established pattern that hardware access in this firmware tends to live below the task/feature layer, not
inside it — see `voice_recording_file_task`'s own unresolved audio-source question, which has the same
shape).

**A promising lead, with a retracted diagnosis (see correction below)**: found a much larger function
(nominal entry `0x2005d234`, but real start `0x20058d78` — spans roughly 18 KB, an implausible size for
one real function) that also manipulates a sibling struct (`DAT_20390064`, referenced via `DAT_2005cbc4`/
`DAT_2005cbc0`/`DAT_2005d9c0`, all resolving into the same RAM neighborhood as the RTTY struct at
`0x2039bfc4`) and dispatches on a mode-identity byte with values `'R'` (very plausibly "RTTY"), `'a'`,
`'\\'`, `']'` — reads like a shared **digital-text-mode manager** covering RTTY plus at least 2-3 sibling
modes, not RTTY-specific code. Confirmed called from 5 sites clustered near the power-state main loop
(`0x20029f90`, two near `0x2002b654`/`0x2002b6d8` adjacent to `cold_boot_hw_init`, `0x20052c50`/
`0x20052f98`) — consistent with the same "serviced every idle-loop tick" pattern already established for
CI-V dispatch and tuner-jack polling, not a dedicated task.

**Correction, 2026-08-31 — the "known ARM/Thumb disassembly bug" diagnosis for this function was wrong,
user caught it.** The original reasoning cited a cluster of 16 `annotate.list_bookmarks` "Bad Instruction"
markers inside this function's address range (`0x2005d0fc`-`0x2005dcb0`) as evidence, without cross-
checking them against the live disassembly first. When the user spot-checked the first 3 in the Ghidra GUI
they looked completely fine; re-verifying 5 of the 16 directly (`0x2005d0fc`/`0x2005d2f4`/`0x2005d440`/
`0x2005d924`/`0x2005dcb0`) confirmed all show clean, valid ARM instructions — **the bookmarks are stale
leftovers from before this project's own already-documented 2026-08-29 Bad-Instruction sweep/fix, not a
current problem.** `notes/icom-ic7300-re-project.md`'s tooling-gotchas section already recorded that sweep
as closed ("only re-sweep if newly-analyzed code shows it") — this session should have applied that and
didn't. The oversized-function anomaly itself (`entry_point`/`start_address` mismatch, implausible size)
is still real and still unexplained, but **not attributable to the ARM/Thumb bug** — that link is retracted.
Whatever's actually going on with this function's boundary is an open question again, not a known-blocked
one; worth a fresh, direct decompile/read of the region rather than assuming a GUI fix is needed.
**Cleanup, same day**: deleted all 16 of these stale bookmarks from the live Ghidra project via
`mcp__ghidra__delete` (scoped to this range only — the wider "Bad Instruction" bookmark category still has
~163 more entries project-wide, very plausibly also stale leftovers from the same closed sweep, left alone
since a full re-sweep wasn't asked for this session).

**Full project-wide sweep, same day, user asked for it anyway**: a background agent processed all 163
remaining bookmarks. 155 confirmed stale and deleted; 8 were genuinely broken. Fixed all 8 collaboratively
with the user in the Ghidra GUI over several rounds — worth recording the process, not just the outcome,
since it surfaced a real methodology lesson: one of the 8 (`0x200ba930`) looked like it might be data
rather than code, because a `references_to` query showed a "READ" reference into it from `0x200ba824`.
That reference turned out to be a phantom — `0x200ba824` itself was misdecoded (a `"BMP\0"` string read as
two fake Thumb instructions, one of which happened to be a bogus `ldr` computing exactly that address) —
a second, previously-unflagged instance of the same underlying bug, not caught by the original bookmark
sweep. The thing that actually settled it was finding a **real branch instruction** (`bge LAB_200ba92c` at
`0x200ba884`) targeting the same address range — a genuine branch target is solid proof of code in a way a
plain data-read reference isn't, especially when the "reader" itself might be corrupted. **Lesson for next
time**: when disambiguating code vs. data during this kind of cleanup, prefer control-flow (branch/call)
references over data-read references, and always check whether the referencing instruction itself is real
before trusting what it points to.

Final outcome, all 8: 5 fixed as code (`0x2000581c`, `0x200083e0`, `0x200ba7dc`, `0x200ba96c`, `0x200ba930`
as ARM; `0x20188354` as **Thumb**, not ARM — the user's own correct call after my first guess was wrong),
3 fixed as data (`0x200bbc54`/`0x200bbc5c` — `"us0*"`/`"sd0*"` tags; `0x200ba820`/`24`/`28` — `"DAT"`/
`"BMP"`/`"PNG"` tags, found once `0x200ba824`'s fake-instruction problem above was fixed). All 179 original
bookmarks now accounted for.

## Following up on the bookmark-cleanup fixes: what the newly-uncovered code actually does (2026-08-31)

User's ask: don't just leave the 8 fixed spots as bare addresses — decompile them and see what's really
there. Two clusters turned out to matter.

### The `"DAT"`/`"BMP"`/`"PNG"` tag table's real owner — corrected a wrong guess

First guess (recorded in `notes/kernel-rtos.md`'s `bmp_capture_task` row) was that this 3-entry tag table
plus the neighboring function (`0x200ba82c`) was a capture-format selector for the BMP screen-capture
feature, given the physical proximity of `"BMP"`. **Wrong — retracted after actually decompiling it.**
The real strings the code checks are `s_TXT_200baa8c`/`s_HTM_200baa90` (Ghidra had already auto-named
these, just hadn't been looked at) — RTTY's own two log formats, not BMP/PNG. The `"DAT"`/`"BMP"`/`"PNG"`
tags aren't referenced by either function actually decompiled; they belong to some other, not-yet-located
caller nearby. Good reminder not to trust a proximity-based guess over what the code itself references.

### A real SD-card filename/directory-listing mechanism, plausibly RTTY's own

- **`FUN_200ba82c`** (called from `0x200bb428`): checks a directory entry's extension against `"TXT"`/
  `"HTM"`. On match, builds a 20-byte list-entry record — exactly `rtty_decode_log_service`'s own
  "pending record" size (`0x14` bytes, see the section above). Caps at 1000 entries, tail-calling
  `0x20021320(1)` (a shared overflow/error handler) past that.
- **`FUN_200ba938`** (called from `0x200bb45c`): filters out `.`/`..` (confirmed by reading the raw bytes
  at `0x200baa94`/`98` — literally `"."` then `".."`), then for real entries starting with `"20"` (a year
  prefix) calls the same ASCII-digits-to-packed-nibbles date parser `voice_tx_memory_control_task` already
  uses to resolve numbered message slots, then **`FUN_200ba490`** — a real short-filename (`8.3`)
  numeric-tail scanner: finds a trailing `~N` in the filename, verifies everything after the `~` is
  digits, and calls **`FUN_2017c8f6`** (confirmed a `strtol`-shaped wrapper — saves/restores the task's
  own errno-equivalent around a call to `FUN_2017ca74(str, 0, 10)`) to parse `N`, returning `N+1` (or `1`
  if no tilde-suffix) clamped to the caller's running counter. **This is the classic DOS/FAT short-filename
  disambiguation scheme** (`LONGFI~1.TXT`, `LONGFI~2.TXT`, …) — i.e. this function computes the next free
  numeric suffix to avoid a collision when auto-generating a new date-stamped filename.
- Both functions share three state-pointer globals (`DAT_200ba814`/`818`/`81c`, a "remembered
  index/matching entry" tracker) and both feed the same overflow handler — clearly two halves of one
  directory-scan operation, not independent features.

**Reading together**: this is very plausibly the real "list already-recorded logs, generate a unique
RTC-date-stamped filename" mechanism behind `rtty_decode_log_poll_task`'s own file writes — a piece of
infrastructure this project has referenced (both `rtty_decode_log_write` and `voice_recording_file_task`
build RTC-date-stamped filenames) without ever tracing the actual naming/collision-avoidance logic before.

**Not resolved**: the containing dispatcher (the code at `0x200bb400`-`0x200bb45c` that calls both
functions) isn't bounded as a Ghidra function at all — `functions.get`/`list` find nothing there, it's just
real, well-formed, disassembled ARM code with no defined boundary. Tried to find its real owner by checking
whether it's part of real CI-V command handling — the immediate neighborhood has symbols named
`civ_table_id00` through `civ_table_id08` — but this came up **negative**: read all 43 real entries of
`g_civ_handler_table` (`0x2018ab84`) directly, and none of their handler-function pointers land anywhere
in this cluster (they're all in `0x2000b`-`0x2000f`; this cluster is `0x200b9`-`0x200bb7`). **The
`civ_table_idNN` labels near this cluster are not actually CI-V handlers** — likely a stale mislabel from
an earlier session, or a name belonging to some other, unrelated table. Retracted that connection rather
than asserting it. `civ_table_id08` itself turned out to be a genuine zero-byte stub, referenced only as
`DATA` from `0x203360b0` — a real function-pointer-table entry, just not the CI-V one.

**Also found nearby, tangential, not chased further**: `FUN_200ba38c` — a character-set conversion
routine (checks a Shift-JIS-style multi-byte length via `thunk_FUN_200bcd18`, then does byte-range
transformations matching a half-width/full-width katakana conversion table shape). Unrelated to the
filename-dedup thread, just a close neighbor in this dense code region.

**Next step if picked up again**: find the real owner of the `0x200bb400`+ dispatcher — either give it a
proper Ghidra function boundary and read its full body, or search for what calls into `0x200bb1cc`/
`0x200bb400` via a broader reference/data-table search than the CI-V one already ruled out.

**Bottom line for the SSTV question this was chasing**: RTTY's own "where do decoded characters actually
come from" gap has the *same shape* as SSTV's "where do demodulated audio samples come from" gap — both
dead-end at a boundary between the feature-level code (fully traced, generic file-I/O) and whatever
produces the real content (not yet found for either). Doesn't answer the SSTV question directly, but does
confirm it's a recurring, structural blind spot in this project's tracing so far — real progress on either
one (finding what interrupt handler or DSP-mailbox actually delivers decoded/demodulated data into a
shared RAM struct) would likely establish a pattern applicable to both. The size-anomaly function above is
the concrete next lead if this thread is picked back up, once its disassembly-context is fixed.

## Picking the RTTY/SSTV thread back up: the `0x200bb400` dispatcher resolved, the size-anomaly resolved, and a real lead on the actual decode-enable hook (2026-09-07)

User's ask: dig further into the RTTY decoder specifically for SSTV applicability, and watch for buffer-overflow-shaped bugs usable as a no-reflash homebrew-code trigger. Picked up the two open items left at the end of the previous session.

### 1. The `0x200bb400`+ dispatcher finally has a real boundary — and it's a generic SD-card content-browser, not RTTY-specific

Between sessions the live Ghidra project had already gained a real function boundary at `0x200bb1cc` (the actual start of the previously-unbounded dispatcher — `0x200bb400` sits inside its body), under the stale, misleading name `civ_table_id08`. Decompiled it in full:

- It's a **directory-scan loop**: calls `vfs_read_dir_entry` repeatedly over an open directory handle, and for each entry dispatches on two bytes — an entry-type byte (`cStack_62`: 1/2/3) and a **content-format selector** (`uStack_178 & 0xff`, values 0-9, only 1/2/3/4/9 populated, matching the `addcc pc,pc,r0,lsl#2` computed-jump table at `0x200bb318` already found last session).
- **Format 4** is confirmed RTTY: it calls `FUN_200ba82c`, the already-known `"TXT"`/`"HTM"` extension filter from the previous session's bookmark-cleanup work.
- **Formats 1/2/3/9** call three other format-specific record-builders (`FUN_200ba580`, `FUN_200ba710`, and `FUN_200ba680` reused for both formats 2 and 9 with a different string-table offset) — **not decompiled this session**, so what other SD-card content types (voice recordings? screen captures?) share this same generic browser with RTTY is still open.
- A second, deeper tier (gated on `iStack_1d0 < 0x14`, i.e. a short display name) calls five sibling "detail record" builders (`FUN_200baa9c`/`bac58`/`bad10`/`bae34`/`baf64`) with much more context — plausibly the "build the full list-entry the UI actually renders" step, also not chased further.
- **This function is called only through a 16(+)-entry function-pointer table at `0x20336090`**, at index 8 (hence the stale `civ_table_id08` name — confirmed by direct memory read: `0x203360b0` = `0x20336090 + 8*4`, and holds `0x200bb1cc`). Every entry in that table already carries a `civ_table_idNN`-style name from some earlier, already-retracted "this is CI-V" hypothesis (`notes/kernel-rtos-history.md`'s prior session already disproved the CI-V connection for this cluster). **What real feature/screen owns this outer table wasn't chased this session** — no static reference to the table itself was found (it's read via a runtime-computed index, same shape as other dispatch tables in this firmware), so finding its caller needs either a live-JTAG breakpoint or a wider search than tried here. Renamed `civ_table_id08` → kept as-is for now (renaming the whole stale 16-entry table is a bigger side quest, flagged but not done).

**Buffer-safety read of this cluster**: no overflow found. All the copies inside (`FUN_2017c710`/`FUN_2017c860`, fixed-length 0x14/0x18/0x20-byte copies) are bounded and sized generously against the already-confirmed "long filenames disabled" finding (8.3 short names only, max 12 chars) from a previous session's FatFs-CVE sweep — this SD-card directory-listing code looks properly written. **This closes out the RTTY-log-browser as an overflow lead**; it isn't one.

### 2. The 18KB "size-anomaly" function resolved — it's a Ghidra tail-call boundary-merge artifact, not a bug in the firmware

Re-read `0x2005d234`/`0x20058d78` (previously flagged, then un-flagged, as possibly the ARM/Thumb bug). Reading the actual listing at the function's real entry (`0x2005d234`) shows a completely ordinary, clean function — real prologue, real body — that simply **ends with a plain `b 0x20058d78` (tail branch, not `bl`+`bx`)** straight into another separate, equally-ordinary function that itself has its own clean prologue. Ghidra's function-boundary computation followed the unconditional branch and merged both into one 18KB "function" object, which is why `functions.get` reports a `start_address` (`0x20058d78`) below its own `entry_point` (`0x2005d234`) — a well-understood, purely cosmetic Ghidra artifact for tail-call chains, nothing to do with ARM/Thumb mode or a real code defect. No firmware-side anomaly here at all; both halves decompile cleanly once looked at as separate functions. This fully retires the "size-anomaly" open item.

### 3. Found the real mode-change dispatcher and its per-mode "enter mode" hook table — the best lead yet on where RTTY (and by extension SSTV) demodulation actually gets wired up

The mode-classifier code right before the tail-branch above (`0x2005d110`-`0x2005d1c4`) turned out to be a real "raw mode byte → normalized mode-group ID" translator, whose output feeds three calls to `FUN_2005807c` (renamed `operating_mode_change_dispatch`) with small literal IDs (`0xe`, `0x13`+`0x2f`, `0x5e`).

Decompiled `operating_mode_change_dispatch` in full: it's clearly **the central "the operating mode just changed" handler** — reads/writes a persistent "current mode" struct, fires off a long list of conditional subsystem-refresh calls (squelch, S-meter, filter, sidetone — by their flag-bit shape), and, critically, near the end calls `(**(code **)(puVar6 + 8))()` — **a function pointer read out of a per-mode table entry**, where `puVar6` comes from `FUN_200576c4` (renamed `operating_mode_table_entry_lookup`): `param < 0x13 ? table1_base + param*0x18 : table2_base + (param-0x13)*0x18`.

Read `table1` (`0x2019ac0c`, 19 entries × 24 bytes — table2 at `0x2019add4` for the extended/DATA-mode index range `≥0x13` wasn't read this session) directly out of memory. The `+8` field of each entry is a genuine function pointer — the **per-mode "on enter this mode" hook**:

| index | funcptr @ entry+8 | note |
|---|---|---|
| 0 | `0x20056f60` | valid ARM, decodes as plain `bx lr` (no-op) |
| 1, 2, 3, 16, 18 | `0x20056f5c` | valid ARM, plain `bx lr` (no-op) |
| **4, 7, 11** | **`0x20056fd4`** | **shared by exactly these three indices — hits the known ARM/Thumb bug, not yet readable** |
| 5 | `0x20056fd0` | not decompiled |
| 6 | `0x20056fd8` | not decompiled |
| 8, 9, 10, 12, 13, 14, 15, 17 | `0x20056f64`/`f84`/`f9c`/`fcc`/`f90`/`f94`/`f98`/`f88` | not decompiled |

**If this table's index really is the same numbering as the CI-V operating-mode byte** (standard IC-7300 CI-V: 0=LSB, 1=USB, 2=AM, 3=CW, 4=**RTTY**, 5=FM, 6=WFM, 7=**CW-R**, 8=RTTY-R, …) — plausible given the table has exactly 19 primary entries, matching the roughly-19 real CI-V mode codes, but **not directly confirmed**: `operating_mode_change_dispatch` has 46 call sites, none of them in the already-known `g_civ_handler_table` address range (`0x2000b`-`0x2000f`), so the CI-V "select mode" command (`06`) reaches this dispatcher only through an unidentified intermediary, not chased down this session — then **index 4 (RTTY) and index 7 (CW-R) sharing one non-trivial setup function (`0x20056fd4`) is a very coherent pairing**: both are the two "keyed digital" modes on this radio that need real hardware/DSP-side setup beyond a plain analog receive chain (FSK tone generation/demod for RTTY, keying-sense reversal for CW-R), unlike the plain-`bx lr` analog modes (LSB/USB/AM/FM/WFM) that need no special action on mode entry. Index 11's identity in the CI-V table isn't recalled/verified this session.

**This function (`0x20056fd4`) is squarely the most promising open lead in the whole project for both of the user's questions**, and it's genuinely unexplored — the entire byte range `0x20056f5c`-`0x20057010` had **never been disassembled at all** before this session (Ghidra showed raw undefined bytes, not code); creating a function boundary there immediately hit the project's well-known ARM/Thumb disassembly-context bug (decoded as ARM, producing a nonsense out-of-range branch target and a `halt_baddata()` decompile warning — the raw bytes read far more plausibly as Thumb, e.g. the first halfword `0x017E` decodes cleanly as `LSL R6,R7,#5`). Bookmarked at `0x20056fd4` (category `ARM-Thumb-fix-needed`) for the user's manual GUI fix, per the project's established protocol (not fixable via MCP tools). **Renamed `FUN_2005807c` → `operating_mode_change_dispatch` and `FUN_200576c4` → `operating_mode_table_entry_lookup`** since both are now solidly understood regardless of the RTTY-index question.

**Why this matters for SSTV**: if `0x20056fd4` really is "the code that arms the RTTY demodulator when the mode dial turns to RTTY", it is exactly the missing link this project has been chasing since the very first RTTY-decoder session — the boundary between "user picks a mode" and "hardware/DSP starts producing decoded content" that both RTTY's "who writes the staging bytes" question and SSTV's "where do demodulated samples live" question dead-end at. Once the Thumb fix is applied and it decompiles, it should show concretely how a decode engine gets wired up on this platform (DSP mailbox registration, buffer setup, ISR enable, or similar) — a pattern directly reusable for scoping what an SSTV mode's own hardware setup would need to look like, and a much better place to keep looking than the SD-card file-I/O layer this project had been circling.

**Why it matters for the overflow-hunting angle**: a per-mode "enter mode" hook that plausibly initializes buffers/state for a hardware decode engine is a textbook place for a fixed-vs-variable-size mismatch (e.g. a buffer sized for one mode's sample format reused for another). Nothing found yet — the function isn't readable — but it's a substantially better-targeted candidate than the SD-card directory code audited in part 1 above, which came back clean.

**Next step if picked up again**: get the user's manual ARM/Thumb GUI fix at `0x20056fd4` (and worth doing its siblings `0x20056fd0`/`0x20056fd8`/`f64`/`f84`/`f9c`/`fcc`/`f90`/`f94`/`f98`/`f88` in the same pass, all currently undissassembled), then decompile all of them; separately, confirm the table-index ↔ CI-V-mode-code mapping directly (trace the real `06`-command "select operating mode" CI-V handler forward, or check `docs/IC-7300_ENG_FM_12b.pdf`'s mode-code table against a live JTAG mode-change test) rather than relying on the coherence argument above.

## Correction, same day: the per-mode hook table is NOT the demod-arming code — it's trivial bookkeeping

User applied the manual ARM/Thumb GUI fix at `0x20056fd4` and its siblings right after the above was written. Once readable, **the RTTY/CW-R/index-11 hook (`0x20056fd4`) turned out to be a single-line tail-call**: `*(byte *)(DAT_200183a4 + 3) = 0; return;` — it just clears one flag byte, nothing resembling DSP mailbox setup, buffer registration, or any kind of hardware arming. **Retracting last entry's "most promising lead in the whole project" framing** — decompiling it directly disproved the hypothesis rather than confirming it, exactly the outcome static analysis is for.

Went ahead and gave real function boundaries to every other populated entry in the primary 19-entry table (`0x2019ac0c`) while at it, now that the region disassembles cleanly:

| index (mode, if CI-V-code-indexed) | hook function | what it actually does |
|---|---|---|
| 0 (LSB) | `0x20056f60` | `bx lr` — no-op |
| 1, 2, 3 (USB, AM, CW), 16, 18 | `0x20056f5c` | `bx lr` — no-op |
| **4, 7, 11 (RTTY, CW-R, ?)** | **`0x20056fd4`** | tail-calls `0x200175d4`: clears one flag byte (`DAT_200183a4+3 = 0`) — nothing more |
| 5 (FM) | `0x20056fd0` → `FUN_20044dec` | a real, substantial reset: zeroes/initializes a ~0x2c-byte squelch/tone-detect state block (several bytes to 0, two to `0xff`, two `u16` fields to `10`/`0x96`) — plausibly FM squelch state, not digital-mode related |
| 6 (WFM) | `0x20056fd8` | tests a 2-bit field against `2`, stores the boolean result, then also tail-calls `0x200175d4` (the same flag-clear RTTY/CW-R use) |
| 8 (RTTY-R) | `0x20056f64` | conditionally clears a different byte, then calls `FUN_20056ca0()` (not traced) |
| 9 | `0x20056f84` → `FUN_200093a4` | a real function: one-shot init-on-first-entry pattern (checks/sets a "done" byte), copies one byte from an unrelated struct, calls `FUN_2000930c(1,1)`, sets a status bit — not obviously digital-mode related, not traced further |
| 10 | `0x20056f9c` | if a byte is zero: calls `FUN_20027d0c(1)`, `FUN_20014920()`, clears a byte — not traced further |
| 12 | `0x20056fcc` | **pure no-op** (`return;` with no side effects at all — even more trivial than the `bx lr` entries) |
| 13, 14 | `0x20056f90`/`f94` | `bx lr` — no-op |
| 15 | `0x20056f98` | tail-calls `0x200175d4` — same flag-clear as RTTY/CW-R |
| 17 | `0x20056f88` | calls `FUN_200615b4(1)` — not traced further |

**Reading this table as a whole**: it's clearly a lightweight **"reset a couple of small pieces of UI/interlock state when the mode changes"** table, not a hardware/DSP setup table — most entries are literally no-ops, and the ones that aren't (FM's squelch-state reset, WFM's/RTTY's/CW-R's shared flag clear) are small, single-purpose, and don't touch anything resembling a sample buffer, DMA channel, or the `SCIF5` DSP-link register. **This closes the `operating_mode_change_dispatch` table as a lead for "where does RTTY demodulation get armed"** — it doesn't happen here. The real answer is more likely that the DSP demodulates continuously according to whatever mode/filter settings are currently synced to it (via the already-known `SCIF5` parameter-sync traffic, `notes/multi-cpu-images.md`), with the main-CPU side only needing to route/interpret already-arriving decoded output differently per mode — meaning there may be no discrete "enable RTTY decode" call to find on the CPU side at all, and the real content-producer boundary is genuinely DSP-internal (unreachable from `body.bin`'s own disassembly, JTAG-onto-the-DSP or the DSP's own firmware would be needed, not more CPU-side static reading).

**Bottom line, still standing after this correction**: the RTTY "who writes the staging bytes" question and the SSTV "where do live samples live" question remain unresolved. Two full sessions have now traced this from both the file-write side (dead-ends at generic, well-bounded file-I/O) and the mode-change side (dead-ends at trivial UI-flag bookkeeping) without finding a CPU-side answer — a genuine, repeated negative result, not just an unexplored gap. The strongest remaining static-analysis lead is the still-unexamined `0x20058d78`/`digital-text-mode manager` dispatcher (mode-identity bytes `'R'`/`'a'`/`'\\'`/`']'`, struct `DAT_20390064`) from the 2026-08-30 session — worth a real decompile pass before concluding this needs live JTAG, but two consecutive dead ends on this specific "trace it from the CPU side" approach are worth taking as a signal, not just bad luck.

## Two new UI-side leads, same day: real "RTTY DECODE" screen strings found; a CI-V subcommand guess checked and retracted

User supplied a genuinely new, concrete input: the real on-radio UI flow is **RTTY mode → MENU → "Decode"**, opening a screen titled "RTTY DECODE" with a decode-text box, over the caption *"Memory TX and Data Saving to SD supported."* — a two-step activation (mode select, then a separate explicit menu action), not something armed automatically on mode entry. This actually fits today's earlier retraction well: it explains *why* the per-mode "enter mode" hook was trivial — RTTY demodulation apparently isn't gated by mode selection at all, consistent with the "DSP demodulates continuously" theory above; whatever "Decode" actually does when opened is a separate, still-unfound action.

**Found the real on-screen strings, exact wording confirmed**: searched `body.bin` for the caption text directly and found it verbatim at `0x2018b617` (single occurrence — not a repeated/table-duplicated string), immediately preceded by a second real UI string at `0x2018b5cc`: `"**** RTTY Encode/Decode Monitor ****.  45bps BAUDOT  Mark=2125Hz, Shift=170Hz.  Memory TX and Data Saving to SD supported."` — **the first hard confirmation in this project of the actual RTTY decode parameters this radio uses**: 45 baud, Baudot code, mark tone 2125 Hz, shift 170 Hz (standard amateur RTTY). Useful ground truth for any future from-scratch decode implementation regardless of where the trigger turns out to live. (The separate 16-way-repeated `"RTTY DECODE"` string hits found in the same search are a different, already-understood thing — half are the `.htm` log-export template's `"IC-7300 RTTY Decode 20YY/MM/DD"` title, duplicated because `body.bin` carries both A/B update-slot copies of that data per the known slot-duplication pattern; the rest weren't individually chased.)

**Couldn't get from the string to the triggering code — same wall this project has hit before on UI strings**: no static cross-reference exists to either string address (`references_to` returns empty for both) — they're reached via a computed table-index, not a direct literal pointer, the *exact* same shape `notes/firmware-update.md` already documented for the update-confirmation dialog's own message table (`~0x2032f000`-`0x20360000`, "no static xrefs — reached via a computed/indexed table"). Traced the surrounding data layout far enough to find it sits in the same general resource region as `notes/diode-matrix.md`'s already-known 216-item menu table (`get_next_hidden_menu_item`, `DAT_2000e230` = `0x2018a698`) and a sibling per-item "format the current value as a string" table (`DAT_20010854`, read from `FUN_2000ffb0`) — real, previously-undocumented structure (looks like a menu-item-ID-indexed help-text table with small lists of item IDs sharing one string, e.g. bytes `01 02 04 05 06` immediately preceding the RTTY caption look like "menu items 1/2/4/5/6 all use this text"), but **the actual function that reads this table by menu-item-ID to render the help caption wasn't located** — no code exists anywhere nearby (searched `0x20189800`-`0x2018c000`: zero functions in that whole span, it's a pure data region), so whatever reads it does so from a generic, not-yet-identified "render current menu item" routine used by every menu screen in the firmware, not something RTTY-specific to search for by proximity.

**Tried a more surgical angle — checked the real CI-V `1A` command's subcommand table directly, since a guess "there's a documented 'read RTTY decode data' CI-V command" would hand us the decoder's output buffer directly if right.** Read `g_civ_cmd_table`'s real `0x1A` entry (`handler_idx=0x5a`, subcommand list `0x2018b4da` = `[00,01,02,03,04,05,06,07,d0,d1,d3,d5,d6,e0,e1,e2,e3,e4,e5,e6]`), resolved subcommand `06` to `g_civ_handler_table[0x60]` → `FUN_2000dd38`, and decompiled it. **It's not a decode-data reader** — no text-buffer copy, no reference to the already-known RTTY staging struct (`0x2039bfc4`); it reads/writes a couple of small bitfields via `FUN_20013108`/`FUN_20031638`, shaped more like a simple numeric-parameter get/set (its real identity not chased further). **Retracting the "`1A 06` = RTTY decode data" guess** — it was an unverified recollection of the CI-V spec, not something confirmed from the manual before checking, and the decompiled code doesn't match. The manual (`docs/IC-7300_ENG_FM_12b.pdf`) wasn't actually consulted for `1A`'s real subcommand breakdown this session — that's the right next step before guessing at another subcommand number, rather than continuing to probe `g_civ_handler_table` blind.

**Next step if picked up again**: (1) read the manual's real `1A` subcommand table (likely a dedicated sub-section beyond the pp.19-2–19-13 overview already used for the top-level command list) to get the *real* RTTY-decode-data command number, if one exists, then repeat the same lookup done above with the right number; (2) separately, the generic "render current menu item" function that must read the help-text table found here is a genuinely valuable, reusable find for *any* future menu-string archaeology in this project (title/help text for every screen, not just RTTY) — worth locating once, from the menu-navigation code around `FUN_2000ffb0`/`get_next_hidden_menu_item`'s other callers, rather than re-discovering per-feature each time.

## User correction + a real lead: `1A 06` is DATA-mode setting, RTTY lives at `1A 05 01 66`-`77` — and a methodology catch

User corrected the `1A 06` guess directly (confirms the retraction above was right) and supplied the real range from their own knowledge: **`1A 05 01 0x66` through `1A 05 01 0x77`** are the real RTTY-related sub-sub-commands. Also flagged a methodology gap: "I guess we haven't disassembled the part that references that text" — right, and it turned out to generalize past just the string.

Resolved `1A 05` through the real tables the same way `2A 01` was resolved back on 2026-08-30: `g_civ_cmd_table`'s `0x1A` entry (`handler_idx=0x5a`, subcmd list `[00,01,02,03,04,05,06,07,d0,d1,d3,d5,d6,e0,e1,e2,e3,e4,e5,e6]`) — `05` sits at list position 5, so final index `0x5a+5=0x5f` → `g_civ_handler_table[0x5f]` → function pointer `0x2000dcb4`. **Tried to decompile it and got the same "Bad instruction"/`halt_baddata()` result the ARM/Thumb bug produces** — but manually decoding the raw bytes as plain 4-byte ARM instructions gives a completely clean, sensible function opening (`stmdb sp!,{r4,r5,r6,lr}`; `mov r6,r0`; `mov r5,#2`; `mov r4,#1`; a literal-pool load; a `bl`; …) — i.e. **this is the opposite direction from every previous instance of this bug in the project**: it doesn't need forcing to Thumb, it just needs to actually be disassembled as ARM at all. `functions.list` over this address range had come back empty, which last message got read as "no code here" — **wrong conclusion**: an empty function list only means no *function object* exists yet, not that the bytes aren't real code Ghidra simply never got around to disassembling. Real methodology lesson, worth remembering alongside the existing ARM/Thumb bookmark-cleanup ones: absence of a function boundary is not evidence of "no code," especially in regions like this one that were never on any previously-swept path.

Bookmarked `0x2000dcb4` (category `ARM-Thumb-fix-needed`, same as the still-open `0x20056fd4` one) for the user's manual GUI fix. **This is now a very concrete, high-confidence next step**: once forced to ARM and decompiled, this function's own internal dispatch on the CI-V frame's later bytes should directly cover the real, user-confirmed `1A 05 01 66`-`77` RTTY command range — the most surgical path to the actual decode-control functions found so far in either session.

## User applied the fix — `civ_cmd_1a05_handler` decompiled, but it's a config get/setter, not a decode trigger (same day)

`0x2000dcb4` (`civ_cmd_1a05_handler`) now decompiles cleanly. It turns out to be a genuinely nice cross-project connection, but not the decode-start trigger:

```
iVar3 = get_next_hidden_menu_item(DAT_2000d258);
if (iVar3 != 0xffff) {
    format_type = *(byte *)(DAT_2000e230 + iVar3*4);       // gate_type byte
    flag        = *(byte *)(DAT_2000e230 + iVar3*4 + 1);
    if (flag == 0)      menu_item_value_set_by_format_type(format_type, param_1, region_code);
    else if (flag == 1) menu_item_value_set_simple(format_type, param_1);
}
```

**It reuses the exact same 216-item menu table (`DAT_2000e230` = `0x2018a698`) that `notes/diode-matrix.md` mapped from a completely unrelated investigation thread** (regional feature-gating, back on a much earlier session) — real, direct confirmation of something that file only speculated about: *"This table builds a byte-packed value representation (CI-V get/set or EEPROM serialization) ... menu item names are a separate, still-unlocated table."* This *is* that CI-V get/set path. Decompiled the two value-setter functions it calls (`menu_item_value_set_by_format_type` = `FUN_2000d470`, `menu_item_value_set_simple` = `FUN_2000d3f0`, renamed accordingly) and their `switch(format_type)` cases line up cleanly with `notes/diode-matrix.md`'s already-documented format-type catalogue (0=byte, 1=word, cases through `0xb`=8-item packed group) — good independent cross-validation of that older table's categories, from a totally different code path than the one that originally derived them.

**What this means for the RTTY question**: this whole `1A 05` family (including the user-confirmed real range `1A 05 01 0x66`-`0x77`) is a **generic settings get/set bridge** — CI-V's way of reading/writing the same 216 numbered values the front-panel MENU system edits (min/max-range-checked, region-gated). That's very plausibly what those RTTY sub-commands actually are: named settings like mark/shift frequency, twin-peak-filter, AFC, USOS, etc. — **not** a "start/stop decode" action or a decoded-text readback. CI-V getting/setting a menu value is a different kind of thing than "decode is now running," so this thread likely won't lead to the actual trigger even once fully mapped, though it would still be a genuinely useful catalogue of RTTY's real tunable parameters if pursued (would need tracing how the raw `01 NN` frame bytes turn into a `DAT_2000e230` index — `DAT_2000d258`, the context `get_next_hidden_menu_item` is called with here, has *no* static writers found anywhere in the binary, only reads; it's almost certainly a pointer to a shared context struct whose relevant field gets set upstream of this handler, not a plain value — not traced further this session).

**Bottom line unchanged**: the actual "decode starts" trigger is very plausibly a pure UI/screen-lifecycle event (opening the front-panel "RTTY DECODE" screen) with no CI-V equivalent at all — consistent with the user's own description of it as a menu action, not a mode or CI-V-settable parameter. The still-unexamined `0x20058d78` "digital-text-mode manager" dispatcher (mode-identity bytes `'R'`/`'a'`/`'\\'`/`']'`, its own state-code handling for things resembling screen open/close) remains the best lead for that specific question — genuinely worth a real decompile pass next, now that this session has shown several previously-"broken" addresses in this exact neighborhood just needed the disassembly-context fix applied, not real static-analysis dead ends.

## Coming at it from the settings side: found real RTTY menu-item names, and the actual DSP-parameter-push mechanism that consumes them (same day, continued)

User's new angle: instead of chasing "what starts decode," search for whoever *uses* RTTY's own settings (Mark Frequency, USOS, Twin Peak Filter, etc.) — real, working code has to read those values somewhere, and that's a concrete, searchable question even if "decode start" isn't.

**Found the real menu-item name strings.** The menu-item-*names* table `notes/diode-matrix.md` flagged as "still-unlocated" (separate from the 216-item value-format table it did find) turned out to be sitting right where the earlier "RTTY DECODE" string search had already surfaced hits without following up: a large English+Japanese label pool around `0x2035a000`-`0x2035f000`. Direct string search there found real, clean menu-item names: **`"RTTY Decode USOS"`** / `"Decode USOS"` (`0x2035c390`), **`"RTTY TX USOS"`** / `"TX USOS"`, **`"RTTY FFT"`** (×4), and **`"RTTY Mark Frequency"`** (`0x2035cfd1`) — genuine, human-readable confirmation that these settings exist as named, user-facing menu items, alongside plenty of unrelated ones (`CI-V USB`, `REMOTE Transceive Address`, `[AUTOTUNE] Key`, etc. — a general menu-label pool, not RTTY-specific). No static path from these strings to an index number was found (same computed-table-access wall as everything else UI-side), so this didn't by itself answer "which of the 216 menu items is this."

**Pivoted to a completely different, already-half-open thread instead, and it paid off big:** `notes/multi-cpu-images.md`'s DSP-comms investigation had already found and fully mapped `dsp_param_sync_tick`/`dsp_cmd_table_init` (a 24-word live "parameter table" diffed and pushed to the DSP over `SCIF5` every tick) but left one thing explicitly open: *"The ~22 individual DSP live-sync parameters not yet individually named — trace each `dsp_cmd_table_init` slot's real data source."* Six of those 24 slots (indices 2/3/4/7/8/14) are seeded from six plain global variables (`DAT_200b1cd0`/`d4`/`d8`/`dc`/`e0`/`e4`) rather than fixed literals. One of them, `DAT_200b1ce0`, has a second reader besides the boot-time init function — inside a function at `0x200b1f24`, which turned out to belong to a much bigger, previously-untouched function: **`dsp_param_table_rebuild_from_settings`** (renamed from `FUN_200b232c`, real start `0x200b18c0` — another instance of the tail-call function-boundary-merge artifact from earlier today).

**This function is the real answer.** It runs whenever a dirty flag (`DAT_200b2b18`) is set, and rebuilds *all 22* live DSP parameter words from a large settings struct (`DAT_200b1ca0`, resolves to **`0x203def00`** — the *same* address `notes/multi-cpu-images-history.md` already found feeding `factory_file_load`'s DSP-identity check at offsets `+0`/`+0xd`/`+0x1a`; this function shows that struct is actually a much bigger general "live DSP config" block, identity records are just its first few fields). It reads:
- **Per-operating-mode-indexed fields** (`base + mode_index*0x38`, where `mode_index` comes from `FUN_200130a0` — resolves the CI-V/internal mode byte to a small index), including what look like a real min/max passband pair (`+0x330`/`+0x332`, clamped to ±8000 and scaled) and a second value pair (`+0x334`/`+0x336`, offset by 500/scaled by 5) — shape-consistent with **filter passband edges and a shift/tone offset**, though not proven to be RTTY's specific Mark/Shift fields without further work.
- **Mode-index-4-only global fields** (`+0x2d8`/`+0x2d9`, read only when the resolved mode index equals `4`) — a strong RTTY candidate given this session's own earlier finding that operating-mode index 4 is very plausibly RTTY (the shared, otherwise-trivial `operating_mode_change_dispatch` hook entry).

The function ends by calling `dsp_param_sync_tick()` — i.e. **this is the literal, concrete mechanism that takes live settings (RTTY's included) and pushes them to the DSP over `SCIF5`**, running continuously/on-demand rather than through any discrete "start decode" call. This is real, working confirmation — not just a plausible story — for the working theory this whole thread has converged on twice already today: the DSP is configured live and demodulates continuously per its currently-synced parameters, with no CPU-side "enable RTTY decoding" moment to find because there isn't one architecturally.

**Still open, consistent with the rest of this project's UI/settings tracing**: no static writer was found for either the dirty flag (`DAT_200b2b18`) or the six seed globals (`DAT_200b1cd0`-`e4`) or the struct fields this function reads — same EEPROM-shadow-load pattern (bulk-loaded at boot, individually written through some generic/computed menu-value-set mechanism, not per-field named code) seen everywhere else this project has looked at settings storage. Renamed and commented `dsp_param_table_rebuild_from_settings` in Ghidra with the full derivation.

**Where this leaves things**: this doesn't find a "start decode" trigger (further confirms there probably isn't one), but it *does* answer the user's actual question — yes, RTTY's own settings are genuinely read and used by real code, and now we know exactly which function and exactly what they're used for (building the DSP's live parameter sync words). A good, concrete, connected answer across three previously-separate investigation threads (RTTY/SSTV, the DSP-comms/`SCIF5` thread, and the menu-value-table thread from `notes/diode-matrix.md`), even though the original "how does decode start" question remains open and — after four independent CPU-side dead ends now — increasingly looks like it simply doesn't have a CPU-side answer to find.

## Sweeping the actual audio hardware: found a real, live SSIF capture pipeline into the main CPU — but no reader yet (same day, continued)

User's question, well-targeted: given `SCIF5` (the DSP command link) has been swept clean of anything resembling "decoded text comes back," does the evidence actually point to RTTY decode running on the *main CPU* rather than the DSP/FPGA? Answered by going and looking at the other confirmed CPU↔DSP link — `SSIF0`/`SSIF1`, the continuous audio-sample transport `sdk/api/audio.md` already knew existed but had never traced into actual code.

**Found the real SSIF driver pair**, renamed **`ssif0_bring_up_and_pump`** (`0x20060778`) and **`ssif1_bring_up_and_pump`** (`0x20060888`) — near-mirror-image functions, each with two modes selected by a hardware status bit: a one-time bit-banged codec handshake (~20 alternating status-poll/toggle rounds) on first call, then on every subsequent call, real DMA-buffer processing. `ssif0`'s pump direction writes outgoing sample data into a DMA descriptor (TX); **`ssif1`'s pump direction is the interesting one — it invalidates the D-cache over a freshly-DMA'd buffer, extracts 36 16-bit samples from the upper half of each 32-bit DMA word, and calls a real ring-buffer-push function** (renamed **`ssif_rx_ring_push_frame`**, `0x2005fd24`) that copies each 72-byte frame into an **8-frame circular buffer at `0x203fc246`**. This is genuine, confirmed, continuous real-time audio capture landing in main-CPU RAM — not a hypothesis, an actual traced DMA pipeline.

**Both functions are ticked from the real main operating loop.** Found their only callers: two adjacent call sites (`0x20005be8`/`ec`) inside a periodic function that turned out to be **`main_operating_loop`** (renamed from `FUN_20029de8`) — and this is the same function that calls `digital_mode_log_writer_tick()` directly in its body, **finally closing the two-session-old "find the real owner/caller of the `0x200bb400`-area dispatcher" open item** from the very first RTTY session (2026-08-30's notes had flagged "give `0x200bb400`+ a proper Ghidra function boundary and find its actual caller/feature owner" — resolved as a side effect of this sweep). `main_operating_loop` is a large, real power-state/mode service loop (tuner engage, `FUN_200b4f4c`, dozens of per-subsystem service calls every iteration) — squarely the "main idle loop" this project's notes have referenced by description several times without ever pinning down its address.

**The SSIF pump calls are gated behind a flag at `0x2039038c`** — sitting in the exact same `0x2039xxxx` struct cluster this whole session has been tracing: shares the cluster with `digital_mode_log_writer_tick`'s own state byte (`0x20390368`) and the other single-byte flags (`0x20390064`-`0x20390067`) already tied to RTTY-adjacent code from earlier sessions. A hex-literal search for this flag's address found it in exactly 4 places total: the SSIF init table (already known), the tick-loop's own read, and two literal-pool slots inside/near `main_operating_loop` and a neighboring function (`FUN_2002b878`) — **but decompiling both didn't turn up an obvious, clearly-attributable write to this specific slot** (a lot of adjacent `0x2039xxxx`-struct field writes exist in `main_operating_loop`, just not one unambiguously traced to this exact flag in the time spent) — so "what actually turns SSIF audio capture on" stays open, just narrowed to two very short, already-in-hand functions rather than the whole binary.

**The audio ring buffer itself has zero consumers.** Exhaustive hex-literal search for `0x203fc246` (and the earlier intermediate extraction buffer, `0x20060970`'s target `0x203fc532`) across the entire 3.7 MB image found exactly one hit each — the writer itself. Nothing in any disassembled main-CPU code reads these buffers.

**What this actually answers**: it's real, working confirmation that a continuous SSIF-based raw-audio-capture pipeline exists on the main CPU, gated by a flag tied to the same digital-mode-manager struct cluster RTTY code lives in — concrete support for "RTTY decode happens on the main CPU, fed by DSP-filtered audio over SSIF" rather than "the DSP does it and ships text back" (which the earlier `SCIF5` sweep had already made look unlikely). **What it doesn't answer**: the actual demod loop — whatever would read this ring buffer and turn samples into Baudot characters — still isn't found anywhere in `body.bin`. The pipeline now traces all the way from DMA hardware into a live 8-frame buffer in main-CPU RAM; the gap has narrowed to exactly one missing piece (the reader), rather than the whole audio path being unaccounted for.

**Next step if picked up again**: (1) pin down the actual writer of the `0x2039038c` enable flag (narrowed to `main_operating_loop`/`FUN_2002b878` and their immediate neighbors); (2) sweep for a reader of the `0x203fc246` ring buffer that isn't found via literal-address xref — worth checking whether it's read through a level of pointer indirection (a "current audio source" struct field set once, matching this project's recurring settings-storage pattern) rather than a direct literal, since that would explain why the exhaustive hex search came up empty despite the buffer clearly being designed to be consumed.

## Looking for an FFT/tone-detector near the RTTY code — a real, converging negative result (same day, continued)

User's suggestion: if RTTY decode really runs on the main CPU, there should be a real tone-detection implementation (FFT or Goertzel) somewhere near the RTTY code — finding it would lock down the "main CPU" theory much harder than the architectural SCIF5/SSIF reasoning alone. Went looking.

**The one confirmed real FFT in this firmware is single-purpose.** `spectrum_scope_fft_and_dbscale` (`0x20008358`, from the 2026-08-30 band-scope session) is a genuine textbook 512-point radix-2 Cooley-Tukey FFT — but `references_to` shows exactly **one caller**, its own band-scope task. Its twiddle-factor table (`0x2018a06c`) has exactly one occurrence anywhere in the 3.7 MB image too (hex-literal search). **Not shared with RTTY** — whatever the "RTTY FFT" menu item (found last message) actually drives, it isn't this function.

**Swept the whole digital-mode code cluster for a second FFT or a Goertzel-shaped routine — found neither.** Listed every function in the `0x20059e34`-`0x2005cbc4` range (the rest of `digital_mode_log_writer_tick`'s own 104-entry state-handler table, states not yet individually decompiled) — all still-unnamed, but given the states already decompiled are confirmed file-I/O (open/write/close), and this is the SD-log-writer's own state machine (not a signal-processing task), this cluster reads as the wrong place to expect one. Also checked `spectrum_scope_fft_task`'s own creation wrapper (`FUN_200096c8`) rather than assuming its shape — it's just an `itron_act_tsk` spawn call, the real task loop is a separate function not re-derived this pass.

**Ran a direct, targeted search for RTTY's own real tone constants as literals — zero hits, three independent encodings.** Searched for `2125.0` and `2295.0` (mark/space, using the shift confirmed in the on-screen "45bps BAUDOT Mark=2125Hz, Shift=170Hz" caption from two messages ago) and `170.0` (the shift itself) as 32-bit float, 64-bit double, and — for `2125`/`170` — plain decimal integer. **No match anywhere in the entire 3.7 MB image for any of them, in any encoding.** Also recall from earlier this session: a direct search for the classic 32-entry ITA2/Baudot code table (as a literal ASCII byte sequence) also came up empty.

**Honest reassessment, not just another dead end to log**: this is now **three independent, well-targeted searches for CPU-side RTTY-decode signatures — a Baudot lookup table and two different encodings of the actual tone frequencies — all converging on the same negative result**, on top of the earlier `SCIF5` sweep finding no "decoded text returns from the DSP" channel and the SSIF ring buffer (last message) having zero found readers. Taken together, this is more ambiguous than last message's "leans CPU-side" framing suggested. Two readings both remain live:
- **Still consistent with CPU-side decode**: literal Hz constants aren't the only way to implement a Goertzel/FFT tone detector — a real implementation could hardcode an integer FFT-bin index or a pre-computed fixed-point coefficient instead of a floating Hz value, which wouldn't show up in any of these searches; the actual code could also simply be in a part of `body.bin` this project hasn't looked at yet (a 3.7 MB image, most of it never individually swept).
- **Newly-live alternative**: the SSIF RX ring buffer with zero consumers might not be RTTY's feed at all — it could belong to `voice_recording_file_task`'s own still-unresolved audio-source question instead (a near-identical open item this project has tracked since before this session), and RTTY's real decode could still be DSP-side after all, returning to the CPU through a `SCIF5` traffic shape not yet recognized as such (the existing characterization, while thorough, was built by tracing *known* call sites — a receive-only/interrupt-driven RX path feeding a mailbox nobody's called into yet wouldn't necessarily have surfaced the same way).

**Bottom line**: the FFT trace, run as directly as this session could manage, did not confirm CPU-side decode the way finding a shared or RTTY-adjacent tone-detector would have. It's a real, converging negative result worth recording plainly rather than reading past — this genuinely is a harder question than the architectural reasoning alone suggested, and static analysis has now tried essentially every angle available without `body.bin`-wide brute force or live hardware. That's the honest stopping point for this thread barring a new concrete lead.

## `0x20058d78` fully decompiled — it's the digital-mode SD-log file-I/O state machine, not a screen-lifecycle gate (same day)

User fixed the disassembly at `0x20058d78`. The old merged function (`FUN_2005d234`/`0x20058d78`, still one Ghidra function object spanning both — the tail-call boundary-merge from earlier today wasn't split, just made readable) now decompiles as one coherent 844-instruction function. Renamed to **`digital_mode_log_writer_tick`** — this is the periodic per-tick driver for a real, fully-traced state machine, not a screen controller:

- **Top of the function**: reads a "current operation state" byte (`*DAT_2005cbc4`, actual address `0x20390368` — the same struct base referenced under several other literal-pool aliases throughout this cluster) and, if `< 0x68` (104), calls `((void(*)())DAT_2005d9c0[state])()` — **a real 104-entry function-pointer table** (base `0x2019b70c`, dumped directly from memory). Entries cluster into groups sharing one handler: state `0`→its own handler, `1`-`10`→one shared handler, `11`-`14`→another, `15`-`21`→another, **`22`-`37`→one big 16-state handler**, `38`+ continues (not fully mapped).
- **State 0** (renamed **`digital_mode_log_state0_kickoff`**, `0x200596a8`): does almost nothing but immediately advance the state to `0x13` (19) and kick a couple of housekeeping calls — i.e. state 0 is a trampoline into the real sequence, not an idle/wait state with its own logic.
- **States 22-37** (renamed **`digital_mode_log_file_io_states_22_37`**, `0x2005a6c4`): a genuine, complete **open → write header → write a 20-byte record → close** file pipeline — real calls matching the file-RPC-shaped primitives (`FUN_20021500`/`FUN_20023414`-style async-poll pattern already seen elsewhere in this project), builds a `\`-joined filename from two path fragments (state `' '`/`0x20`), and **copies exactly `0x14` (20) bytes** from `DAT_2005afe8` at state `'#'`/`0x23` — the *exact* size of `rtty_decode_log_service`'s own "pending record" field discovered two sessions ago. Finishes at state `0x25` by resetting to state `0` and calling `operating_mode_change_dispatch(0x37)` plus the ever-present `FUN_20057fdc()` cleanup call.
- **`digital_mode_submode_change_classifier`** (`0x2005d094`, only called when state `== 0`): the mode-byte-to-normalized-group classifier fully traced earlier today, confirmed for real this time — it's what feeds `operating_mode_change_dispatch(0xe / 0x13+0x2f / 0x5e)` for RTTY/CW-R/WFM-family "pseudo-mode" transitions.
- The **RTTY-only branch** in the tick function (`bVar13 = mode=='R'`) clears a 56-byte buffer (`DAT_2005d9b4`) and calls `FUN_2005cf20()` (renamed nothing yet — reprograms a "current log target" pointer from a small lookup table `DAT_2005d9ac[*DAT_2005d9b0]`) whenever a flag (`state_struct[3]`) is set — reads as "the log target changed, re-arm the writer," not a "decode is starting" signal; no static writer of that flag was found (same computed/indirect-write pattern as everything else UI-side in this project).

**This fully closes the two-session-old "what is `0x20058d78`" question**: it's the shared SD-card decode-log writer's own state machine (open/write/close cycle, running continuously in the background for whichever digital mode is active), essentially the real internals behind `rtty_decode_log_poll_task`'s previously-opaque "generic file-I/O client" characterization — not a screen/UI controller, and not the demodulator. **It does not show a "MENU → Decode" screen-open gate anywhere** — nothing in this state machine waits for a screen to be opened; it appears to run whenever the operating mode is a supported digital mode, independent of whether the on-screen decode box is currently displayed.

**Updated working theory**: "RTTY mode → MENU → Decode" most likely toggles a **separate, still-unfound UI-only consumer** (the on-screen decode-text box renderer) that reads from the same underlying decoded-character stream this log-writer also consumes — the log-to-SD-card feature and the on-screen live-decode display are two independent readers of one producer, not sequential steps of one pipeline. The actual producer (whatever converts demodulated audio into characters) remains exactly as unfound as before this whole `0x20058d78` thread started — this was a real, substantial resolution of an adjacent question, not the one originally being chased. **This static-analysis approach (CPU-side code tracing) has now been pushed about as far as it profitably goes** across three full sessions and every plausible entry point (file-write path, mode-change path, screen/log-writer state machine); live JTAG (breakpointing around `SCIF5` traffic or the DSP interface during real RTTY reception) is the honest next step if the underlying producer is still wanted, not further static tracing from here.

## Archived from kernel-rtos.md on 2026-09-24

Verbatim narrative moved out of the current-state file to keep it a living reference rather than
a session log. Two blocks, kept in original order.

## CI-V command dispatcher — found, and one genuine undocumented command (2026-08-30)

The long-open "real CI-V command dispatcher consumer" item above is resolved. Full derivation in the
history file's "The real CI-V command dispatcher found, and a genuine undocumented command (0x2A)
confirmed" section — summary:

- **`civ_rx_frame_stage_and_dispatch`** (`0x2000b258`) → **`civ_dispatch_lookup_validate`** (`0x2000b03c`,
  indexes **`g_civ_cmd_table`**, base `0x2018aa2c`, 43 entries covering wire command bytes `0x00`-`0x2A`,
  each `{handler_base_idx; subcmd_list ptr}`) → **`civ_dispatch_invoke_handler`** (`0x2000acd8`, permission-
  gates against **`g_civ_handler_table`**, base `0x2018ab84`, 16 bytes/entry, function pointer at `+4`) →
  the real per-command handler.
- Cross-checked entry-by-entry against the real manual (`docs/IC-7300_ENG_FM_12b.pdf`,
  pages 19-2 to 19-13): every unimplemented table slot (`0x0C`/`0x0D`/`0x12`/`0x1D`/`0x1F`/`0x20`/`0x22`/
  `0x23`/`0x24`/`0x29`) matches a real gap in the manual's own command list — strong confirmation this
  table really is CI-V's (unlike the retracted `sdcard_file_rpc_dispatch_task` false lead below).
- **Command `0x2A`, subcommand `0x01` is real, fully implemented, and completely absent from the manual**
  (whose table ends at `28 00`) — **the undocumented CI-V command**. Cross-checked against `wfview`
  (open-source multi-model CI-V control suite, github.com/wf-group/wfview): **zero knowledge of `0x2A`
  across all ~40 of its supported Icom models**, not just the IC-7300 — no third-party implementation
  anywhere in that project's rig database has ever encountered it either. Handler:
  **`civ_cmd_2a_handler_UNDOCUMENTED`** (`0x20010710`).
- **Continued tracing (same day) — converges on the antenna tuner engage hardware.** The frequency
  ceiling is `60,000,000` (60 MHz) exactly. Far more significantly: the handler's data byte `2`
  ("engage") reaches **`tuner_engage_gpio_toggle(1)`** (renamed `FUN_2001e720`, bit-twiddles
  `DAT_2001f50c`/`DAT_2001f510` in tandem) — the *identical* call the real, documented `1C 01` tuner
  command's own "start tuning" path (`civ_cmd_1c01_tuner_handler` → `civ_cmd_1c01_tuner_dispatch` →
  `tuner_start_tuning_sequence`) makes, and data byte `1` ("arm") shares `tuner_freq_and_txstate_precheck`
  with that same documented path. Reads as an **alternate/bypass trigger for the tuner engage hardware**,
  independently coded with lighter gating (skips the documented path's TX-state/split/mode checks) —
  plausibly a factory/production-test shortcut, not confirmed as literally "the tuner command" since its
  own state machine (`g_civ_2a_state`) is fully independent.
- **Correction, same day**: `DAT_2001f50c`/`DAT_2001f510` are **not** a GPIO shadow as first guessed —
  they're pointers to `0x203902d4`/`0x203902d6`, a generic shared status/interlock flags byte pair with
  60+ unrelated call sites across the firmware (checked via `references_to`), not tuner-specific state.
  The user supplied a real schematic/parts-list map of the tuner's relay network (4× `BU2092FV-E2`
  serial-in/parallel-out relay drivers, shared `TDAT`/`TCLK`/`TOE`, individually latched by `TSTB1`-`4`
  — full relay map now in `notes/ic7300-hardware.md`), but the raw P7 port data register
  (`0xFCFE301C`) that would carry those signals has exactly one reference in the whole image — the
  generic one-time boot GPIO init, same signature as the already-solved `DRESD`/`P2_6` case — so the
  real runtime relay-shift-out code goes through some other, not-yet-found indirection.
  **Exact bit assignments confirmed off the schematic, 2026-09-09** (previously only known as
  "shared `TDAT`/`TCLK`/`TOE`, individually latched by `TSTB1`-`4`" with no bit numbers): `TSTB1`=`P7_1`,
  `TSTB2`=`P7_2`, `TSTB3`=`P7_5`, `TSTB4`=`P7_6`, `TCLK`=`P7_3`, `TDAT`=`P7_4`; also on the same port,
  `TOE`=`P7_7`, and both `PHASEI`/`IMPI` read as `P7_8` (unconfirmed whether that's a genuine shared/
  muxed pin or a transcription slip — don't treat as settled either way).

  **Found, same day, using those exact bit numbers as a targeted search** — the standing "some other,
  not-yet-found indirection" is resolved. `TCLK`/`TDAT` are **not** bit-banged GPIO at all —
  `tuner_relay_serial_bus_init` (renamed from `FUN_200b3a30`) configures `PFC7`/`PFCE7`/`PFCAE7`/`PMC7`
  to put `P7_3`/`P7_4` into real peripheral (alt-function) mode, routing them to a small on-chip
  serial-shift peripheral at `0xE800A800`-`0xE800A814` (register shape matches the confirmed RSPI2
  poll-status-then-write-data pattern, but at different addresses — **not yet identified against the
  RZ/A1H manual**, a real open item if the exact shift-clock timing ever matters). This fully explains
  why no `TCLK`/`TDAT` bit-bang loop on raw `P7` was ever found — it was never going to be GPIO.

  `TSTB1`-`4`, however, genuinely **are** GPIO, driven by `tuner_relay_tstb_strobe_dispatch` (renamed
  from `FUN_200b391c`, registered as event `0xa0` off the same generic per-tick dispatcher already
  confirmed servicing RSPI2/SSIF/front-panel) via masked writes to `PSR7` (`0xFCFE311C`, not the plain
  `P7` data register — this is why the earlier `0xFCFE301C`-only search came back empty, the exact same
  "check the *actual* register used, not just the data register" lesson this project has hit before).
  Picks one of 4 pending "dirty" bits (one per relay-driver chip) and pulses it via a 2-phase write pair
  (the "hi" half then, after a ~35-iteration software delay, the "lo" half) from a 32-byte table labeled
  `g_tuner_tstb_pulse_table` (`0x20335F98`, lo half at the base, hi half at `+0x10`) — **the touched bit
  for index 0/1/2/3 is bit 1/2/5/6, an exact, independent match to the schematic's `TSTB1`/`TSTB2`/
  `TSTB3`/`TSTB4` = `P7_1`/`P7_2`/`P7_5`/`P7_6`**, real code confirming the real pin reading with zero
  ambiguity in the bit selection itself (the two 16-bit halves' precise set-vs-clear polarity within
  `PSR7` carries the same "structurally motivated, not independently confirmed" caveat `gpio.c`'s own
  docstring already flags for this register family generally). **Renamed and PLATE-commented in Ghidra,
  2026-09-09** (both functions plus the table) — high-confidence findings only; the still-open items
  below were deliberately left as their auto-generated `FUN_*` names.

  Surrounding cluster, also found (not yet renamed — their own roles read clearly from direct decompile,
  but weren't independently cross-checked against real hardware the way the two renamed functions were):
  `FUN_200b3c5c` (cold-boot driver init, called from the same init-sequence block as the front-panel/
  SD-card driver inits) calls `tuner_relay_serial_bus_init`, sets all 4 chips' target state to `0x555`,
  asserts `TOE` active-low via `PSR7`, waits 10ms, then calls `FUN_200b3bf4` (default/all-off relay
  pattern). `FUN_200b3d34` (the periodic per-tick state machine, serviced by the same generic dispatcher
  as `tuner_relay_tstb_strobe_dispatch`) builds a 2-bit-per-output pattern from two 24-byte target
  arrays — sizes matching `notes/ic7300-hardware.md`'s own `RL20xx`/`RL21xx` relay table almost exactly
  (4 chips × 6 outputs × 2 bits) — and hands it to `FUN_200b3718`/`FUN_200b37dc`, which marks the
  per-chip dirty bits `tuner_relay_tstb_strobe_dispatch` consumes.

  **Not yet proven, medium confidence**: the concrete end-to-end link from `tuner_engage_gpio_toggle`/
  `civ_cmd_1c01_tuner_handler`/CI-V `0x2A` down to this specific cluster — plausible (same general RAM
  region, same idle-tick-dispatcher servicing pattern already confirmed for other tuner-adjacent code)
  but no direct pointer/call chain traced yet connecting them. `PHASEI`/`IMPI` (`P7_8`) ambiguity also
  still open — `port_bulk_gpio_init_pass1` does configure that bit as *input*, at least consistent with
  either/both being a CPU-read sense signal rather than an output, but no specific `PPR7` bit-8 read
  found yet to confirm which.
- **First real hardware-pin-level confirmation, same day**: following up the user's `EKEY`/`PHASEI`/
  `IMPI`/`SWRL`/`TPWRL` hint found **`tuner_jack_poll_and_autotrigger`** (renamed `FUN_2006672c`, runs
  every idle-loop tick) and **`tuner_jack_signal_precheck`** (renamed `FUN_20066154`) — both read the
  `[TUNER]` jack's `TCON`/`EKEY` pins (`P0_4`/`P6_2`) directly via the real port-pin-read register
  (`g_ppr_register_base`, `0xFCFE3200` family), the first genuine GPIO-level tie of this code cluster to
  a real, schematic-named signal (see `notes/ic7300-signal-chain.md`'s `P0_4`/`P6_2` rows). On a
  successful `EKEY` + frequency/TX-state check, `tuner_jack_poll_and_autotrigger` calls
  **`tuner_engage_from_jack_trigger`** → `tuner_engage_gpio_toggle` — a **third independent trigger path**
  into the same primitive, alongside documented CI-V (`1C 01`) and undocumented CI-V (`0x2A`).
  **Open refinement**: `TCON`/`EKEY`/`ESTA` are the *external* tuner-accessory jack's own signals — not
  confirmed to be the *internal* relay network's own `TSTB`/`TCLK`/`TDAT` bus, so "coordinates with the
  tuner subsystem" and "physically drives the internal relay network" remain two separately-unconfirmed
  claims. The `SWRL`/`TPWRL` hint didn't pan out on this function's own threshold locals (traced to
  generic shared state, not power/SWR samples) — best remaining lead is checking `0x2001f168` (the
  paired tuner housekeeping function) for a `PPR1` read, not yet done. **`PPR1` clarified, 2026-09-09**:
  not a distinct schematic-named signal (the user checked and couldn't find one under that name) —
  it's this project's own already-established register-naming shorthand for "the Port Pin Read
  register, Port 1" (`0xFCFE3204`, already used this way in `notes/firmware-update.md`'s own
  `P1_6`/`PDV` trace), which reads all of Port 1's pins at once. `SWRL`=`P1_15`/`TPWRL`=`P1_14` (both
  already in `notes/ic7300-signal-chain.md`'s own P1 pin table) are just two bits *of* that same
  register, not separate registers of their own — so the still-open lead is unchanged in substance
  (does `0x2001f168` read `0xFCFE3204` at all, and if so do bits 14/15 matter to it), just no longer
  confusing to phrase. See the history file for full derivation.

## Follow-up, 2026-09-20/21 — independent Opus review of the sweep's own uncertain items. Three
## hypotheses above were WRONG and are now replaced with confirmed answers; two are now
## confirmed; two are honestly bounded with proof they can't go further without live RAM access.

Requested specifically to stress-test the sweep's own shakiest calls before they hardened into
assumed fact — this project's own standing discipline of getting a second opinion on uncertain
findings. Full detail in the request/response; summarizing the corrected state here.

**Corrected: `FUN_200293c8`/`FUN_200506d0` are external-IRQ pin config, not a 6-channel
peripheral.** The "6 similarly-offset struct instances" reading was a misread — those six offsets
are six different GPIO port-mux register groups (PBDC/PFC/PFCE/PFCAE/PIPC/PMC) at the *same* port
offset, the identical septet idiom already documented on `pwrk_irq7_config_init`, sharing its own
base pointers. Cross-checked three independent signals (port-mux bit, `INTC.ICR1` sense bits, GIC
ID) and derived `IRQ_n = GIC ID 32+n` from this project's own confirmed IRQ7=39/IRQ4=36/IRQ3=35
map: `0x200293c8` configures **external IRQ6** (`P1_6`), `0x200506d0` configures **external IRQ1**
(`P1_1`) — renamed `ext_irq6_config_init`/`ext_irq1_config_init`. Bonus cross-link:
`notes/memory-map.md` already has RTC (`IC351`)'s `RTC_IRQ` on `P1_1`-`P1_3`, so **IRQ1 is the RTC
interrupt line** — nicely ironic given the next finding. Note `ext_irq1_config_init` never
registers/unmasks a handler (config only) — where that happens is still open.

**Corrected: the RTC bit-bang hypothesis for `FUN_200605fc` was WRONG — it's SSIF (I2S audio)
bring-up.** Resolved its literal pool directly: `0xE820B000` = `SSICR_0` (already in
`notes/memory-map.md:189`, whose own docs note `0x2005fdb4` as SSIF0/1's shared init — and this
function's third instruction calls exactly that), `0xFCFE3200` = `PPR0` (pin-*read* register, so
the ~20 wait loops are startup pin-state synchronization on I2S clock/word-select lines settling,
not a bit-banged data protocol), and the DMAC/MTU2-status addresses referenced alongside match
`notes/ic7300-signal-chain.md`'s own already-noted SSIF+DMAC pairing. The `32000` passed to
`FUN_20063448` is a coincidental MTU2 interval unrelated to OSTM0's own `CMP=32000` tick source —
confirmed by decompiling it (writes an MTU2 compare-match target one interval ahead). Independent
confirmation RTC can't be the answer: the real RTC (`IC351`) is an I2C part on `RIIC1`, not
bit-banged — its only GPIO tie-in is the `RTC_IRQ` pin just resolved above, a completely different
function. The misleading RTC plate comment on `FUN_200605fc` has been replaced with this finding;
`FUN_2006099c` (part of the same SSIF cluster) decompiled and confirmed as a state-block reset,
not a separate subsystem. `FUN_200b7020`'s earlier guessed connection to this cluster is
**unsupported** — retracted, no evidence found either way.

**Confirmed: `FUN_2007ed9c`/`FUN_2007ede0` really do belong to `ui_graphics_lifecycle_task`** —
by real data this time, not the original address-proximity guess. Both store message-buffer
handles into the same struct (`0x20390634`), which `references_to` shows is read from inside
`ui_graphics_lifecycle_task`'s own address range. Not renamed (what the buffers carry is still
unknown), but the linkage itself is now a confirmed fact, documented in plate comments.

**Resolved, all three "never decompiled" candidates — two guesses were wrong**:
- `FUN_2017c618` is **not a checksum** — it's a textbook unsigned 32-bit restoring-division
  routine (an `__aeabi_uidiv` equivalent). Renamed `udiv32_generic`. The `nvram_multirecord_load_
  and_verify` call site is computing a record/page-count division, not an integrity check —
  correcting that part of the original NVRAM-cluster writeup.
- `FUN_2017c766` is confirmed a zero-fill wrapper tail-calling the *real* 3-argument memset,
  found in the same pass: `FUN_2017c758` (arg order `(dst, count, fill)` — renamed `memset_generic`,
  confirmed with a nonzero fill from another caller), so `FUN_2017c766` becomes
  `memset_zero_generic`. Sibling to `memmove_generic`/`memcmp_generic`, same runtime cluster.
- `FUN_20024738` is a **signature-keyed NVRAM boot-mode dispatcher** — reads a 16-byte tag from
  NVRAM offset `16000`, walks a 4-entry signature+function-pointer table, and calls the match.
  Connects directly to `FUN_2002aeac` below (same NVRAM offset). Not renamed; enumerating its 4
  table entries would name all 4 boot modes — flagged as a good next step, not attempted.

**`FUN_2002aeac` reassessed: not merely a trivial stub — an always-false predicate that's
load-bearing.** Its single, always-`0` return value is genuinely stored and branched on inside
`cold_boot_hw_init`, permanently selecting one path over an alternative. That alternative's own
sibling branch ends by writing the *same* 16-byte NVRAM slot `FUN_20024738` (above) reads and
dispatches on — offset `16000` is a persistent "what should the next boot do" request slot,
written by reset paths and consumed by the dispatcher. Read as a plausible (not proven)
deliberately-disabled feature gate, not dead/meaningless code — a genuine constant wouldn't
normally be persisted and branched on this way.

**Confirmed: `FUN_20005dd8`'s delay unit is microseconds, on `OSTM1` (not `OSTM0`, not
`dly_tsk`).** Resolved the full register set (`OSTM1TS`/`OSTM1TT`/`OSTM1CNT` at `0xFCFEC414`/
`...18`/`...04`) and the exact comparison (`us*32 <= counter`, i.e. real microseconds at the
confirmed 32MHz `P0φ`). So `cold_boot_hw_init`'s own three calls are `10ms`, `30ms`, `100µs` —
not ticks. Renamed the whole cluster: `ostm1_busywait_delay_us`/`ostm1_counter_start`/
`ostm1_delay_target_reached`/`ostm1_counter_stop`.

**Honestly bounded, not resolved further — proven to need live RAM access, not more static
work**: `FUN_2000a0a8`'s (`0x20396AC8`), `FUN_2000a264`'s (`0x20390028`), and `FUN_20035af4`'s
(`0x203901FD`/`0x203FC621`) target addresses each appear in **exactly one** literal pool
image-wide (their own) — a real, checked negative result, not "didn't look hard enough." Two
others got partial answers: `FUN_200b47f0` writes `PSR1` (Port Set/Reset), plausibly driving pin
`P1_0` high (PSR base inferred, not manual-confirmed); `FUN_200b4800`'s target (`0x203DEF00`) is
the firmware's big shared global state block (36 literal-pool references image-wide, `cold_boot_
hw_init` is its only direct caller here); `FUN_2006756c`'s target (`0x2039041C`) is a small
feature-state block with 2 real readers, one of them the front-panel status-frame builder — the
specific feature itself still unnamed. Concrete next step for all of these, not attempted:
a QEMU RAM watchpoint on the unresolved addresses (this project's own established technique,
see `qemu-machine/README-history.md`'s GDB-perturbation entries for how to do this safely).

**Two caveats the reviewing agent flagged on its own work, worth a manual check before treating
as fully hardened**: the `P1_6`/`P1_1` pin identifications rest on a stride-4 port-numbering
pattern derived from 2 already-confirmed data points, not read directly from the RZ/A1H manual;
`FUN_200b47f0`'s `PSR1` base address (`0xFCFE3100`) is inferred from confirmed neighboring
registers, same caveat.

Ghidra state: 9 further renames, 17 further plate comments (2 of which explicitly replace
earlier, now-corrected comments — `0x200605fc`'s RTC guess and `0x2007ed9c`'s proximity-only
guess), all saved.

## Follow-up, 2026-09-21 — every one of the previous section's own two flagged caveats (the
## derived-not-manual-confirmed pin/register identifications) now directly confirmed against the
## real RZ/A1H hardware manual (`docs/REN_r01uh0403ej0600_...pdf`, already
## sitting locally, extracted via `pdftotext`) and the real IC-7300 schematic (user-supplied)

**The stride-4 port-register derivation for `ext_irq6_config_init`/`ext_irq1_config_init` is
exactly right, confirmed address-by-address, not just pattern-matched.** The manual's own port
register table gives `PMC1`=`0xFCFE3404`, `PBDC1`=`0xFCFE7104`, `PFC1`=`0xFCFE3504`,
`PFCE1`=`0xFCFE3604`, `PFCAE1`=`0xFCFE3A04`, `PIPC1`=`0xFCFE7204` — every single one matches the
2026-09-21 review's derived offsets from `DAT_2002a0bc` (`0xFCFE7100`) exactly. The manual's own
interrupt-source table also directly confirms `IRQ_n = GIC ID 32+n` (`IRQ0`=32, `IRQ1`=33, ...,
`IRQ6`=38) — no longer just derived from 2 known-good examples.

**Real schematic ground truth (user-supplied) resolves both physical-pin questions the last
section left open**:
- **`P1_6`** (external IRQ6) is net **"PDV"**, connected to `VOUT` of `IC361` (**NJU770F43**, a New
  Japan Radio voltage-detector/supervisor IC) — so external IRQ6 is a real power/voltage-detect
  interrupt, not a data peripheral. Plausibly connects to this project's own extensive PWRK/
  power-state work, not yet cross-linked.
- **`P1_0`** (written by the newly-renamed `frontpanel_mcu_release_reset`, see the table above)
  is net **"FRES"**, wired to the front-panel board's JTAG connector `RESET_IN` → a 10k resistor
  → `RESET_OUT` → the front-panel CPU's (`IC501`, RL78) own reset pin. **`cold_boot_hw_init`'s
  2nd action is releasing the front-panel MCU from reset**, right before any SCIF3 front-panel
  traffic — a clean, concrete answer, not a hypothesis anymore.

**`FUN_200605fc`'s SSIFCR "magic values" decoded against the manual's own bit layout** —
`0xCC`→`SSIFCR_0`: `TIE`=1, `RIE`=1 (both TX/RX FIFO interrupts enabled, channel 0); `0xC4`→
`SSIFCR_1`: `TIE`=0, `RIE`=1 (RX-interrupt-only, channel 1). The DMAC addresses referenced
alongside resolve to `CHCTRL_4`/`CHCTRL_3`/`CHCTRL_5` in the manual's own DMAC register table —
this SSIF0/1 bring-up touches DMAC channels 3, 4, and 5. The real audio-format register write
(`SSICR_0`) itself uses a computed value, not a literal, so its exact sample-rate/format bits
remain unresolved without live QMP capture or tracing `FUN_2005fdb4`'s own computation — a
reasonable stopping point, not pursued further here.

**Lesson reinforced**: the RZ/A1H manual and the IC-7300 schematic were already sitting locally
in `docs/` the whole time — every one of this pass's answers came from
material already on disk, not new acquisition. Worth checking that directory before spending
more static-analysis effort deriving something a datasheet states directly.

Ghidra state: 4 further renames/comments (`frontpanel_mcu_release_reset` renamed; `ext_irq6_
config_init`, `ext_irq1_config_init`, `FUN_200605fc` plate comments updated with the confirmed
findings), saved.

## 2026-12-31: the kernel is Keil RTX, not FreeRTOS

Found while naming the unnamed functions that ran in the emulator. The FreeRTOS identification (moved here from kernel-rtos.md, below) rested on things any kernel on this
chip shares: the interrupt controller's addresses, saving the floating point registers only when used, the order save, switch, restore, and the constant 0x10 for User mode. Nothing in it was
specific to FreeRTOS, and the differences were put down to Icom changes ("unprivileged user-mode tasks", "per-task memory isolation"). Both are plain RTX: the mode check is
in every RTX API function, and the Context ID write is in its task switch. The tasks don't even run unprivileged. "Lower priority number is more urgent" (task-model.md)
was wrong as well.

### Moved from kernel-rtos.md (outdated)

#### Confirmed: a real, ITRON-shaped preemptive kernel

- **Call convention**: kernel calls check the caller's current ARM mode
  (`get_cpsr_mode`, `0x20184bb8` — `mrs r0,cpsr; and r0,r0,#0x1f`). If in
  User mode (`0x10`), trap via `software_interrupt(0)`; if already in a
  privileged mode, call the kernel function directly — skips trap overhead
  for kernel-to-kernel calls. Every traced wrapper (`itron_act_tsk` and
  its siblings) follows this exact pattern.
- **SWI(0) is the general kernel-call trap.** A separate SWI-immediate
  indexed table exists (base+bound both resolve through
  `0x20184850`, `*(uint*)0x20184850 == 1`) but has only **one** real
  entry (`0x200b940c`) — a narrow special case, not the main mechanism.
  Almost everything goes through SWI #0, which internally decides the
  actual operation some other way (not yet pinned down — likely a
  function-code value passed in a register/stack slot before the trap).
- **`swi_handler` (`0x20005050`+8*4... entry at `0x200056dc`,
  ARM-mode — see below) implements a full context switch**, not just a
  syscall dispatch:
  - Compares a pointer pair at `0x20005954` (current vs. next task
    context — a scheduler ready-queue pointer pair)
  - `coproc_moveto_Context_ID(...)` — writes ARM CP15's Context ID
    (ASID) register — **confirms per-task memory-context tagging**, i.e.
    genuine preemptive multitasking with MMU-level task isolation, not a
    cooperative/single-context loop
  - Reads/masks/writes `Coprocessor_Access_Control` around the VFP/NEON
    enable bits (`0xf00000` = CP10/CP11) — **lazy FPU context save**:
    only saves VFP state if the outgoing task actually used it
  - Ends with an indirect call through the new task's saved context —
    the actual switch-to-next-task jump
- Confirms exception vectors execute in ARM state even where Thumb code
  exists elsewhere in the binary (architectural guarantee, not
  implementation choice) — relevant if more vector-adjacent code needs
  the same ARM-vs-Thumb disassembly-context fix `reset_handler` and
  `swi_handler` both needed (see [[base-loader]]).

#### RTOS identity: CONFIRMED — FreeRTOS, Renesas RZ/A1H port, with real customizations

Resolved by direct comparison against
`scratch/r01an5093ej0170-rza1-swpkg/` (Renesas application note
R01AN5093, "RZ/A1H Software Package"), which bundles a full FreeRTOS
port at `gcc/RZA1H_SoftwarePackage/RZA1H_Sample/src/freertos/portable/gcc/arm_ca9_rza1h/`
(`portasm.S`, `port.c`, `portmacro.h`). Multiple independent, exact
matches against our decompiled `swi_handler`:

- **GIC register addresses**: the port's `INTC_ICCIAR_ADDR = 0xE820200C`
  / `INTC_ICCEOIR_ADDR = 0xE8202010` fall exactly inside the
  `0xE8200000`–`0xE822FFFF` I/O region already in [[memory-map]].
- **Lazy FPU/VFP save**: the port's `ulPortTaskHasFPUContext`-gated
  `VPUSH{D0-D15}`/`VPUSH{D16-D31}`/`FMRXNE FPSCR` sequence matches our
  handler's `Coprocessor_Access_Control`-gated VFP save exactly.
- **Overall shape**: `portSAVE_CONTEXT` → `vTaskSwitchContext()` →
  `portRESTORE_CONTEXT` matches our handler's structure (compare
  current-vs-next TCB pointer, then jump into the new task).
- **`portAPSR_USER_MODE == 0x10`** in `port.c` is the exact constant
  `get_cpsr_mode`'s callers compare against.

**Icom customization identified, not stock behavior:** in the reference
port, the `0x10`/User-mode check happens exactly once, as a startup
assertion in `xPortStartScheduler()` (`configASSERT(ulAPSR !=
portAPSR_USER_MODE)`) — ordinary FreeRTOS API calls (`xQueueSend`,
`vTaskDelay`, etc.) are plain C function calls, no trap involved. Our
firmware instead repeats the "check mode, `SWI(0)` if User /
call-direct if privileged" pattern across multiple distinct wrapper
functions (`itron_act_tsk` and its siblings — misleading names now,
kept for continuity, should probably be renamed once the real FreeRTOS
task-API correspondence is confirmed). Combined with the
`coproc_moveto_Context_ID` (ASID) tagging found in `swi_handler`, which
the stock port also doesn't do: **Icom appears to have extended this
base port with real unprivileged user-mode task support and per-task
MMU memory-context isolation** — a genuine, non-trivial modification
beyond the Renesas reference sample, not something to assume away.

**Version caveat — the bundled package is newer than what Icom likely
used.** `scratch/r01an5093ej0170-rza1-swpkg/` (from
https://www.renesas.com/en/software-tool/rza1h-freertos-software-package)
bundles **FreeRTOS Kernel v10.6.1** (`manifest.yml`/`History.txt`,
released August 2023). The IC-7300 first shipped ~2016, roughly 7 years
earlier — likely built against FreeRTOS ~8.x/9.x for this port, not
v10.6.x. Concretely: `History.txt` shows v10.6.0 (July 2023) introduced a
"new MPU wrapper" with opaque kernel-object handles, **task context saved
in the TCB instead of on the task's own stack**, and syscalls running on
a **separate privileged-only stack**. Our `swi_handler` does none of
that — it pushes context onto the *current* stack, the older/classic
`portSAVE_CONTEXT` style — which is actually corroborating evidence
Icom's build predates that overhaul, not a reason to doubt the match.
**Trust the stable, hardware-fixed and long-unchanged parts of this
comparison (GIC addresses, overall save/switch/restore shape, VFP lazy
save) — don't assume exact struct layouts/handle representations match
without finding an older, contemporaneous package.**

Now that the base is identified, `scratch/r01an5093ej0170-rza1-swpkg/`'s
`tasks.c`/`queue.c`/`semphr.h`/etc. give real FreeRTOS symbol names and
struct layouts to match against — much faster than guessing from
scratch. Worth re-deriving `PTR_DAT_20005954`'s exact role (currently
read as a pointer *pair*, whereas stock `pxCurrentTCB` is a single
pointer — possibly Icom added a small before/after snapshot struct
around the `vTaskSwitchContext()` call) before renaming further kernel
globals, rather than assuming a 1:1 stock layout.

#### Retracted: RTOS not found by name via string search

An early whole-`body.bin` string search for `TOPPERS`/`ITRON`/`T-Kernel`/`TRON`/`eSOL` found zero hits (all
`Copyright`/`kernel` string hits were unrelated font-library false positives) — superseded once the direct
FreeRTOS source comparison above confirmed the RTOS identity. The one reusable finding from that search:
`"RENESAS RZ/A1 SD Driver Ver4.01"` at `0x201812e0`, the versioned SD-card driver behind the SD-card update
flow ([[firmware-update]]). Full search log and detail in the history file.

#### Open questions
1. ~~How SWI(0) actually selects which kernel operation to run~~ —
   resolved: it isn't a syscall-number dispatch at all, `SWI(0)` is
   FreeRTOS's yield/reschedule trap. The `itron_act_tsk`-named wrappers
   are Icom's own "elevate to privileged mode, call this FreeRTOS API
   function directly" trampolines, not per-syscall dispatch — rename
   candidates once individual wrapped APIs are identified.
2. ~~Whether the Renesas RZ/A1 BSP/FIT package reveals the bundled
   RTOS~~ — resolved, see above: FreeRTOS, confirmed by direct source
   comparison.
3. ~~No static task list recoverable~~ — **partially resolved, 23rd session**: a static list of task
   *activation call sites* (not TCBs) IS recoverable, via `itron_act_tsk`'s 11 direct call sites (see the
   "Living reference: full boot-time task catalog" section below) — this is a different, more useful list
   than the originally-envisioned TCB search, though the *TCBs themselves* remain runtime-populated as
   originally found (`0x203907c4` still blank/`0xff` in the static image).
4. New: confirm `PTR_DAT_20005954`'s exact role/layout against
   `pxCurrentTCB`'s real usage in `tasks.c` before renaming further
   kernel globals — see "RTOS identity" section above.
5. New: `itron_act_tsk` and siblings are misleadingly named now that
   ITRON isn't the right frame — worth renaming once each one's wrapped
   FreeRTOS API is identified by comparing call-site argument shapes
   against `task.h`/`queue.h`/`semphr.h` signatures.

*(Later sessions accumulated more open items than are listed here — `kernel_start`'s own mystery task,
`thunk_FUN_2007ea68`'s peripheral identity, the SCIF1 turnaround/service-mode triggers, etc. See the
"Session handoff" sections in the history file for the fuller, more current running list.)*


**Bottom line, as of the latest session that touched this catalog**: every task in the table has a real,
disassembly-confirmed body (no task still shows garbage/unexamined code). Exactly two identities remain
genuinely open — `kernel_start`'s own mystery task (`0x203907c4`, a thoroughly reconfirmed static-analysis
dead end: no writer anywhere in the compiled image, needs live JTAG) and `thunk_FUN_2007ea68`'s dynamically
activated task (mechanism fully traced; the peripheral it serves is not yet identified — confirmed **not**
USB, and now has a well-evidenced but not register-level-confirmed new hypothesis: a 2D/vector-graphics
rendering resource, see the table row above; a follow-up "external monitor" theory, prompted by a sibling
model — IC-7610 — reportedly having a DVI output via a separate sub-CPU, was tested and only partially
supported: the actual "connect" gate traced to a plain software resource-allocation check, not a hardware/
GPIO detect, so this is more likely the shared graphics middleware's generic resource-acquire terminology
running identically on every product that uses it, not evidence of an IC-7300-specific external connector;
see history for the full trace). **Correction (2026-08-30)**: this bottom line previously claimed the
triage was complete at this point — wrong. `rtty_decode_log_poll_task` (renamed from
`periodic_poll_task_20014384`) had been marked "confirmed" on body-shape alone, but its actual
sample/store call was never chased, and its still-generic name should have flagged it as an
oversight. It's now resolved too (see its table row above) — every task in the catalog genuinely
has a fully-characterized body now. **One more nuance, same day**: `first_task_entry` was looked at
again too, at the user's prompt — its "generic message-dispatch loop" description undersold real
depth underneath (genuine FreeRTOS/ITRON-shaped scheduler-internal bookkeeping, not an application
feature), but that depth doesn't resolve into a nameable *purpose* the way the other tasks did, and
along the way corrected a specific wrong claim from the 24th session (see its table row above). So
the honest final count: every task has a resolved, characterized body; all but three have a clean,
nameable real-world purpose; `kernel_start`'s own descriptor and `thunk_FUN_2007ea68`'s peripheral
identity remain genuine static-analysis dead ends needing live JTAG; `first_task_entry` is
genuinely kernel-internal machinery rather than an unresolved mystery — a different, third category,
not a loose end.

## 2026-12-31: file command table read again

The first reading of the table at `0x20336090` (above) had several commands wrong, because `vfs_open` (`0x200cb278`) really deletes and `vfs_read_record`/`vfs_write_record` handle file information,
not contents. Commands 0x02, 0x03 and 0x0c delete, 0x05 and 0x0e set attributes, 0x14 formats the card, 0x15 and 0x16 mount and unmount. The table in use is in `sdk/api/filesystem.md`.

## Moved from kernel-rtos.md, 2026-12-31 (outdated)

what that trampoline actually invokes remains genuinely unresolved (same standing "how does `SWI(0)` dispatch" open question below), and the old "`FUN_2002b29c` is reached through this mechanism" hypothesis is weaker now, not confirmed

Real progress on the actual decoder question came from a different angle instead: found `operating_mode_change_dispatch` (`0x2005807c`) and its per-mode "on enter this mode" function-pointer table (`0x2019ac0c`) — initially flagged as the best lead in the project, **retracted same day**: once the user applied the manual ARM/Thumb fix and the RTTY/CW-R-shared entry (`0x20056fd4`) actually decompiled, it turned out to be a single-line flag clear, not demod-arming code. The whole table is now confirmed to be lightweight UI/interlock bookkeeping (mostly no-ops), closing it as a lead. Two CPU-side approaches (file-write path, mode-change path) have now dead-ended on "who produces the decoded characters" — working theory is the DSP demodulates continuously and the boundary is DSP-internal, unreachable from `body.bin`. Full trace in `notes/kernel-rtos-history.md`'s "Tracing the RTTY decoder", "Following up on the bookmark-cleanup fixes", and "Picking the RTTY/SSTV thread back up" (+ same-day correction) sections

**What remains open**: the `itron_act_tsk` call site activating this task (descriptor `0x20361318`) — re-confirmed via a fresh literal-byte search as a genuine, permanent static-analysis dead end, the same "runtime-populated, needs live JTAG" signature as `kernel_start`'s own mystery task

- **This changes the injection-point picture**: the `0x2019b70c` 104-entry state table is itself very
  likely to have dead/unused state IDs the same way `sd_menu_dispatch_task`'s own case table did (not yet
  swept for one) — repurposing a dead *state* there, rather than a dead *case* here, would let a custom
  app's whole load-and-run sequence execute in **`main_idle_loop`'s own context**, which matters for CI-V
  emission (see the CI-V section above/below): the confirmed TX pump (`civ_tx_pump`, see below) also runs
  from `main_idle_loop`, so same-context execution avoids a real cross-task race the case-based approach
  would otherwise need a lock-and-retry loop to guard against. See `sdk/app-loader-design.md` for the
  updated concrete plan.

- `FUN_20188574` calls **`FUN_201876f0(heap_base, heap_size)`** — a genuine heap/pool initializer:
  places a single free-block header at `heap_base + heap_size - 4` and zeros two words there. Live literal
  values: `heap_base = 0x20416198` (`DAT_201885e0`), `heap_size = 0x9f88` (~40 KB, read from
  `*(u32*)0x20336054`). This specific pool is too small on its own to explain code being wiped as far out
  as `0x20500000`+ (see below), so it's evidence the region is genuine heap/kernel-object territory, not
  the complete mechanism — the rest of the picture needs either deeper tracing or live JTAG, not attempted
  further this session.

Open: the exact allocator responsible for the `0x20500000`-ish writes (this ~40 KB pool alone doesn't
explain it), and the true upper bound of the affected region (confirmed unsafe up to somewhere between
`0x20500000` and `0x20600000`, confirmed safe at `0x20600000`-`0x209f0000` in spot checks after one
specific boot sequence — not proven safe under heavier/longer-running activity).

- `FUN_2002aeac` is not a trivial always-0 stub — its return value is genuinely stored and branched
  on inside `cold_boot_hw_init`, and its sibling branch writes the same NVRAM offset `16000` slot
  `FUN_20024738` reads and dispatches on — a plausible (not proven) deliberately-disabled feature
  gate.

### Cold-boot sweep rows replaced 2026-12-31 (guesses that turned out wrong)

| Call | Status | Text |
|---|---|---|
| `rf_status_block_clear` (0x200b4800) | 🟡 shape known | Clears ~30 individually-selected fields (not a bulk memset) of the same struct `FUN_200b47f0` touches, spanning offsets up to `+0x306` — a real, moderately complex status/context struct reset. Subsystem not identified. |
| `ui_render_semaphore_create` / `ui_present_semaphore_create` (0x2007ede0) | 🟡 shape known | ITRON message-buffer-creation shape (`osSemaphoreCreate` (0x20186e98), no following `itron_act_tsk`). Address sits just before `ui_graphics_lifecycle_task`'s own entry point — plausibly that task's own resource setup (see plate comment at `0x2007ed9c`), not confirmed. |
| `FUN_2005f8ac`, `ssif_rx1_ring_reset` (0x2005fcb4), `ssif_txR_ring_reset` (0x2005f9b0), `ssif_rx0L_ring_reset` (0x2005fac4), `speech_state_init` (0x200609c0) | 🟡 shape known | Small per-field clears of what looks like one shared driver's state struct(s), all in the same code-address neighborhood as the next row. RTC suspected, not confirmed. |
| `ssif_audio_start` (0x200605fc) | 🟡 shape known, plate comment added | Disables IRQs, bit-bangs ~20 alternating clock/status-poll cycles against a small register pair (`FUN_20360b0c`/`FUN_20360b24`, this project's own generic single-bit helpers), re-enables IRQs. Strongest candidate: a software-bit-banged serial link to a simple external chip — the IC-7300's real-time clock is the leading hypothesis. Worth a dedicated follow-up session (resolve the live `DAT_` addresses, correlate with a real RTC read/set). |

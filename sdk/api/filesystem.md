# SD-card file I/O

Two layers exist: a real, general-purpose VFS, and a simpler internal RPC-style API several existing
tasks already use. Both are documented here; either could plausibly become an app-facing primitive.

All addresses below verified against the live Ghidra project (`body.bin`) 2026-08-30.

## ✅ The VFS layer

A real, proprietary VFS implementation — **confirmed NOT ChaN's FatFs** (see the correction below), an
OS-grade design with a block-device abstraction, a reference-counted buffer cache, and per-file-descriptor
open-count tracking. Dense cluster `0x200c8000`-`0x200cf000`, ~110 functions, still mostly unnamed.
Public API, all verified 2026-08-30:

| Function | Address | Role |
|---|---|---|
| `vfs_open_ex` | `0x200cac48` | open a file or folder |
| `vfs_remove` | `0x200cb278` | **delete** a file or empty folder |
| `vfs_stat` | `0x200cb5dc` | get file information (0x34-byte record: +0x10 attributes, +0x14 size) |
| `vfs_set_attributes` | `0x200cb72c` | set attributes and times from such a record |
| `vfs_close` | `0x200cb98c` | close — public entry point into the refcount bug below |
| `vfs_rename` | `0x200cb3d0` | rename |
| `vfs_read_dir_entry` | `0x200cbcf0` | directory listing |

**Corrected 2026-12-31: until then this table listed `0x200cb278` as "open". It deletes.** The delete jobs call it, it returns no handle, and the job that deletes a whole folder calls it on
every entry, clearing the read-only attribute and trying again if that fails. `0x200cb5dc` and `0x200cb72c` were listed as read and write, but handle the information record, not contents.
Nothing in this repo called any of the three. Use the file jobs below instead of these functions.

## ⚠️ Known-fragile area: unenforced reference-count underflow

**`fs_object_release_ref_UNSAFE_NEGATIVE`** (`0x200c7f10`, verified), reachable from `vfs_close` via
`fs_close_fd`, detects an over-release (refcount going negative) and logs it — but does **not** prevent the
cleanup path from running anyway, a genuine double-free/use-after-free shape confirmed at the decompiled-
code level (`notes/sd-card-filesystem-security.md`). The identical pattern exists in the block buffer-cache
layer (`fs_buffer_release_ref_UNSAFE_NEGATIVE`, `0x200c8854`, verified) but that side has a real structural
defense (clears the caller's own handle before touching the refcount) that the file-object side lacks.

**Not flagging this as something an app needs to specifically avoid** — no concrete trigger has been found
after real effort (double-close bugs, a duplicate-open-sharing-one-object path, and a DMA-lock-drop
concurrency race were all checked and found weaker than first hoped; see the full trace in
`notes/sd-card-filesystem-security.md`). Worth knowing about if an SDK-provided file-I/O wrapper is ever
built on top of this layer directly — a wrapper that guarantees balanced open/close pairs sidesteps the
whole question.

## ✅ The simpler alternative: `file_rpc_post_command` — now a proven, working app-facing primitive

**`file_rpc_post_command`** (`0x200bc048`, verified) — already used internally by several catalogued tasks
(`voice_recording_file_task`, `voice_tx_memory_stream_task`, `sdcard_file_rpc_dispatch_task`). Not meant to
be called directly with a hand-built message, though — `sdcard_file_rpc_dispatch_task`'s own retraction
comment already flagged a family of 26 tiny per-command wrapper functions (`0x200bc0fc`-`0x200bca08`) that
hide the raw RPC message-building entirely behind a plain C calling convention. **Confirmed and live-tested,
2026-09-25** (`sdk/examples/sd-card-app/`), by reading `firmware_update_main`'s own real, working file-read
code (it opens the SD-card update container this exact way) rather than guessing from `file_rpc_post_command`
cold:

| Wrapper | Address | Command ID | Signature | Role |
|---|---|---|---|---|
| — | `0x200bc5f4` | `0xf` | `(path, flags, &handle_out, scratch36)` | open |
| — | `0x200bc6a4` | `0x11` | `(handle, dest_buf, len, &actual_out)` | read |
| — | `0x200bc754` | `0x13` | `(handle, offset, 0, &actual_out)` | seek |
| — | `0x200bc64c` | `0x10` | `(handle, 0)` | close |
| — | `0x200bc2b4` | `6` | `(dir_path, &dir_handle_out, scratch36)` | open directory |
| — | `0x200bc3e4` | `9` | `(dir_handle, &dirent)` | read one directory entry |
| — | `0x200bc30c` | `7` | `(dir_handle)` | close directory |

**Directory listing** (added 2026-09-25 for `sdk/loader/`'s app picker, live-tested). The pattern
comes from the stock lookup `sd_path_folder_entry_find` (0x200221cc). Open `"C:\homebrew"` (no trailing backslash), then
repeatedly read into a 0x34-byte `dirent`:

- Set `+0x08` to a name buffer and `+0x0c` (u16) to its size (stock uses 0x14).
- Set `+0x2c` to the position cookie returned in `+0x30` by the previous read (0 to start).
- A read that fails ends the listing.

Output fields, observed live:

- `+0x0e` kind: **1 = regular file**. The stock folder browser treats 2 as a directory and
  skips `.`/`..`, and treats 3 as a long-name entry followed by the entry it names.
- `+0x10`: `st_mode`-style permissions (0x1b6 = 0666).
- `+0x14`: file size.

`sdk/include/hb/firmware.h` has `struct fw_dirent` and the three calls.

All four: call, then `FUN_200214b0(return_value, 0x46)` waits for the RPC to complete and returns 0 on
success — the exact pattern `firmware_update_main` uses for every one of its own file operations. `path` is
a plain null-terminated ASCII string (`"C:\IC-7300\..."` — confirmed against a real literal elsewhere in the
image). This closes the "is file I/O safe/simple enough for an app to call" open question — it is, and
`sdk/examples/sd-card-app/`'s loader hook calls these four directly to load and run a file from the SD card.

### All file jobs

The 27 handlers are in a table at `0x20336090`, and the function that posts each one is in the third column. Jobs marked † are tested live; the others are read
from the code (2026-12-31). **0x02, 0x03, 0x0c and 0x14 destroy data.**

| Job | What it does | Posted by |
|---|---|---|
| 0x01 | create folder | `0x200bc0fc` |
| 0x02 | **delete** empty folder | `0x200bc154` |
| 0x03 | **delete** folder with everything in it (not used by the stock firmware) | `0x200bc1ac` |
| 0x04, 0x0d | rename (not used by the stock firmware) | `0x200bc204`, `0x200bc544` |
| 0x05, 0x0e | set attributes and times | `0x200bc25c`, `0x200bc59c` |
| 0x06, 0x07, 0x09 | open, close, read folder † | see above |
| 0x08 | make a list of files for a screen, by kind of file | `0x200bc364` |
| 0x0a | change the current folder (likely) | `0x200bc43c` |
| 0x0b | create file | `0x200bc494` |
| 0x0c | **delete** file | `0x200bc4ec` |
| 0x0f, 0x10, 0x11, 0x13 | open, close, read, seek † | see above |
| 0x12 | write | `0x200bc6fc` |
| 0x14 | **format** the card | `0x200bc7ac` |
| 0x15, 0x16 | mount, unmount | `0x200bc804`, `0x200bc85c` |
| 0x17 | list of mounted volumes with total and free space | `0x200bc8b4` |
| 0x18 | card check: which FAT types fit (likely) | `0x200bc90c` |
| 0x19 | cut a file to a length (likely) | `0x200bc964` |
| 0x1a | not known; used when the RTTY log is written and by one job of the SD menu | `0x200bc9bc` |

## Correction on file identity (don't re-litigate)

An early hypothesis that this driver was ChaN's FatFs was **investigated and disproved**: `"GRP_FS: ..."`
debug strings reveal a reference-counted buffer cache and per-fd open-count tracking that FatFs simply
doesn't have. A feature-flag fingerprint check also found long filenames and exFAT both compiled out. See
`notes/sd-card-filesystem-security.md` for the full trace — treat the FatFs-matching angle as a closed,
negative result, not something to re-attempt.

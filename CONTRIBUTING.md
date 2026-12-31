# Reporting and contributing

**The most useful thing you can send is a short report from a real radio**, good or bad. The maintainer works mostly in the emulator, and several bugs could only be found on hardware.

- **Found a bug, or fixed one in your own project?** [Open an issue](https://github.com/jeskko/ic7300-homebrew/issues/new/choose). One line and a link to your commit is enough. You don't need a pull request, a clean patch or a finished diagnosis, and you'll be credited.
- **It works on your radio?** Please say so too, with the "Works on my radio" form. It shows what is safe to rely on.
- **Built something with the emulator, the loader or the SDK?** Open an issue or a discussion to have it listed in the README, wherever your code lives.
- **Questions and ideas:** [Discussions](https://github.com/jeskko/ic7300-homebrew/discussions).
- **Using an AI assistant?** Ask it to list what it changed under `sdk/`, `qemu-machine/` or `notes/`, and send that list. Read it before you post it.

## If you change the loader interface

`struct hb_loader_api` in `sdk/include/hb/abi.h` has been extended in different ways by different projects, so apps for one loader can crash on another. Please open an issue before you add a field. **Version numbers 5 and 6 are taken twice** and won't be used here; the next version will be 7. Background: [sdk/icap-comparison.md](sdk/icap-comparison.md).

## Pull requests

Small ones are easiest. Say what you tested in the emulator and what on a radio; they aren't the same. `sdk/loader/README.md` has the emulator tests.

## Never post

Icom's firmware (also not changed or built files that contain it), service manuals or schematics, or your radio's serial number.

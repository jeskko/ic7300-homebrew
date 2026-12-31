import os

if not hasattr(os, "add_dll_directory"):                # Windows only; the emulator calls it before loading its C parts
    os.add_dll_directory = lambda path: None

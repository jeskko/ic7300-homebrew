import os
import sys

args = sys.argv[2:]
if "-target" in args:
    i = args.index("-target")
    del args[i:i + 2]
shim = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
os.execvp("gcc", ["gcc", "-fPIC", "-w", "-fno-strict-aliasing", "-I", shim, "-include", "windows.h", *args, "-ldl"])

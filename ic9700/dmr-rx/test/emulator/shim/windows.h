/* the few calls the emulator's C parts make, on Linux */
#pragma once
#include <dlfcn.h>
#include <stdlib.h>
#include <stdio.h>
typedef void *HMODULE; typedef void *FARPROC;
#define __declspec(x) __attribute__((visibility("default")))
static inline HMODULE GetModuleHandleA(const char *n) { char p[512]; (void)n; const char *d = getenv("LIBUNICORN_PATH"); snprintf(p, sizeof p, "%s/libunicorn.so.2", d ? d : "."); return dlopen(p, RTLD_NOW | RTLD_NOLOAD); }
#define GetProcAddress(m, n) dlsym(m, n)

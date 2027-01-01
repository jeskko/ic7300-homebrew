#!/bin/bash
# stub.c -> a C array for the app:  stub/build.sh OUT.h [WORKDIR]
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd); tmp=$(mktemp -d); trap 'rm -rf "$tmp"' EXIT
arm-none-eabi-gcc -mcpu=cortex-m0 -mthumb -Os -Wall -Wextra -Werror -ffreestanding -nostdlib -fno-tree-loop-distribute-patterns -T "$here/stub.ld" "$here/stub.c" -lgcc -o "$tmp/stub.elf"
arm-none-eabi-objcopy -O binary "$tmp/stub.elf" "$tmp/stub.bin"
{ echo "/* made by stub/build.sh from stub.c: for 0x20000100 in the sub CPU */"; echo "static const unsigned char stub[] = {"; od -An -v -tu1 -w16 "$tmp/stub.bin" | sed 's/ *\([0-9]\+\)/\1,/g'; echo "};"; } >"$1"
if [ $# -gt 1 ]; then cp "$tmp/stub.elf" "$2/"; fi
echo "stub: $(stat -c %s "$tmp/stub.bin") bytes"

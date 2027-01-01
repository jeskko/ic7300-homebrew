ENTRY(start)
SECTIONS
{
    . = 0x20000100;
    .text : { KEEP(*(.start)) *(.text*) *(.rodata*) . = ALIGN(4); }
    .data : { *(.data*) }
    .bss (NOLOAD) : { *(.bss*) *(COMMON) }
    ASSERT(. <= 0x20000600, "too long")
    ASSERT(SIZEOF(.data) == 0, "no initialised data, please")
}

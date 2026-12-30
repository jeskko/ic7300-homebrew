-e hb_cmd_addr
MEMORY { HB: o = 0x11832600, l = 0x0a00 }
SECTIONS { .text > HB  .data > HB  .const > HB  .bss > HB  .far > HB  .fardata > HB }

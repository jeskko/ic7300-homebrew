-e hb_cmd_addr
MEMORY { HB: o = 0x11832600, l = 0x1a00 }
SECTIONS { .hbstat > 0x11832600  .text > HB  .data > HB  .const > HB  .bss > HB  .far > HB  .fardata > HB }

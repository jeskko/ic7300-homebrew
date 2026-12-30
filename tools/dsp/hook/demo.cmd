-e hb_start
MEMORY { HB: o = 0x11834000, l = 0xc000 }
SECTIONS { .text > HB  .data > HB  .const > HB  .bss > HB  .far > HB  .fardata > HB }

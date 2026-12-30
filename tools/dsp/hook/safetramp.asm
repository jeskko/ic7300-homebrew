; Replacements for two calls in init_all, saving every register around the C code (see tramp.asm for why).
        .global hb_fpga_entry, hb_fpga, hb_mcasp_entry, hb_mcasp
        .text
        .retain                                 ; nothing in this module refers to it: hook.py patches the calls
        .copy   "saveall.inc"
ENTRY   .macro  name,fn
        .align  32                              ; CALLP reaches multiples of 4 only
name:
        ADDK    .S2     -240,B15
        ALL     SV
        MVC     .S2     ILC,B0
        MVC     .S2     RILC,B1
        STDW    .D2T2   B1:B0,*+B15[27]
        CALLP   .S2     fn,B3
        LDDW    .D2T2   *+B15[27],B1:B0
        NOP     4
        MVC     .S2     B0,ILC
        MVC     .S2     B1,RILC
        NOP     3
        ALL     LV
        NOP     4
        B       .S2     B3
        ADDK    .S2     240,B15
        NOP     4
        .endm
        ENTRY   hb_fpga_entry,hb_fpga
        ENTRY   hb_mcasp_entry,hb_mcasp
        .end

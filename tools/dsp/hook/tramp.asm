; float hb_af_entry(float x) - call hb_af(x) with every register the C ABI lets it change saved around it.
; The stock firmware was compiled with whole-program register allocation: its callers keep values in registers that the
; C convention calls "caller-saved", whenever none of the functions the compiler knew about touches them.
        .global hb_af_entry, hb_af
        .text
        .copy   "saveall.inc"
hb_af_entry:
        ADDK    .S2     -240,B15                ; make room first: the link interrupt pushes below B15
        ALL     SV
        MVC     .S2     ILC,B0
        MVC     .S2     RILC,B1
        STDW    .D2T2   B1:B0,*+B15[27]
        CALLP   .S2     hb_af,B3
        STW     .D2T1   A4,*+B15[6]             ; the result replaces the saved A4 (dword 3 = word 6)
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
        .end

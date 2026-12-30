; float hb_af_entry(float x) - call hb_af(x) with every register the C ABI lets it change saved around it.
; The stock firmware was compiled with whole-program register allocation: its callers keep values in registers that the
; C convention calls "caller-saved", whenever none of the functions the compiler knew about touches them.
        .global hb_af_entry, hb_af
        .text
SV      .macro  hi,lo,n,p
        STDW    .D2:p:  hi:lo,*+B15[n]
        .endm
LV      .macro  hi,lo,n,p
        LDDW    .D2:p:  *+B15[n],hi:lo
        .endm
ALL     .macro  M
        M       A1,A0,1,T1
        M       A3,A2,2,T1
        M       A5,A4,3,T1
        M       A7,A6,4,T1
        M       A9,A8,5,T1
        M       A17,A16,6,T1
        M       A19,A18,7,T1
        M       A21,A20,8,T1
        M       A23,A22,9,T1
        M       A25,A24,10,T1
        M       A27,A26,11,T1
        M       A29,A28,12,T1
        M       A31,A30,13,T1
        M       B1,B0,14,T2
        M       B3,B2,15,T2
        M       B5,B4,16,T2
        M       B7,B6,17,T2
        M       B9,B8,18,T2
        M       B17,B16,19,T2
        M       B19,B18,20,T2
        M       B21,B20,21,T2
        M       B23,B22,22,T2
        M       B25,B24,23,T2
        M       B27,B26,24,T2
        M       B29,B28,25,T2
        M       B31,B30,26,T2
        .endm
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

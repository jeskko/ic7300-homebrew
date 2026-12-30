; ALL SV / ALL LV: every register the C ABI lets a function change, 208 bytes at B15+8 (dwords 1 to 26)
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

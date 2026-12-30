/* Addresses in the stock DSP Program 3.11 (image v1.42) that hook code uses */
stk_C6       = 0x11817bd8;   /* reply word 28 bits, class F */
stk_C6_stamp = 0x11817bdc;   /* increment to get C6 sent */
stk_af_func  = 0x11831be4;   /* float (*)(float): last stage of the SSB/CW and RTTY receive demodulators, once per 12 kHz sample */
stk_fpga_tag_valid = 0x11832149;
stk_fpga_configure = 0x11815df4;

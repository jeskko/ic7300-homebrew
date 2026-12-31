/* DMR voice frames to speech with mbelib (https://github.com/szechyjs/mbelib, ISC licence, not included).
   Build: gcc -O2 -w -I MBELIB -o mbe_voice mbe_voice.c MBELIB/*.c -lm */
#include <stdio.h>
#include <string.h>
#include "mbelib.h"
/* stdin: 96 bytes per frame = ambe_fr[4][24]; stdout: 160 shorts; stderr: errors */
int main(void){char fr[4][24],d[49],es[64];mbe_parms c,p,e;int er,er2,n=0,s=0;short o[160];mbe_initMbeParms(&c,&p,&e);
while(fread(fr,1,96,stdin)==96){er=er2=0;mbe_processAmbe3600x2450Frame(o,&er,&er2,es,fr,d,&c,&p,&e,3);fwrite(o,2,160,stdout);n++;s+=er2;}
fprintf(stderr,"%d frames, %d corrected bits\n",n,s);return 0;}

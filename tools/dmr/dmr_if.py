#!/usr/bin/env python3
"""Decodes DMR from the 12 kHz IF that an IC-9700 (or IC-7300) sends over USB: a proof that the radio's IF is good enough.

Radio: FM, FIL1, MENU > SET > Connectors > USB AF/IF Output > Output Select = IF (stock firmware). Then
    arecord -D hw:CARD=CODEC -f S16_LE -r 48000 -c 2 -d 20 if.wav        left = MAIN, right = SUB
    python3 tools/dmr/dmr_if.py if.wav [--voice PROGRAM --out NAME]      PROGRAM = mbe_voice.c, built; writes NAME_slotN.wav
Reads a repeater's or hotspot's (continuous) signal. No error correction outside the voice frames; encrypted calls are left alone.
"""
import argparse,subprocess
import numpy as np
from scipy.io import wavfile
from scipy import signal as S
from collections import Counter
ap=argparse.ArgumentParser(description=__doc__.split("\n")[0])
ap.add_argument("wav"); ap.add_argument("--channel",type=int,default=0,help="0 = left (MAIN), 1 = right (SUB)"); ap.add_argument("--voice"); ap.add_argument("--out",default="dmr")
A_=ap.parse_args()
fs,x=wavfile.read(A_.wav); assert fs==48000; y=x[:,A_.channel].astype(float); n=len(y)
z=y*np.exp(-2j*np.pi*12000*np.arange(n)/fs)
z=S.lfilter(S.firwin(129,7500,fs=fs),1,z)
d=np.angle(z[1:]*np.conj(z[:-1]))*fs/2/np.pi
a=.2;sps=10;t=np.arange(-60,61)/sps
def rrc(t):
    o=[]
    for u in t:
        if abs(u)<1e-9:o.append(1-a+4*a/np.pi)
        elif abs(abs(4*a*u)-1)<1e-9:o.append(a/np.sqrt(2)*((1+2/np.pi)*np.sin(np.pi/4/a)+(1-2/np.pi)*np.cos(np.pi/4/a)))
        else:o.append((np.sin(np.pi*u*(1-a))+4*a*u*np.cos(np.pi*u*(1+a)))/(np.pi*u*(1-(4*a*u)**2)))
    return np.array(o)
h=rrc(t);h/=h.sum(); f=S.lfilter(h,1,d)
D={'01':3,'00':1,'10':-1,'11':-3}
SY={'BSv':'755FD7DF75F7','BSd':'DFF57D75DF5D','MSv':'7F7D5DD57DFD','MSd':'D5D7F77FD757','DM1v':'5D577F7757FF','DM1d':'F7FDD5DDFD55','DM2v':'7DFFD5F55D5F','DM2d':'D7557F5FF7F5'}
def sym(hx): b=f'{int(hx,16):048b}'; return np.array([D[b[i:i+2]] for i in range(0,48,2)],float)
hits=[]
for k,v in SY.items():
    s=sym(v); up=np.zeros(231); up[::10]=s
    c=S.correlate(f,up,'valid'); m=S.correlate(f,(np.arange(231)%10==0).astype(float),'valid')/24; q=S.correlate(f**2,(np.arange(231)%10==0).astype(float),'valid')
    r=(c-m*s.sum())/np.sqrt(np.maximum((q-24*m*m)*(s@s-s.sum()**2/24),1)); 
    pk,_=S.find_peaks(r,height=.93,distance=200)
    for p in pk: hits.append((p,k,r[p]))
hits.sort(); keep=[]
for h_ in hits:
    if keep and h_[0]-keep[-1][0]<200:
        if h_[2]>keep[-1][2]: keep[-1]=h_
    else: keep.append(h_)
hits=keep
print('syncs',Counter(h[1] for h in hits),'spacing ms',Counter(round((b[0]-a_[0])/48/30)*30 for a_,b in zip(hits,hits[1:])).most_common(6))
if not hits: raise SystemExit('no DMR sync found')
res=[]
for p,k,r in hits:
    s=sym(SY[k]);v=f[p:p+231:10]; A=np.polyfit(s,v,1); res.append((A[1],A[0]*3,np.sqrt(np.mean((v-np.polyval(A,s))**2))/A[0]))
res=np.array(res);print('offset Hz %.0f, outer deviation %.0f Hz, symbol error rms %.3f (of 1; limit 1)'%tuple(np.median(res,0)))
from collections import defaultdict
rW=[0,1]*11+[0,2]*7
rX=[23,10,22,9,21,8,20,7,19,6,18,5,17,4,16,3,15,2,14,1,13,0,12,10,11,9,10,8,9,7,8,6,7,5,6,4]
rY=[0,2]*4+[0,3]*2+[1,3]*12
rZ=[5,3,4,2,3,1,2,0,1,13,0,12,22,11,21,10,20,9,19,8,18,7,17,6,16,5,15,4,14,3,13,2,12,1,11,0]
def bits(p,c):   # 12 CACH + 132 burst symbols; p = first sync symbol
    i=p-660+10*np.arange(144)
    if i[0]<0 or i[-1]>=len(f): return None
    v=(f[i]-c[0])/(c[1]/3); o=[]
    for s in v: o+= [0,1] if s>2 else [0,0] if s>0 else [1,0] if s>-2 else [1,1]
    return o
DT=['PI header','voice LC header','terminator','CSBK','MBC header','MBC cont','data header','rate 1/2','rate 3/4','idle','rate 1','?','?','?','?','?']
FL={0:'group call',3:'private call'}
st=Counter(); cc=Counter(); calls=[]; frames=defaultdict(list); val=lambda b:int(''.join(map(str,b)),2)
def tc(b): return b[4]+1
def voice(sl,b):
    u=b[24:]; v=u[:108]+u[156:]
    for k in range(3):
        fr=np.zeros((4,24),np.uint8); w=v[72*k:72*k+72]
        for j in range(36): fr[rW[j]][rX[j]]=w[2*j]; fr[rY[j]][rZ[j]]=w[2*j+1]
        frames[sl].append(fr.tobytes())
for p,k,c in ((h[0],h[1],c) for h,c in zip(hits,res)):
    b=bits(p,c)
    if b is None: continue
    sl=tc(b); u=b[24:]
    if k=='BSd':
        s=u[98:108]+u[156:166]; cc[val(s[:4])]+=1; dt=val(s[4:8]); st[(sl,DT[dt])]+=1
        if dt in(1,2):
            raw=u[:98]+u[166:]; de=[raw[a*181%196] for a in range(196)]
            i=de[4:12]+sum((de[q:q+11] for q in range(16,122,15)),[])
            calls.append((round(float(p)/48000,2),sl,DT[dt],FL.get(val(i[2:8]),val(i[2:8])),'encrypted' if i[17] else 'clear',val(i[24:48]),val(i[48:72])))
    elif k=='BSv':
        st[(sl,'voice superframe')]+=1
        for q in range(6):
            b2=bits(p+2880*q,c)
            if b2: voice(sl,b2)
print('colour code',cc.most_common(3)); [print(' slot',a[0],a[1],n) for a,n in sorted(st.items())]
last=None
for c in calls:
    if c[1:]!=last: print(c); last=c[1:]
for s,fr in frames.items():
    if not A_.voice or any(c[4]=='encrypted' and c[1]==s for c in calls): print('slot',s,len(fr),'voice frames'); continue
    r=subprocess.run([A_.voice],input=b''.join(fr),capture_output=True); a=np.frombuffer(r.stdout,'<i2'); print('slot',s,len(fr)*.02,'s',r.stderr.decode().strip(),'rms %.0f peak %d'%(a.std(),abs(a.astype(int)).max())); wavfile.write(f'{A_.out}_slot{s}.wav',8000,a)

"""RV64 integer compressed encodings expanded to equivalent base instructions.

No FP compressed instructions (F/D are not advertised by the Linux prototype).
The caller retains the original 16-bit instruction length and trap value.
"""
from .rv32 import sx

from functools import lru_cache

@lru_cache(maxsize=65536)
def expand(c):
    q=c&3;f=c>>13;r=(c>>7)&31;r2=(c>>2)&31
    p=8+((c>>7)&7);t=8+((c>>2)&7)
    imm=sx(((c>>12)&1)<<5|((c>>2)&31),6)
    def i(op,rd,rs,v,fun=0):return (v&4095)<<20|rs<<15|fun<<12|rd<<7|op
    def rr(op,rd,a,b,fun=0,f7=0):return f7<<25|b<<20|a<<15|fun<<12|rd<<7|op
    def st(a,b,v,fun):return ((v>>5)&127)<<25|b<<20|a<<15|fun<<12|(v&31)<<7|0x23
    def b(a,v,fun):return ((v>>12)&1)<<31|((v>>5)&63)<<25|a<<15|fun<<12|((v>>1)&15)<<8|((v>>11)&1)<<7|0x63
    def j(v):return ((v>>20)&1)<<31|((v>>1)&1023)<<21|((v>>11)&1)<<20|((v>>12)&255)<<12|0x6f
    if q==0:
        if f==0:
            n=((c>>7)&15)<<6|((c>>11)&3)<<4|((c>>5)&1)<<3|((c>>6)&1)<<2
            if n:return i(0x13,t,2,n)
        if f in (2,3,6,7):
            wide=f&1;fun=3 if wide else 2
            n=((c>>10)&7)<<3|(((c>>5)&3)<<6 if wide else ((c>>5)&1)<<6|((c>>6)&1)<<2)
            return i(3,t,p,n,fun) if f<4 else st(p,t,n,fun)
    elif q==1:
        if f==0:return i(0x13,r,r,imm)
        if f==1 and r:return i(0x1b,r,r,imm)
        if f==2:return i(0x13,r,0,imm)
        if f==3:
            if r==2:
                n=sx(((c>>12)&1)<<9|((c>>3)&3)<<7|((c>>5)&1)<<6|((c>>2)&1)<<5|((c>>6)&1)<<4,10)
                if n:return i(0x13,2,2,n)
            elif r!=0 and imm:return (imm&0xfffff)<<12|r<<7|0x37
        if f==4:
            k=(c>>10)&3;sh=((c>>12)&1)<<5|((c>>2)&31)
            if k in (0,1):return i(0x13,p,p,sh|(0x400 if k else 0),5)
            if k==2:return i(0x13,p,p,imm,7)
            k=(c>>5)&3
            if c&0x1000:
                if k<2:return rr(0x3b,p,p,t,0,32 if not k else 0)
            else:return rr(0x33,p,p,t,(0,4,6,7)[k],32 if not k else 0)
        if f==5:
            n=sx(((c>>12)&1)<<11|((c>>11)&1)<<4|((c>>9)&3)<<8|((c>>8)&1)<<10|((c>>7)&1)<<6|((c>>6)&1)<<7|((c>>3)&7)<<1|((c>>2)&1)<<5,12)
            return j(n)
        if f in (6,7):
            n=sx(((c>>12)&1)<<8|((c>>10)&3)<<3|((c>>5)&3)<<6|((c>>3)&3)<<1|((c>>2)&1)<<5,9)
            return b(p,n,f-6)
    elif q==2:
        if f==0:return i(0x13,r,r,imm&63,1)
        if f in (2,3) and r:
            n=(((c>>2)&7)<<6|((c>>5)&3)<<3|((c>>12)&1)<<5) if f==3 else (((c>>2)&3)<<6|((c>>4)&7)<<2|((c>>12)&1)<<5)
            return i(3,r,2,n,f)
        if f==4:
            if c&0x1000:
                if r2:return rr(0x33,r,r,r2)
                if r:return i(0x67,1,r,0)
                return 0x00100073
            if r2:return rr(0x33,r,0,r2)
            if r:return i(0x67,0,r,0)
        if f in (6,7):
            n=(((c>>7)&7)<<6|((c>>10)&7)<<3) if f==7 else (((c>>7)&3)<<6|((c>>9)&15)<<2)
            return st(2,r2,n,3 if f==7 else 2)
    raise ValueError("reserved or unsupported RV64C encoding")

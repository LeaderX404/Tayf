"""Native Linux A64 translation parity with the existing independent engine."""
import argparse
import hashlib
import random
import subprocess
import tempfile
from pathlib import Path
from burhan_devices import Cases, pair, ROOT, SEED_SHA256
from universal.a64_linux import Machine,Abort,Trap

MASK=(1<<64)-1
def generate():
    c=Cases("A64 Linux initial")
    groups=[]
    rng=random.Random(0x41464d)
    m=None
    def new(base):
        nonlocal m
        m=Machine(ram_base=base,ram_size=65536)
        c.add([0,*pair(base),65536],[5])
    def put(a,v):
        data=(v&MASK).to_bytes(8,"little");m.mem.load(a,data)
        c.add([1,*pair(a),*data],[1])
    def trans(va,w,x):
        s,t,r0,r1,el=m.sys["sctlr"],m.sys["tcr"],m.sys["ttbr0"],m.sys["ttbr1"],m.el
        try:want=[1,*pair(m.translate(va,w,x))]
        except Abort as e:want=[0,e.status,*pair(e.address),int(e.instruction),int(e.write)]
        except Trap:want=[0]
        c.add([2,*pair(s),*pair(t),*pair(r0),*pair(r1),el,*pair(va),int(w),int(x)],want)
    for base in (0x40000000,0x100004000):
        new(base)
        for va in (0,0xffffffffffffffff,base,0x100000000):
            trans(va,False,False)
        groups.append(c)
        c=Cases("A64 Linux random TCR")
        root=base
        for bits in (25,30,31,39,40,47,48):
            first=4-(bits-12+8)//9
            for upper in (False,True):
                c=Cases(f"A64 Linux base={base:x} bits={bits} upper={upper}")
                new(base);m.sys["sctlr"]=1
                va=((1<<64)-(1<<bits)) if upper else 0
                m.sys["tcr"]=(64-bits)|((64-bits)<<16)|(2<<30)
                m.sys["ttbr0"]=root;m.sys["ttbr1"]=root
                for stop in range(first,4):
                    # chain with optional hierarchical no-user/no-write/PXN/UXN
                    for hier in (0,1,2,4,8,15):
                        for j in range(first,stop):
                            idx=(va>>(39-9*j))&511
                            put(root+(j-first)*4096+idx*8,(root+(j-first+1)*4096)|3|(hier<<59))
                        leaf=root+(stop-first)*4096+((va>>(39-9*stop))&511)*8
                        shift=39-9*stop
                        pa=base+0x8000 if stop==3 else 0x80000000
                        pa=pa&~((1<<shift)-1)
                        for flags in (0,1,3,1<<10,(1<<10)|1,(1<<10)|3,0x443,0x483,0x4c3,0x400|1|(1<<53),0x400|1|(1<<54)):
                            # For intermediate levels table descriptors are also exercised.
                            put(leaf,pa|flags)
                            for el in (0,1):
                                m.el=el
                                for w,x in ((False,False),(True,False),(False,True)):
                                    trans(va+0x138,w,x)
                        # Replacing an already-cached leaf, including a changed root descriptor.
                        put(leaf,pa|0x401)
                        m.el=1;trans(va,False,False)
                        put(leaf,pa|0x481)
                        trans(va,True,False)
                for va_bad in (1<<bits,(1<<64)-(1<<bits)-1):
                    trans(va_bad,False,False)
                for setting in (1<<7,1<<23,1<<14,1<<30):
                    old=m.sys["tcr"];m.sys["tcr"]^=setting
                    trans(va,False,False);m.sys["tcr"]=old
                groups.append(c)
        c=Cases("A64 Linux random TCR")
        new(base);m.sys["sctlr"]=1
        for _ in range(200):
            m.sys["tcr"]=rng.getrandbits(64);m.el=rng.randrange(2)
            trans(rng.getrandbits(64),bool(rng.randrange(2)),False)
        groups.append(c)
        c=Cases("A64 Linux initial")
    return groups

def memory_cases():
    c=Cases("A64 Linux access and MMIO")
    base=0x40000000; m=Machine(ram_base=base,ram_size=65536,disk=bytes(4096))
    c.add([3,*pair(base),65536,4096],[9])
    def set_state():
        s,t,r0,r1,el=m.sys["sctlr"],m.sys["tcr"],m.sys["ttbr0"],m.sys["ttbr1"],m.el
        c.add([4,*pair(s),*pair(t),*pair(r0),*pair(r1),el],[1])
    def put(a,v):
        data=(v&MASK).to_bytes(8,"little");m.mem.load(a,data)
        c.add([1,*pair(a),*data],[1])
    def access(a,n,w=None,x=False):
        try:
            v=m.access(a,n,w,x)
            want=[1] if v is None else [1,*pair(v)]
        except Abort as e:want=[0,e.status,*pair(e.address),int(e.instruction),int(e.write)]
        except Trap:want=[0]
        c.add([5,*pair(a),n,int(w is not None),*pair(w or 0),int(x)],want)
    rng=random.Random(0x413634)
    for el in (1,0):
        m.el=el;set_state()
        for a in (0x09000000,0x09000018,0x09000fe0,0x10001000,0x10001004,0x10001100,
                  0x10002000,0x10002100,0x08000000,0x08000004,0x08010004,0x0801000c,0x20000000):
            for n in (1,2,4):access(a,n)
        for n in (1,2,4,8):
            for off in (0,1,4093,4095,65536-n):
                access(base+off,n,rng.getrandbits(n*8));access(base+off,n)
        access(base+3,4,None,True);access(base+65535,4,42)
    m.el=1;set_state()
    access(0x09000000,4,65);access(0x09000018,4)
    # Real upper and lower pages, finite RAM, cross-page denial before writes.
    for upper in (False,True):
        va=(1<<64)-(1<<39) if upper else 0
        m.sys["sctlr"]=1;m.sys["ttbr0"]=base+4096;m.sys["ttbr1"]=base+4096
        m.sys["tcr"]=25|(25<<16)|(2<<30)
        for level in range(1,3):
            put(base+level*4096+((va>>(39-9*level))&511)*8,(base+(level+1)*4096)|3)
        leaf=base+3*4096
        put(leaf,(base+0x8000)|0x403);put(leaf+8,(base+0x9000)|0x403)
        set_state()
        access(va+4093,8,0x123456789abcdef);access(va+4093,8)
        put(leaf+8,(base+0x9000)|0x483)
        access(va+4093,8,0xfedcba98);access(va+4093,8)
        m.sys["sctlr"]=0;set_state()
        access(base+0x8ffd,8)
    return c

def main():
    p=argparse.ArgumentParser();p.add_argument("--seed",type=Path,required=True);a=p.parse_args()
    seed=a.seed.resolve();assert hashlib.sha256(seed.read_bytes()).hexdigest()==SEED_SHA256
    with tempfile.TemporaryDirectory() as d:
        exe=Path(d)/"arm-linux-mmu"
        subprocess.run([seed,ROOT/"أصلي/اختبار-ترجمة-آرم-لينكس.برهان","-o",exe],check=True)
        total=sum(c.execute(exe) for c in generate())
        total+=memory_cases().execute(exe)
        print(f"TAYF_NATIVE_A64_LINUX_MMU={total}/{total} (component only)")
if __name__=="__main__":main()

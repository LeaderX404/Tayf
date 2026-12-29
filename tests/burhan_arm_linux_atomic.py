"""Native A64 memory operand and reservation differential tests."""
import argparse,hashlib,random,subprocess,tempfile
from pathlib import Path
from burhan_devices import ROOT,SEED_SHA256
from burhan_arm_linux_control import group

def main():
    p=argparse.ArgumentParser();p.add_argument("--seed",type=Path,required=True);a=p.parse_args()
    seed=a.seed.resolve();assert hashlib.sha256(seed.read_bytes()).hexdigest()==SEED_SHA256
    rng=random.Random(0x41544f4d)
    groups=[]
    for pair in (False,True):
        for size in ((2,3) if pair else range(4)):
            for address in (0x8000,0x8001,0x9000,0xfff8):
                for variant in ("success","clear","overlap","other","no-load","ordered"):
                    if pair and variant=="ordered":continue
                    c,m,reg,raw,state,step,mmio,read=group(f"{'pair' if pair else 'single'} {size} {address:x} {variant}")
                    state();raw("vbar",0x2000)
                    n=1<<size
                    width=n*(2 if pair else 1)
                    reg(5,address);reg(7,rng.getrandbits(64));reg(8,rng.getrandbits(64))
                    def write(addr,b):
                        if addr+len(b)<=65536:m.mem.load(addr,b);m.dma_write(addr,len(b));c.add([8,addr,*b],[1])
                    data=rng.randbytes(width);write(address,data)
                    kind=0x08200000 if pair else 0x08007c00
                    load=kind|(size<<30)|(1<<22)|(31<<16)|(5<<5)|7
                    store=kind|(size<<30)|(9<<16)|(5<<5)|7
                    if pair:load|=8<<10;store|=8<<10
                    if variant=="ordered":load|=1<<23|1<<15;store=(store&~(31<<16))|(31<<16)|1<<23|1<<15
                    if variant!="no-load":step(load,scalar=True)
                    if variant=="clear":step(0xd5033f5f,scalar=True)
                    if variant=="overlap":write(address+width-1,b"Z")
                    if variant=="other":write(0x7000,b"Z")
                    # Keep the instruction fetch at a known valid location after
                    # a fault while preserving the reservation and system state.
                    state(nzcv=m.nzcv,steps=m.steps)
                    reg(7,rng.getrandbits(64));reg(8,rng.getrandbits(64));step(store,scalar=True)
                    if address+width<=65536:c.add([9,address,width],m.mem.data[address:address+width])
                    groups.append(c)
    for size in (0,1,2):
        for mode in range(4):
            for load in (0,1):
                if size==1 and not load:continue
                c,m,reg,raw,state,step,mmio,read=group(f"LDP/STP {size} {mode} {load}")
                state();raw("vbar",0x2000);n=8 if size==2 else 4
                for address in (0x8000,0x8ffd,0xfffc):
                    state(steps=m.steps);reg(5,address);reg(7,rng.getrandbits(64));reg(8,rng.getrandbits(64))
                    b=rng.randbytes(2*n)
                    if address+2*n<=65536:m.mem.load(address,b);c.add([8,address,*b],[1])
                    w=0x28000000|(size<<30)|(mode<<23)|(load<<22)|(8<<10)|(5<<5)|7
                    step(w,scalar=True)
                    if address+2*n<=65536:c.add([9,address,2*n],m.mem.data[address:address+2*n])
                groups.append(c)
    for opt in (2,3,6,7,0):
        c,m,reg,raw,state,step,mmio,read=group(f"register offset {opt}")
        state();raw("vbar",0x2000)
        for size in range(4):
            state(steps=m.steps);reg(5,0x8000);reg(6,0xfffffffffffffff8 if opt in (3,6,7) else 2);reg(7,rng.getrandbits(64))
            for scale in (0,1):
                step(0x38200800|(size<<30)|(6<<16)|(opt<<13)|(scale<<12)|(5<<5)|7,scalar=True)
                step(0x38600800|(size<<30)|(6<<16)|(opt<<13)|(scale<<12)|(5<<5)|8,scalar=True)
        groups.append(c)
    for opc in range(4):
        c,m,reg,raw,state,step,mmio,read=group(f"literal load {opc}")
        state();data=rng.randbytes(8);m.mem.load(0x1100,data);c.add([8,0x1100,*data],[1])
        step(0x18000000|(opc<<30)|(64<<5)|7,scalar=True)
        groups.append(c)
    # Two distinct virtual addresses to the same physical reservation, with
    # an optional DMA mutation between exclusive load/store.
    for invalidate in (False,True):
        c,m,reg,raw,state,step,mmio,read=group(f"physical reservation via VA alias, DMA={invalidate}")
        def write(addr,b):
            m.mem.load(addr,b);m.dma_write(addr,len(b));c.add([8,addr,*b],[1])
        def pte(addr,v):write(addr,v.to_bytes(8,"little"))
        pte(0x1000,0x2003);pte(0x2000,0x3003)
        pte(0x3000+4*8,0xa403);pte(0x3000+5*8,0xa403);pte(0x3000+8*8,0x8403)
        write(0xa000,b"12345678")
        state(pc=0x8000);raw("ttbr0",0x1000);raw("tcr",25|(1<<23));raw("sctlr",1)
        reg(5,0x4000);step(0xc85f7ca7,scalar=True)
        if invalidate:write(0xa003,b"Z")
        reg(5,0x5000);reg(8,0x123456789abcdef0);step(0xc8097ca8,scalar=True)
        c.add([9,0xa000,8],m.mem.data[0xa000:0xa008])
        groups.append(c)
    with tempfile.TemporaryDirectory() as d:
        exe=Path(d)/"arm-atomic"
        subprocess.run([seed,ROOT/"أصلي/اختبار-تحكم-لينكس-آرم.برهان","-o",exe],check=True)
        total=sum(c.execute(exe) for c in groups)
    print(f"TAYF_NATIVE_A64_ATOMIC={total}/{total} state/memory comparisons across {len(groups)} sessions")
if __name__=="__main__":main()

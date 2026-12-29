"""Native ARM64 Linux integer decoder differential across all scalar ALU classes."""
import argparse,hashlib,random,subprocess,tempfile
from pathlib import Path
from burhan_devices import ROOT,SEED_SHA256
from burhan_arm_linux_control import group

def main():
    p=argparse.ArgumentParser();p.add_argument("--seed",type=Path,required=True);a=p.parse_args()
    seed=a.seed.resolve();assert hashlib.sha256(seed.read_bytes()).hexdigest()==SEED_SHA256
    rng=random.Random(0x414c5541)
    groups=[];edge=[0,1,0xffffffff,0x80000000,0x7fffffff,0xffffffffffffffff,0x8000000000000000,0x7fffffffffffffff]
    def value():return rng.choice(edge) if rng.randrange(2) else rng.getrandbits(64)
    for sf in (0,1):
        width=32+32*sf
        for name in ("adr","extend","shift-logical","logical-immediate","bitfield","extr","tb","ccmp","csel","madd","maddl","mulh","onesource","adc","twosource"):
            if not sf and name in ("maddl","mulh"):continue
            for batch in range(3):
                c,m,reg,raw,state,step,mmio,read=group(f"{name} W{width} batch {batch}")
                for i in range(12):
                    state(steps=m.steps,nzcv=rng.randrange(16))
                    for n in (3,4,5,6):reg(n,value())
                    common=(sf<<31)|(4<<16)|(3<<5)|5
                    if name=="adr":
                        im=rng.randrange(1<<21);w=(sf<<31)|0x10000000|((im&3)<<29)|(im>>2)<<5|5
                    elif name=="extend":
                        w=0x0b200000|common|(rng.randrange(4)<<29)|(rng.randrange(8)<<13)|(rng.randrange(5)<<10)
                    elif name=="shift-logical":
                        w=0x0a000000|common|(rng.randrange(4)<<29)|(rng.randrange(4)<<22)|(rng.randrange(2)<<21)|(rng.randrange(width)<<10)
                    elif name=="logical-immediate":
                        w=(sf<<31)|0x12000000|(rng.randrange(4)<<29)|(rng.randrange(sf+1)<<22)|(rng.randrange(64)<<16)|(rng.randrange(64)<<10)|(3<<5)|5
                    elif name=="bitfield":
                        w=(sf<<31)|0x13000000|(rng.randrange(4)<<29)|(sf<<22)|(rng.randrange(width)<<16)|(rng.randrange(width)<<10)|(3<<5)|5
                    elif name=="extr":
                        w=0x13800000|common|(sf<<22)|(rng.randrange(width)<<10)
                    elif name=="tb":
                        w=(sf<<31)|0x36000000|(rng.randrange(2)<<24)|(rng.randrange(32)<<19)|(rng.randrange(1<<14)<<5)|5
                    elif name=="ccmp":
                        w=(sf<<31)|0x3a400000|(rng.randrange(2)<<30)|(4<<16)|(rng.randrange(16)<<12)|(rng.randrange(2)<<11)|(3<<5)|rng.randrange(16)
                    elif name=="csel":
                        w=0x1a800000|common|(rng.randrange(2)<<30)|(rng.randrange(16)<<12)|(rng.randrange(2)<<10)
                    elif name=="madd":
                        w=0x1b000000|common|(rng.randrange(2)<<15)|(6<<10)
                    elif name=="maddl":
                        w=0x9b200000|common|(rng.randrange(2)<<23)|(rng.randrange(2)<<15)|(6<<10)
                    elif name=="mulh":
                        w=0x9b407c00|common|(rng.randrange(2)<<23)
                    elif name=="onesource":
                        w=0x5ac00000|(sf<<31)|(rng.randrange(8)<<10)|(3<<5)|5
                    elif name=="adc":
                        w=0x1a000000|common|(rng.randrange(4)<<29)
                    else:
                        w=0x1ac00000|common|(rng.choice([2,3,8,9,10,11,12])<<10)
                    step(w,scalar=True)
                groups.append(c)
    # Explicit edge cases, independent of the random draw.
    for sf in (0,1):
        c,m,reg,raw,state,step,mmio,read=group(f"integer extrema {sf}")
        for a,b in ((0,0),(1,0),((1<<(31+32*sf)),(1<<(32+32*sf))-1),((1<<(32+32*sf))-1,1)):
            for opc in (2,3,8,9,10,11):
                state(steps=m.steps,nzcv=15)
                reg(3,a);reg(4,b)
                step(0x1ac00000|(sf<<31)|(4<<16)|(opc<<10)|(3<<5)|5,scalar=True)
        groups.append(c)
        c,m,reg,raw,state,step,mmio,read=group(f"SP/ZR arithmetic {sf}")
        for w in (0x110007ff,0x310007ff,0x120003ff,0x720003ff,0x0b0003ff,0x2b0003ff):
            state(steps=m.steps);step(w|(sf<<31),scalar=True)
        groups.append(c)
    c,m,reg,raw,state,step,mmio,read=group("ADRP signed minimum and maximum")
    for im in (0x100000,0xfffff,0x1fffff,0):
        state(steps=m.steps);step(0x90000000|((im&3)<<29)|(im>>2)<<5|5,scalar=True)
    groups.append(c)
    with tempfile.TemporaryDirectory() as d:
        exe=Path(d)/"arm-alu"
        subprocess.run([seed,ROOT/"أصلي/اختبار-تحكم-لينكس-آرم.برهان","-o",exe],check=True)
        total=sum(c.execute(exe) for c in groups)
    print(f"TAYF_NATIVE_A64_ALU={total}/{total} state/operation comparisons across {len(groups)} sessions")
if __name__=="__main__":main()

"""IA32 GDT/TSS/IDT/IRET native differential, no full K1 claim."""
import argparse,hashlib,struct,subprocess,tempfile
from pathlib import Path
from burhan_oracle import SEED_SHA256
from burhan_devices import ROOT,Cases,pair
from test_x86_boot import image
from x86_pm_reference import Machine,PageFault,Trap,PE
from x86_boot_reference import Segment

def cases():
    c=Cases("IA32 privilege, TSS stacks, interrupt gate and IRET")
    def desc(a,base=0,lim=0xfffff,fl=12):
        return struct.pack("<Q",(lim&65535)|(base&0xffffff)<<16|a<<40|((lim>>16)&15)<<48|fl<<52|(base>>24)<<56)
    def gate(a,selector,target):
        return struct.pack("<Q",(target&65535)|selector<<16|a<<40|(target>>16)<<48)
    def new():
        b=image(b"\xfa\xf4");m=Machine(b);c.add([0,*b],[24])
        m.cr0=PE|16;c.add([3,5,m.cr0],[1])
        return m
    def put(m,a,b):m.ram[a:a+len(b)]=b;c.add([1,a,*b],[1])
    def peek(m,a,n):c.add([2,a,n],m.ram[a:a+n])
    def table(m,key,base,limit):
        setattr(m,{6:"gdtr",21:"idtr"}[key],(base,limit))
        c.add([4,key,base,limit],[1])
    def tss(m,a,limit):m.tr=Segment(a,limit);c.add([4,22,a,limit],[1])
    def reg(m,r,v):m.regs[r]=v;c.add([5,r,v],[1])
    def result(f):
        try:return f()
        except PageFault as e:return [0,1,e.address,e.error]
        except Trap:return [0,0]
    def ok(f):f();return [1]
    def check(m,sel,code,level,stack):
        def do():
            s=m.checked_segment(sel,code,level,stack)
            return [1,s.base,s.limit,s.wide,s.code]
        c.add([6,sel,code,level,stack],result(do))
    def load(m,r,s):c.add([7,r,s],result(lambda:ok(lambda:m.load_segment(r,s))))
    def cs(m,s,ip,l):c.add([8,s,ip,l],result(lambda:ok(lambda:m.set_cs(s,ip,l))))
    def flags(m,v):c.add([10,v],result(lambda:ok(lambda:m.set_flags(v))))
    def snap(m):
        r=[m.ip,m.cpl,m.flags(),len(m.ring3_entries),*m.regs,*m.selectors,
           *[v for s in m.segments for v in (s.base,s.limit,s.wide,s.code)]]
        if m.ring3_entries:r.extend(m.ring3_entries[-1])
        c.add([13],r)
    def irq(m,v,pc,s,error=-1):
        c.add([11,v,pc,s,error],result(lambda:ok(lambda:m.irq(v,pc,bool(s),None if error<0 else error))))
    def ret(m):c.add([12],result(lambda:ok(m.iret)))
    def board():
        m=new();table(m,6,0x3000,39);table(m,21,0x4000,2047)
        put(m,0x3008,b"".join(desc(a) for a in (0x9a,0x92,0xfa,0xf2)))
        tss(m,0x5000,103);put(m,0x5004,struct.pack("<IH",0x8000,16))
        return m
    m=board()
    # Exhaustive access-byte values at each privilege/type combination.
    for access in range(256):
        put(m,0x3008,desc(access,0xa21341,0x41235,12))
        for sel in (8,11,12):
            for level in (0,3):
                for code,stack in ((0,0),(0,1),(1,0)):
                    check(m,sel,code,level,stack)
    for fl in range(16):
        put(m,0x3008,desc(0x9a,0xabcdef01,0xabcde,fl));check(m,8,1,0,0)
    for v in (0,2,1,64,512,1024,0x647,0x100,0x3000,0x4000,0x20000,0xffffffff):
        flags(m,v);c.add([9],[m.flags()])
    # Ring 3 trap switches to the TSS stack, preserves the frame, and IRET restores.
    for v,access,software,error in ((128,0xee,1,-1),(14,0x8e,0,5),(128,0x8e,1,-1),
                                    (33,0x8f,0,-1),(33,0x0e,0,-1)):
        m=board();cs(m,27,0x1234,3);load(m,2,35);load(m,3,35);reg(m,4,0x9000)
        flags(m,0x643);put(m,0x4000+8*v,gate(access,8,0x6000));snap(m)
        irq(m,v,0x1238,software,error);snap(m);peek(m,0x7fe0,32)
        if m.cpl==0:
            if error>=0:
                c.add([14],[1,*pair(m.pop())])
            ret(m);snap(m)
    # Ring 0 interrupts use current stack and IRET returns without a switch.
    m=board();cs(m,8,0x7000,0);load(m,2,16);reg(m,4,0x8000);flags(m,0x202)
    put(m,0x4000+32*8,gate(0x8e,8,0x6000));irq(m,32,0x7004,0);snap(m)
    peek(m,0x7ff0,16);ret(m);snap(m)
    return c

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--seed",required=True,type=Path)
    seed=p.parse_args().seed.resolve(strict=True)
    assert hashlib.sha256(seed.read_bytes()).hexdigest()==SEED_SHA256
    with tempfile.TemporaryDirectory(prefix="tayf-ia32-priv-") as d:
        exe=Path(d)/"ia32";src=ROOT/"أصلي/اختبار-امتياز-إكس86.برهان"
        subprocess.run([seed,"--check",src],check=True,timeout=30)
        subprocess.run([seed,src,"-o",exe],check=True,timeout=30)
        n=cases().execute(exe)
        print(f"TAYF_BURHAN_IA32_PRIVILEGE={n}/{n} (component-only)")
if __name__=="__main__":main()

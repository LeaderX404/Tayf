"""Native IA-32 page permissions, precise memory, read-only BIOS EDD."""
import argparse,hashlib,random,struct,subprocess,tempfile
from pathlib import Path
from burhan_oracle import SEED_SHA256
from burhan_devices import ROOT,Cases,pair
from test_x86_boot import image
from x86_pm_reference import Machine,PageFault,Trap,PG,PE,WP

def cases():
    rng=random.Random(0x50414745)
    c=Cases("IA32 page walks, atomic data writes and EDD")
    def new(blob=None):
        blob=blob or image(b"\xfa\xf4")
        m=Machine(blob)
        c.add([0,*blob],[21])
        return m
    def init(m,k,v):
        setattr(m,{5:"cr0",14:"cpl",15:"cr2",16:"cr3",20:"carry"}[k],v)
        c.add([3,k,v],[1])
    def put(m,addr,blob):
        m.ram[addr:addr+len(blob)]=blob
        c.add([1,addr,*blob],[1])
    def pte(m,addr,v):put(m,addr,v.to_bytes(4,"little"))
    def peek(m,addr,n):c.add([2,addr,n],m.ram[addr:addr+n])
    def result(f):
        try:return f()
        except PageFault as e:return [0,1,e.address,e.error]
        except Trap:return [0,0]
    def translate(m,a,w=0,supervisor=0):
        c.add([4,a,w,supervisor],result(lambda:[1,m.translate(a,bool(w),bool(supervisor))]))
    def read(m,a,n,s=0):
        c.add([5,a,n,s],result(lambda:[1,*pair(m.mem_read(a,n,bool(s)))]))
    def write(m,a,n,v):
        def do():m.mem_write(a,n,v);return [1]
        c.add([6,a,n,*pair(v)],result(do))
    def snap(m):
        r=[len(m.user_writes),len(m.disk_reads),int(m.carry)]
        if m.user_writes:
            a,b,p,s,v=m.user_writes[-1];r.extend([a,b,p,s,*pair(v)])
        if m.disk_reads:r.extend(m.disk_reads[-1])
        c.add([7],r)
    def reg(m,r,v):m.regs[r]=v;c.add([8,r,v],[1])
    def board():
        m=new();init(m,5,PG|WP|PE|16);init(m,16,0x10000)
        pte(m,0x10004,0x11007)
        for i,f in enumerate((5,7,3,0)):pte(m,0x11000+4*i,0x12000+i*4096|f)
        return m
    # Actual page/permission fixture used by test_x86_pm.
    m=board();init(m,14,3)
    for a in (0x40000a,0x401000,0x402000,0x403000,0x401fff,0x404000):
        for w in (0,1):
            for s in (0,1):translate(m,a,w,s)
    write(m,0x401000,4,123);snap(m);peek(m,0x13000,4)
    write(m,0x401fff,2,0xabcd);peek(m,0x13fff,1)
    peek(m,0x10004,4);peek(m,0x11000,16)
    # All P/RW/US combinations at both levels, supervisor overrides and WP.
    m=board()
    for a in range(8):
        for b in range(8):
            for priv in (0,3):
                for wp in (0,1):
                    init(m,14,priv);init(m,5,PG|PE|16|wp*WP)
                    pte(m,0x10004,0x11000|a);pte(m,0x11000,0x12000|b)
                    for w in (0,1):
                        for s in (0,1):translate(m,0x400381,w,s)
                    peek(m,0x10004,4);peek(m,0x11000,4)
    # Physical range, no paging, large pages, invalid table pointers.
    m=new()
    for a in (-1,0,0xfffff,0x100000,0xffffffff,0x100000000):
        translate(m,a)
        for n in (1,2,4,8):
            read(m,a,n);write(m,a,n,rng.getrandbits(64))
    m=board()
    for d in (0x11087,0xfffff007,0):
        pte(m,0x10004,d);translate(m,0x400000)
    # Cross-page data reads/writes with valid pages, plus failure on second page.
    m=board();init(m,14,3)
    pte(m,0x11000,0x12007)
    for n in (1,2,4,8):
        for i in range(16):
            a=0x400ffc+i%8
            v=rng.getrandbits(64);write(m,a,n,v);read(m,a,n);snap(m)
    pte(m,0x11004,0x13005)
    write(m,0x400fff,8,0x123456789abcdef0);peek(m,0x12fff,1)
    # EDD: exact data from private guest disk, including the original regression.
    raw=image(b"\xfa\xf4")+bytes(range(256))*2+bytes([0x71])*512
    for count,off,seg,lba in ((1,0x8000,0,1),(2,0x8000,0,1),(1,0,0x900,2),
                               (0,0,0,0),(128,0,0,0),(1,0xff00,0,1),
                               (2,0,0xffff,1),(1,0,0,3),(1,0,0,1<<32)):
        m=new(raw);reg(m,0,0x4200);reg(m,6,0x700)
        put(m,0x700,struct.pack("<HHHHQ",16,count,off,seg,lba))
        def do():m.bios_edd();return [1]
        c.add([9],result(do));snap(m);c.add([10],m.regs)
        target=seg*16+off
        if m.disk_reads:
            for x in (0,255,count*512-16):peek(m,target+x,16)
    m=new(raw);reg(m,0,0x4100);c.add([9],[0,0])
    return c

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--seed",required=True,type=Path)
    seed=p.parse_args().seed.resolve(strict=True)
    assert hashlib.sha256(seed.read_bytes()).hexdigest()==SEED_SHA256
    with tempfile.TemporaryDirectory(prefix="tayf-ia32-") as d:
        exe=Path(d)/"ia32";src=ROOT/"أصلي/اختبار-صفحات-إكس86.برهان"
        subprocess.run([seed,"--check",src],check=True,timeout=30)
        subprocess.run([seed,src,"-o",exe],check=True,timeout=30)
        n=cases().execute(exe)
        print(f"TAYF_BURHAN_IA32_PAGES_EDD={n}/{n} (component-only)")
if __name__=="__main__":main()

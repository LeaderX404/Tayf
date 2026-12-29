"""Differential A64 EL1/EL0 stage-1, exceptions, physical and virtual access."""
import argparse
import hashlib
import random
import subprocess
import tempfile
from pathlib import Path
from burhan_devices import Cases, ROOT, pair
from burhan_oracle import SEED_SHA256
from universal.a64_system import Machine,Abort,SYS,TCR
from universal.rv32 import Trap
from universal.fabric import Fabric,Aperture,Window
from test_system_isas import code

def cases():
    c=Cases("A64 EL1/EL0 state, page walk, exception, RAM and Fabric")
    rng=random.Random(0x41363453)
    names=list(SYS.values())
    def new(words=(),base=0x1000):
        blob=code(*words)
        m=Machine(blob,base)
        c.add([0,base,*blob],[13])
        return m
    def snap(m):
        exc=[]
        if m.exceptions:
            el,pc,esr,far=m.exceptions[-1]
            exc=[el,*pair(pc),esr,int(far is not None),*(pair(far) if far is not None else [])]
        c.add([7],[*pair(m.pc),m.el,m.steps,*pair(m.sp),*pair(m.sp_el1),len(m.exceptions),
                  *[v for x in m.x for v in pair(x)],*[v for x in m.sys.values() for v in pair(x)],*exc])
    def reg(m,n,v):
        if n==31:m.sp=v
        else:m.x[n]=v
        c.add([1,n,*pair(v)],[1])
    def sys(m,name,v):
        m.sys[name]=v
        c.add([2,names.index(name),*pair(v)],[1])
    def el(m,v):
        m.el=v;c.add([3,v],[1])
    def pc(m,v):
        m.pc=v;c.add([4,3,*pair(v)],[1])
    def wr(m,addr,data):
        m.ram[addr:addr+len(data)]=data
        c.add([8,addr,*data],[1])
    def rd(m,addr,size):
        c.add([9,addr,size],list(m.ram[addr:addr+size]))
    def outcome(f,access=False,write=False):
        try:
            val=f()
            return [1] if val is None else [1,*pair(val)]
        except Abort as e:
            return [0,e.status,*pair(e.address),int(e.instruction),int(e.write)]
        except Trap:
            return [0]
    def execute(m,w):
        c.add([5,w],outcome(lambda:m.system_instruction(w)))
        snap(m)
    def step(m):
        c.add([6],outcome(m.step));snap(m)
    def access(m,a,n,v=None,fetch=False):
        c.add([12,*pair(a),n,int(v is not None),*pair(v or 0),int(fetch)],
              outcome(lambda:m.access(a,n,v,fetch)))
    def translate(m,a,write=False,fetch=False):
        c.add([13,*pair(a),int(write),int(fetch)],outcome(lambda:m.translate(a,write,fetch)))
    def board():
        m=new()
        for k,v in (("ttbr0",0x3000),("tcr",TCR),("sctlr",1),("vbar",0x2000)):sys(m,k,v)
        for addr,val in ((0x3000,0x4003),(0x4000,0x5003),(0x5000,0x6003),(0x5010,0x7003),
                         (0x6008,0x1003|1024),(0x6008+8,0x2003|1024),
                         (0x7000,0x8003|1024|64|128),(0x7008,0x9003|1024|64|(1<<54)),
                         (0x7010,0xA003|1024)):
            wr(m,addr,val.to_bytes(8,"little"))
        return m
    m=board();sys(m,"sctlr",0)
    wr(m,0x1000,code(0xD5182040,0xD5182001,0xD518C002,0xD5184023,0xD5184004,0xD69F03E0))
    wr(m,0x8000,code(0xD4000001,0xD2800548));wr(m,0x2400,code(0xD5385205,0xD69F03E0))
    for n,v in enumerate((TCR,0x3000,0x2000,0x400000,1)):reg(m,n,v)
    # The first fixture intentionally exercises real MSR/MRS/ERET/SVC; use
    # exact existing U5 words rather than infer instruction side effects.
    # Set SCTLR using correct original stream: x0=TCR, x1=TTBR0, x2=VBAR,
    # x3=ELR and x4=SCTLR.M. The fifth word is MSR SCTLR_EL1,x4.
    wr(m,0x1010,code(0xD5181004))
    for _ in range(10):step(m)
    m=board();el(m,0);pc(m,0x400000);reg(m,1,0x402000)
    wr(m,0x8000,code(0xF9400020));step(m)
    for level in (0,1):
        el(m,level)
        for a in (0x1000,0x400000,0x401000,0x402000,0x400fff,0x1000000000000,
                  0xffffffffffffffff):
            for write,fetch in ((False,False),(True,False),(False,True)):
                translate(m,a,write,fetch)
        for a in (0x400000,0x400fff,0x401000,0x402000):
            for n in (1,2,4,8):access(m,a,n);access(m,a,n,0x0123456789abcdef)
    # Page descriptor flag permutations, no mutation on denied accesses.
    m=board()
    for flags in (0,1,3,3|1024,3|1024|64,3|1024|128,3|1024|192,
                  3|1024|64|1<<53,3|1024|64|1<<54):
        wr(m,0x7000,(0x8000|flags).to_bytes(8,"little"))
        for priv in (0,1):
            el(m,priv)
            for write,fetch in ((False,False),(True,False),(False,True)):
                translate(m,0x400000,write,fetch)
        rd(m,0x7000,8)
    # Physical RAM, unaligned data, denied fetch and aperture.
    m=new()
    wr(m,0x100,b"\xff\x00\x80\x12\x34\x56\x78\xff")
    for addr in (0x100,0x101,0x103,0xfffff,0x100000,1<<32):
        for n in (1,2,4,8):
            access(m,addr,n);access(m,addr,n,0xfedcba9876543210)
    access(m,0x101,4,fetch=True);rd(m,0x100,16)
    m.aperture=Aperture(Fabric(4096,{"guest":(Window(0,2048,True,True),Window(2048,2048,True,False))}),"guest")
    c.add([10,m.aperture.base],[1])
    for off in (0,1,2040,2048,4090,4096):
        access(m,m.aperture.base+off,8,0x0123456789abcdef)
        access(m,m.aperture.base+off,8)
    c.add([11,0,16],list(m.aperture.fabric.read("guest",0,16)))
    # System register writes/reads across legal/illegal modes and values.
    m=new()
    for level in (0,1):
        for key,name in SYS.items():
            for v in (0,1,TCR,0x800,0x1000,0xffffffffffffffff):
                el(m,level);reg(m,0,v);execute(m,key);execute(m,(key|0x200000)|1)
        el(m,level);execute(m,0xD503201F);execute(m,0xD5033FDF);execute(m,0xD5033F9F)
        execute(m,0xD4000021);execute(m,0xD69F03E0)
    # Real unsigned immediate LDR/STR encodings and scalar fallback.
    m=new()
    for size in range(4):
        for _ in range(10):
            reg(m,1,rng.randrange(0x100,0x1000));reg(m,0,rng.getrandbits(64))
            imm=rng.randrange(10)
            execute(m,0x39000000|size<<30|imm<<10|1<<5)
            execute(m,0x39400000|size<<30|imm<<10|1<<5|2)
    return c

def elf_gate(exe):
    from elf64_reference import Process
    from test_u5 import elf,movz,words
    rng=random.Random(0x41363445)
    n=0
    def run(blob):
        nonlocal n
        try:
            expected=Process(blob).run()
            if int.from_bytes(blob[18:20],"little")!=183:expected=None
        except (Trap,Abort):
            expected=None
        native=subprocess.run([exe],input=blob.hex()+"\n",capture_output=True,text=True,timeout=30)
        if expected is None:
            assert native.returncode!=0 and not native.stdout,(n,native)
        else:
            lines=native.stdout.splitlines()
            assert native.returncode==0 and len(lines)==2,(n,native,expected)
            assert (int(lines[0]),bytes.fromhex(lines[1]))==expected,(n,native,expected)
        n+=1
    svc=0xd4000001
    exit_=(movz(0,7),movz(8,93),svc)
    write=(movz(0,1),movz(2,8),movz(8,64),svc)
    # U5 program, every arithmetic result returned through the guest stack.
    original=elf(183,words(movz(0,1),movz(1,0x2000),movz(2,3),movz(8,64),svc,*exit_))
    run(original)
    for op in (0x8b040065,0xcb040065,0x8a040065,0xaa040065,0xca040065):
        for _ in range(16):
            run(elf(183,words(movz(3,rng.randrange(65536)),movz(4,rng.randrange(65536)),
                              op,0xf90003e5,0x910003e1,*write,*exit_)))
    # Different load/store sizes and zeroed BSS.
    for size in range(4):
        a=0x390003e5|(size<<30);b=0x394003e6|(size<<30)
        run(elf(183,words(movz(5,0x8123),a,b,0xf90003e6,0x910003e1,*write,*exit_)))
    run(elf(183,words(movz(0,1),movz(1,0x2003),movz(2,13),movz(8,64),svc,*exit_)))
    for w in (0,0xd4000021,svc,0x14000000,0xf9400020,0xf9000020,0xd5181000):
        run(elf(183,words(w,*exit_)))
    for target,fd in ((0,1),(0x1000,2),(0x2000,0),(0x200f,1)):
        run(elf(183,words(movz(0,fd),movz(1,target),movz(2,2),movz(8,64),svc,*exit_)))
    run(elf(183,words(movz(1,0x1000),0xf9000020,*exit_)))
    for off,val in ((0,0),(4,1),(16,3),(68,7),(124,7),(54,0),(56,0),(48,1)):
        bad=bytearray(original);bad[off]=val;run(bytes(bad))
    run(original[:63]);run(elf(243,words(0x73)))
    for invalid in ("","0","gg","00AA"):
        r=subprocess.run([exe],input=invalid+"\n",capture_output=True,text=True,timeout=30)
        assert r.returncode!=0 and not r.stdout,(invalid,r)
        n+=1
    print(f"TAYF_BURHAN_A64_ELF={n}/{n} (native execution and rejection)")

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--seed",required=True,type=Path)
    seed=p.parse_args().seed.resolve(strict=True)
    if hashlib.sha256(seed.read_bytes()).hexdigest()!=SEED_SHA256:raise SystemExit("unpinned compiler")
    with tempfile.TemporaryDirectory(prefix="tayf-a64-system-") as d:
        exe=Path(d)/"a64"
        src=ROOT/"أصلي/اختبار-نظام-آرم.برهان"
        subprocess.run([seed,"--check",src],check=True,timeout=30)
        subprocess.run([seed,src,"-o",exe],check=True,timeout=30)
        n=cases().execute(exe)
        print(f"TAYF_BURHAN_A64_SYSTEM={n}/{n} (EL0/EL1, not Linux)")
        runner=Path(d)/"a64-elf"
        subprocess.run([seed,ROOT/"أصلي/تشغيل-آرم64.برهان","-o",runner],check=True,timeout=30)
        elf_gate(runner)
if __name__=="__main__":main()

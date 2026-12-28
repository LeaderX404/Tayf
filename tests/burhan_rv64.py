"""RV64IM base machine differential acceptance: state, traps, RAM, timer, aperture."""
import argparse
import hashlib
import random
import subprocess
import tempfile
from pathlib import Path

from burhan_devices import Cases, ROOT, pair
from burhan_oracle import SEED_SHA256
from universal.elf64 import Process
from universal.rv32 import Trap
from test_u5 import elf as elf64
from universal.rv64 import Machine, Fault, MSTATUS, MIE, MTVEC, MEPC, MCAUSE, MTVAL, MTIME, MTIMECMP
from universal.rv64_supervisor import Machine as Supervisor, SATP, STVEC, SEPC, MEDELEG
from universal.rvc import expand
from universal.fabric import Aperture,Fabric,Window
from rv32_fixtures import i,r,s,u,b,j,li
from test_system_isas import csr,code

MASK=(1<<64)-1
def cases():
    c=Cases("RV64IM M/S/U state, traps, RAM, timer, aperture and mixed fetch")
    rng=random.Random(0x52563634)
    def new(w=(),base=0x1000,supervisor=False):
        blob=code(*w)
        m=(Supervisor if supervisor else Machine)(blob,base)
        c.add([12 if supervisor else 0,base,*blob],[15])
        return m
    def snap(m):
        trace=[]
        if m.traps:
            mode,pc,cause,val=m.traps[-1]
            trace=[mode,*pair(pc),*pair(cause),*pair(val)]
        c.add([7],[*pair(m.pc),m.mode,m.steps,*pair(m.mtime),*pair(m.mtimecmp),len(m.traps),
                   *[v for x in m.regs for v in pair(x)],*[v for x in m.csrs.values() for v in pair(x)],*trace])
    def reg(m,n,v):
        m.regs[n]=v
        c.add([1,n,*pair(v)],[1])
    def setcsr(m,n,v):
        m.csrs[n]=v
        c.add([2,n,*pair(v)],[1])
    def priv(m,v):
        m.mode=v
        c.add([3,3,v],[1])
    def setpair(m,key,val):
        setattr(m, {1:"pc",5:"mtime",6:"mtimecmp"}[key],val)
        c.add([4,key,*pair(val)],[1])
    def exec_(m,w):
        m.word=w
        try:
            m.execute(w)
            expected=[1]
        except Fault as e:
            expected=[0,e.cause,*pair(e.value)]
        c.add([5,w],expected)
        snap(m)
    def step(m):
        m.step()
        c.add([6],[1])
        snap(m)
    def wr(m,addr,data):
        m.ram[addr:addr+len(data)]=data
        c.add([8,*pair(addr),*data],[1])
    def rd(m,addr,size):
        c.add([9,*pair(addr),size],list(m.ram[addr:addr+size]))
    # Actual existing architectural fixture, with real MRET and trap handler.
    m=new((u(5,0x1000),i(5,5,0x100),csr(MTVEC,5),i(5,5,0x100),csr(MEPC,5),0x30200073))
    wr(m,0x1100,code(csr(MCAUSE,rd=6,f=2),csr(MEPC,rd=7,f=2),i(7,7,4),csr(MEPC,7),0x30200073))
    wr(m,0x1200,code(0x73,i(8,0,42)))
    for _ in range(13):step(m)
    m=new((csr(MSTATUS,rd=5,f=2),))
    setcsr(m,MTVEC,0x1100);priv(m,0);step(m)
    setcsr(m,MIE,128);setcsr(m,MSTATUS,8);setpair(m,6,m.mtime);step(m)
    setpair(m,5,MASK);step(m)
    # Random/systematic RV64M and W arithmetic, full register state.
    pairs=[(0,0),(MASK,0),(MASK,MASK),(1<<63,MASK),(1<<63,1),
           (0x80000000,0xffffffff),(0x80000001,3),(0xffffffffffffffff,0xfffffffffffffffe),
           (0x0123456789abcdef,0xfedcba9876543210)]
    pairs += [(rng.getrandbits(64),rng.getrandbits(64)) for _ in range(20)]
    m=new()
    for narrow in (False,True):
        for f in range(8):
            for a,z in pairs:
                reg(m,5,a);reg(m,6,z)
                exec_(m,r(7,5,6,f,1) + (8 if narrow else 0))
    for _ in range(250):
        reg(m,5,rng.getrandbits(64));reg(m,6,rng.getrandbits(64))
        f=rng.randrange(8)
        if rng.randrange(2):
            exec_(m,r(7,5,6,f,rng.choice((0,32,4)))+rng.choice((0,8)))
        else:
            exec_(m,i(7,5,rng.randrange(-2048,2048),f,op=rng.choice((19,27))))
    # Explicit shift widths including bit 63, negatives, and reserved encodings.
    for op in (19,27):
        for count in (0,1,31,32,63):
            for f,extra in ((1,0),(5,0),(5,1024)):
                reg(m,5,0x8000000080000001)
                exec_(m,i(7,5,count+extra,f,op))
    # Branch PC wrap and alignment, LUI/AUIPC + JALR.
    for pc in (0,0xfffffffc,MASK-3,0xffff800000000000):
        setpair(m,1,pc)
        for a,z in pairs[:9]:
            reg(m,5,a);reg(m,6,z)
            for f in (0,1,2,3,4,5,6,7):
                exec_(m,b(5,6,8,f));exec_(m,b(5,6,-2,f))
        exec_(m,j(1,-8));exec_(m,u(8,0x80000000));exec_(m,u(8,0x80000000,0x17))
        reg(m,5,MASK);exec_(m,i(5,5,1,0,0x67))
    # RAM widths, sign extension, alignment, out-of-range; RAM writes checked.
    m=new()
    wr(m,0x100,b"\xff\x80\xff\x80\x01\x23\x45\xff")
    reg(m,5,0x100);reg(m,6,0xfedcba9876543210)
    for f in range(8):
        for off in (0,1,2,4,8):
            exec_(m,i(7,5,off,f,3))
    for f in range(8):
        for off in (0,1,4,8):
            exec_(m,s(5,6,off,f));rd(m,0x100,16)
    for addr in (MASK,0x100000,0xffffffff,0x100000000,MTIME,MTIMECMP):
        reg(m,5,addr)
        exec_(m,i(7,5,0,3,3));exec_(m,s(5,6,0,3));exec_(m,i(7,5,0,3,3))
    # CSR permissions and invalid state changes.
    for mode in (0,3):
        priv(m,mode)
        for csrno in (768,772,773,832,833,834,835,836,0x301):
            for f in (1,2,3,5,6,7):
                for value in (0,128,6280,MASK):
                    reg(m,5,value)
                    exec_(m,csr(csrno,5,6,f))
        exec_(m,0x73);exec_(m,0x00100073);exec_(m,0)
    # Aperture with a writable and a readonly window.
    m=new()
    m.aperture=Aperture(Fabric(4096,{"guest":(Window(0,2048,True,True),Window(2048,2048,True,False))}),"guest")
    c.add([10,m.aperture.base],[1])
    reg(m,6,0xabcdef0123456789)
    for off in (0,1,8,2040,2048,4092,4096):
        reg(m,5,m.aperture.base+off);exec_(m,s(5,6,0,3));exec_(m,i(7,5,0,3,3))
    c.add([11,0,16],list(m.aperture.fabric.read("guest",0,16)))
    # S-mode/Sv39 integration: existing U5 program with real MRET/SRET,
    # access faults and synchronous exception delegation.
    m=new((0x30200073,),supervisor=True)
    for addr,val in ((0x3000,4<<10|1),(0x4000,5<<10|1),(0x5008,1<<10|0xb),
                     (0x5010,2<<10|0x1b),(0x5030,6<<10|0x17)):
        wr(m,addr,val.to_bytes(8,"little"))
    wr(m,0x1100,code(0x10200073))
    wr(m,0x2000,code(i(7,0,42),0x73))
    for no,v in ((MSTATUS,1<<11),(MEPC,0x1100),(SATP,8<<60|3),
                 (SEPC,0x2000),(STVEC,0x1180),(MEDELEG,1<<8)):
        setcsr(m,no,v)
    for _ in range(3):step(m)
    def memop(m,addr,size,v=None,fetch=False):
        try:
            result=m.memory(addr,size,v,fetch)
            expected=[1] if v is not None else [1,*pair(result)]
        except Fault as e:expected=[0,e.cause,*pair(e.value)]
        c.add([13,*pair(addr),size,int(v is not None),*pair(v or 0),int(fetch)],expected)
    memop(m,0x6000,4,55);memop(m,0x6000,4);rd(m,0x5030,8)
    memop(m,0x2000,4,1);memop(m,0x1000,4,fetch=True)
    step(m);memop(m,0x6000,4)
    # SSTATUS aliases and SATP/MEDELEG policy.
    for mode in (0,1,3):
        priv(m,mode)
        for n in (256,261,320,321,322,323,384,770,768,772,836):
            for f in (1,2,3,5,6,7):
                for v in (0,1<<18,1<<19,8<<60|3,9<<60|3,MASK):
                    reg(m,5,v)
                    exec_(m,csr(n,5,6,f))
        exec_(m,0x12000073);exec_(m,0x10200073);exec_(m,0x73)
    # Mixed C and regular instruction at a 2-byte (not 4-byte) alignment.
    m=new()
    m.instruction_alignment=2
    c.add([3,14,2],[1])
    setpair(m,1,4094)
    wr(m,4094,b"\x85\x02"+code(i(6,5,4)))
    for length,w in ((2,expand(0x0285)),(4,i(6,5,4))):
        # Reference base decode plus original instruction length; separate
        # legacy Linux test uses these same real bytes (test_native).
        m.instruction_length=length
        m.execute(w);m.steps+=1;m.mtime+=1
        c.add([6],[1]);snap(m)
    return c

def elf_gate(exe):
    rng=random.Random(0x454c4636)
    n=0
    def run(words,arch=243,mutate=False):
        nonlocal n
        blob=elf64(arch,code(*words))
        if mutate:
            blob=bytearray(blob);blob[68]=7;blob=bytes(blob)
        try:
            expected=Process(blob).run()
        except Trap:
            expected=None
        if arch!=243:expected=None
        native=subprocess.run([exe],input=blob.hex()+"\n",capture_output=True,
                              text=True,timeout=30)
        if expected is None:
            assert native.returncode!=0,(n,native)
        else:
            lines=native.stdout.splitlines()
            assert native.returncode==0 and len(lines)==2,(n,native,expected)
            assert (int(lines[0]),bytes.fromhex(lines[1]))==expected,(n,native,expected)
        n+=1
    # U5's actual RV64 user executable.
    run((i(10,0,1),u(11,0x2000),i(12,0,3),i(17,0,64),0x73,
         i(10,0,7),i(17,0,93),0x73))
    for f in range(8):
        for _ in range(16):
            a,z=rng.getrandbits(32),rng.getrandbits(32)
            run((*li(5,a),*li(6,z),r(7,5,6,f,1),s(2,7,0,3),i(10,0,1),
                 i(11,2,0),i(12,0,8),i(17,0,64),0x73,i(10,0,7),i(17,0,93),0x73))
    for word in (0,0x00100073,0x73,j(0,0),i(7,0,0,2,3),s(0,0,0,3)):
        run((word,i(17,0,93),0x73))
    run((i(10,0,1),i(11,0,0),i(12,0,1),i(17,0,64),0x73,i(17,0,93),0x73))
    run((i(17,0,93),0x73),mutate=True)
    # Distinct architecture must not be silently treated as RISC-V.
    run((0,),arch=183)
    print(f"TAYF_BURHAN_RV64_ELF={n}/{n} (native execution and rejection)")

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--seed",required=True,type=Path)
    seed=p.parse_args().seed.resolve(strict=True)
    if hashlib.sha256(seed.read_bytes()).hexdigest()!=SEED_SHA256:raise SystemExit("unpinned compiler")
    with tempfile.TemporaryDirectory(prefix="tayf-rv64-") as d:
        exe=Path(d)/"rv64"
        src=ROOT/"أصلي/اختبار-ريسك64.برهان"
        subprocess.run([seed,"--check",src],check=True,timeout=30)
        subprocess.run([seed,src,"-o",exe],check=True,timeout=30)
        n=cases().execute(exe)
        print(f"TAYF_BURHAN_RV64_BASE={n}/{n} (base + supervisor; not Linux)")
        runner=Path(d)/"rv64-elf"
        subprocess.run([seed,ROOT/"أصلي/تشغيل-ريسك64.برهان","-o",runner],check=True,timeout=30)
        elf_gate(runner)
if __name__=="__main__":main()

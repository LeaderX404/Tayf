"""Differential tests for the native bounded RV64 Linux execution profile."""
import argparse
import hashlib
from pathlib import Path
import random
import subprocess
import tempfile

from burhan_devices import Cases, pair, ROOT, SEED_SHA256
from universal.rv64_linux import Machine, Fault
from universal.rv32 import Trap

MASK = (1 << 64) - 1
BASE = 0x80000000
CSRS = (768,772,773,832,833,834,835,261,320,321,322,323,384,770,771,774,262)

def cases():
    c = Cases("RV64 Linux native CPU, CSR, atomic, SBI, MMIO, pages and trap parity")
    m = None
    def new(disk=0, budget=5000, base=BASE):
        nonlocal m
        m = Machine(ram_base=base,ram_size=65536,disk=bytes(disk) if disk else None,budget=budget)
        c.add([0,*pair(base),65536,disk,budget],[16])
    def put(a,b):
        m.mem.load(a,b)
        m.dma_write(a,len(b))
        c.add([1,*pair(a),*b],[1])
    def get(a,n):
        c.add([2,*pair(a),n],m.mem.access(a,n).to_bytes(n,"little"))
    def reg(i,v):
        m.regs[i]=v&MASK
        c.add([3,i,*pair(v&MASK)],[1])
    def csr(i,v):
        m.csrs[i]=v&MASK
        c.add([4,i,*pair(v&MASK)],[1])
    def pc(v):
        m.pc=v
        c.add([5,*pair(v)],[1])
    def mode(v):
        m.mode=v
        c.add([6,v],[1])
    def call(row,f):
        try:
            v=f()
            r=[1] if v is None else [1,*pair(v)]
        except Fault as e:
            r=[0,e.cause,*pair(e.value&MASK)]
        c.add(row,r)
    def mem(a,n,v=None,fetch=False):
        call([7,*pair(a),n,int(v is not None),*pair((v or 0)&MASK),int(fetch)],
             lambda:m.memory(a,n,v,fetch))
    def translate(a,w=False,f=False):
        call([8,*pair(a),int(w),int(f)],lambda:m.translate(a,w,f))
    def exe(w):
        m.word=w;m.instruction_length=4
        call([9,w],lambda:m.execute(w))
    def step():
        try:m.step();ok=1
        except Trap:ok=0
        c.add([10],[ok])
    def snap():
        r=[m.mode,*pair(m.pc),m.steps,*pair(m.mtime),*pair(m.mtimecmp)]
        for v in m.regs:r+=pair(v)
        for i in CSRS:r+=pair(m.csrs[i])
        r += [0] if m.reservation is None else [3,*pair(m.reservation[0]),m.reservation[1]]
        r += [m.soft_pending,int(m.stopped),len(m.traps)]
        if m.traps:
            mode_,pc_,cause,val=m.traps[-1]
            r += [mode_,*pair(pc_),*pair(cause),*pair(val)]
        r += [len(m.uart.output),*m.uart.output]
        c.add([11],r)
    def time(v,cmp):
        m.mtime=v;m.mtimecmp=cmp
        c.add([14,*pair(v),*pair(cmp)],[1])
    def readcsr(i):
        call([12,i],lambda:m.csr_read(i))
    def writecsr(i,v):
        call([13,i,*pair(v&MASK)],lambda:m.csr_write(i,v))
    def amo(op,n,rs2=2):
        return op<<27|rs2<<20|1<<15|({4:2,8:3}[n]<<12)|3<<7|0x2f
    rng=random.Random(0x144)
    new(4096)
    snap()
    for privileg in (0,1,3):
        mode(privileg)
        for i in (0x100,0x104,0x144,0x300,0x301,0x304,0x344,0xf11,0xc00,0xc01,0xc02,0xccc):
            readcsr(i)
        for i in (0x100,0x104,0x144,0x300,0x303,0x344,0x105,0x141,0x180,0x106):
            writecsr(i,0x1234ffff00001223)
            readcsr(i)
        snap()
    new(4096)
    for a,n in ((0x10000005,1),(0x10000000,1),(0x10001000,4),(0x10001004,4),
                (0x10001008,4),(0x10001100,4),(0x10001104,2),(0x10002000,4),
                (0x10002100,4),(0x10002104,4),(0x0c000004,4),(0x10000000,4)):
        mem(a,n)
    mem(0x10000000,1,65);mem(0x10000000,1,66);snap()
    for n in (1,2,4,8):
        for off in (0,1,4093,4095,65536-n):
            a=BASE+off
            mem(a,n,rng.getrandbits(n*8));mem(a,n)
    mem(BASE+65536,4);mem(BASE+65535,4,7)
    for n in (4,8):
        a=BASE+0x400
        for op in (0,1,4,8,12,16,20,24,28):
            for old,val in ((0,0),(1,2),((1<<(8*n))-1,4),(4,1<<(8*n-1)),(rng.getrandbits(n*8),rng.getrandbits(n*8))):
                put(a,old.to_bytes(n,"little"));reg(1,a);reg(2,val);exe(amo(op,n));get(a,n);snap()
        for off in (0,n,1):
            reg(1,a);reg(2,47);exe(amo(2,n,0));snap()
            put(a+off,b"X");exe(amo(3,n));get(a,n);snap()
        reg(1,a+1);exe(amo(2,n,0));exe(amo(3,n));exe(amo(0,n))
        reg(1,a);exe(amo(2,n));exe(amo(31,n))
    # SBI legacy and modern services.
    for eid,fid,arg0,arg1 in [(16,i,0,0) for i in range(8)]+[(16,3,i,0) for i in (0,1,2,8,16,0x54494d45,0x53525354,99)]+[(0,0,0x123456789,0),(1,0,90,0),(2,0,0,0),(0x54494d45,0,0x123123123,0),(0x53525354,0,1,0),(99,0,0,0),(0x53525354,0,0,1)]:
        reg(17,eid);reg(16,fid);reg(10,arg0);reg(11,arg1);exe(0x73);snap()
    step()
    # Page tables, permissions, A/D updates, page-crossing scalar access.
    for levels in (3,4):
        new()
        root=BASE+0x1000
        for j in range(levels-1):
            put(root+j*4096,((root+(j+1)*4096)>>12<<10|1).to_bytes(8,"little"))
        leaf=root+(levels-1)*4096
        for j,flags in enumerate((15,15,19,9,0,5)):
            put(leaf+j*8,(((BASE+0x8000+j*4096)>>12<<10)|flags).to_bytes(8,"little"))
        csr(0x180,(levels+5)<<60|root>>12)
        for priv in (0,1,3):
            mode(priv)
            for status in (0,1<<18,1<<19,(1<<18)|(1<<19)):
                csr(0x300,status)
                for va in (0,0xfff,0x1000,0x2000,0x3000,0x4000,0x5000,0x800000000000):
                    translate(va);translate(va,True);translate(va,False,True)
        mode(1);csr(0x300,0);mem(4093,8,0x123456789abcdef);mem(4093,8);get(leaf,8);get(leaf+8,8)
    # Real guest instruction stream including compressed NOP and SBI shutdown.
    new(budget=100)
    words=[0x04100513,0x00100893,0x00000073,0x00800893,0x00000073]
    put(BASE,b"\x01\x00"+b"".join(w.to_bytes(4,"little") for w in words))
    for _ in range(7):step();snap()
    new(budget=20)
    put(BASE,b"\x73\x00\x10\x00")
    csr(0x105,BASE+0x100|1);csr(0x305,BASE+0x200);step();snap()
    pc(BASE);mode(0);csr(0x304,546);csr(0x144,0);time(4,3);step();snap()
    exe(0x10200073);snap()
    return c

def runner_gate(exe):
    # Execute actual guest RVC + RV64 instruction bytes, not Linux evidence.
    words = [0x04100513,0x00100893,0x00000073,0x00800893,0x00000073]
    code = b"\x01\x00"+b"".join(w.to_bytes(4,"little") for w in words)
    def run(budget, code, tail=""):
        data = f"0,{BASE}\n65536\n{budget}\n0,{BASE}\n0,{BASE+8192}\n0\n1\n0\n0,{BASE}\n{code.hex()}\n"+tail
        return subprocess.run([exe],input=data,text=True,capture_output=True,timeout=20)
    r=run(100,code)
    assert r.returncode==0 and r.stdout.splitlines()==["sbi-legacy-shutdown",f"6,0,0,{BASE+22},0","41"],r
    r=run(3,code)
    assert r.returncode==0 and r.stdout.splitlines()[0]=="step-or-trap-budget",r
    r=run(100,b"")
    assert r.returncode!=0,r
    print("Native RV64 sparse loader, guest shutdown, budget and malformed input: 3/3")

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--seed",type=Path,required=True)
    p.add_argument("--runner",type=Path,required=True)
    a=p.parse_args()
    seed=a.seed.resolve()
    assert hashlib.sha256(seed.read_bytes()).hexdigest()==SEED_SHA256
    with tempfile.TemporaryDirectory() as d:
        exe=Path(d)/"rv-linux"
        subprocess.run([seed,ROOT/"أصلي/اختبار-لينكس-ريسك.برهان","-o",exe],check=True)
        cases().execute(exe)
    runner_gate(a.runner.resolve())
if __name__=="__main__":main()

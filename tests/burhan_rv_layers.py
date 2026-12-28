"""Exhaustive RV64C and differential Sv39/Sv48 page-table acceptance."""
import argparse
import hashlib
import random
import struct
import subprocess
import tempfile
from pathlib import Path

from burhan_devices import Cases, ROOT, pair
from burhan_oracle import SEED_SHA256
from universal.rvc import expand
from universal.elf64 import load as elf64_load
from universal.rv32 import Trap
from tools.native_pid1 import build as pid1
from test_u5 import elf as small_elf
from universal.rv64 import Fault, MSTATUS
from universal.rv64_linux import Machine, SATP

def mmu_cases():
    c=Cases("Sv39/Sv48 translation and page-table state")
    rng=random.Random(0x53563339)
    for base in (0,0x80000000,0x123456780000,0xffffffffffe000):
        for mode in (8,9):
            levels=mode-5
            for test in range(40):
                m=Machine(ram_base=base,ram_size=16384)
                c.add([0,*pair(base),16384],[5])
                root=base
                satp=(mode<<60)|(rng.randrange(65536)<<44)|(root>>12)
                m.csrs[SATP]=satp
                bits=12+levels*9
                va=rng.getrandbits(bits-1)
                if test%2:va |= ((1<<64)-1)^((1<<(bits-1))-1)
                va &= (1<<64)-1
                leaf_level=test%levels
                leaf_pte=None
                def w(addr,value):
                    b=value.to_bytes(8,"little")
                    m.mem.load(addr,b)
                    c.add([1,*pair(addr),*b],[1])
                def rd(addr):
                    c.add([3,*pair(addr),8],list(m.mem.access(addr,8).to_bytes(8,"little")))
                def translate(addr,priv,flags,write=False,fetch=False):
                    m.mode=priv
                    m.csrs[MSTATUS]=flags
                    try:
                        expected=[1,*pair(m.translate(addr,write,fetch))]
                    except Fault as e:
                        expected=[0,e.cause,*pair(e.value)]
                    c.add([2,*pair(m.csrs[SATP]),priv,flags,*pair(addr),int(write),int(fetch)],expected)
                for l in range(levels-1,leaf_level-1,-1):
                    table=base+(levels-1-l)*4096
                    pte=table+((va>>(12+9*l))&511)*8
                    if l==leaf_level:
                        leaf_pte=pte
                        shift=12+9*l
                        target=(base//(1<<shift))*(1<<shift)
                        flags=[0x3,0x7,0x9,0xb,0xf,0x13,0x17,0x19,0x1f,0x5,0,0x83][test%12]
                        if test%8==6 and l>0:target+=4096
                        value=(target>>12)<<10|flags
                        if test%11==0:value|=1<<54
                        w(pte,value)
                    else:
                        v=((table+4096)>>12)<<10|1
                        if test%13==0:v|=0x40
                        w(pte,v)
                for priv in (0,1):
                    for status in (0,1<<18,1<<19,(1<<18)|(1<<19)):
                        for write,fetch in ((False,False),(True,False),(False,True)):
                            translate(va,priv,status,write,fetch)
                            rd(leaf_pte)
                # Bare bypass, M-mode bypass and noncanonical addresses.
                translate(va,3,0,True)
                m.csrs[SATP]=0
                translate((1<<64)-1,1,0)
                m.csrs[SATP]=satp
                translate(1<<(bits-1),1,0,fetch=True)
                # Successful paths repeat to exercise cache; changing the PTE
                # must invalidate regardless of whether A/D already set.
                shift=12+9*leaf_level
                target=(base//(1<<shift))*(1<<shift)
                w(leaf_pte,(target>>12)<<10|0xcf)
                translate(va,1,0)
                translate(va,1,0)
                w(leaf_pte,((target+(1<<shift))>>12)<<10|0xcf)
                translate(va,1,0)
                m.mem.cache.clear()
                c.add([4],[1])
                translate(va,1,0)
                # Page walk beyond RAM: page fault, not host read.
                m.csrs[SATP]=(mode<<60)|((base+16384)>>12)
                translate(va,1,0)
    return c

def elf_cases():
    c=Cases("ELF64 load, permissions, region state and BSS")
    rng=random.Random(0x454c4636)
    def check(blob):
        try:
            arch,entry,mem,regions=elf64_load(blob)
        except Trap:
            c.add([0,*blob],[0])
            return
        c.add([0,*blob],[1,arch,entry,len(regions),*[v for reg in regions for v in reg]])
        for a,b,flags in regions:
            for addr,size in ((a,min(16,b-a)),(max(a,b-16),min(16,b-a)),
                              (a-1,2),(b-1,2),(b,0),(b,1)):
                for perm in (1,2,4):
                    c.add([2,addr,size,perm],[int(any(x<=addr and 0<size<=y-addr and f&perm for x,y,f in regions))])
            c.add([1,a,min(64,b-a)],list(mem[a:a+min(64,b-a)]))
            c.add([1,max(a,b-16),min(16,b-a)],list(mem[max(a,b-16):b]))
    def patch(blob,off,n,size):
        p=bytearray(blob);p[off:off+size]=n.to_bytes(size,"little");return bytes(p)
    for arch in (183,243):
        original=small_elf(arch,b"\x00\xff\x11\x80"*8)
        check(original)
        check(pid1("riscv64" if arch==243 else "aarch64","f"*32))
        for off,n,size in ((16,3,2),(18,3,2),(20,2,4),(24,0x1001,8),(24,0x2000,8),
                           (32,0xffffffffffffffff,8),(48,1,4),(54,55,2),(56,0,2),
                           (64,7,4),(68,7,4),(72,0xffffffff00000000,8),
                           (80,0x100000000,8),(96,0x100000000,8),(104,0,8),
                           (112,3,8),(112,1<<63,8),(120+16,0x1001,8),
                           (120+40,0xf0000,8),(120+48,1<<32,8)):
            check(patch(original,off,n,size))
        for flags in range(9):
            check(patch(original,120+4,flags,4))
        # random one-byte changes to header/segments.
        for _ in range(100):
            check(patch(original,rng.randrange(176),rng.randrange(256),1))
        for n in (0,1,63,64,119,175):
            check(original[:n])
    return c

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--seed",required=True,type=Path)
    seed=p.parse_args().seed.resolve(strict=True)
    if hashlib.sha256(seed.read_bytes()).hexdigest()!=SEED_SHA256:raise SystemExit("unpinned compiler")
    with tempfile.TemporaryDirectory(prefix="tayf-rv-layers-") as d:
        def compile(name):
            src=ROOT/"أصلي"/name
            exe=Path(d)/name
            subprocess.run([seed,"--check",src],check=True,timeout=30)
            subprocess.run([seed,src,"-o",exe],check=True,timeout=30)
            return exe
        exe=compile("اختبار-ضغط-ريسك.برهان")
        results=subprocess.run([exe],check=True,capture_output=True,text=True,timeout=60)
        words=list(map(int,results.stdout.splitlines()))
        assert len(words)==65536
        for c,w in enumerate(words):
            try:expected=expand(c)
            except ValueError:expected=-1
            assert w==expected,(hex(c),w,expected)
        print("TAYF_BURHAN_RVC=65536/65536",flush=True)
        n=mmu_cases().execute(compile("اختبار-ترجمة-ريسك.برهان"))
        print(f"TAYF_BURHAN_SV39_SV48={n}/{n} (component-only)")
        n=elf_cases().execute(compile("اختبار-إلف64.برهان"))
        print(f"TAYF_BURHAN_ELF64={n}/{n} (loader only)")

if __name__=="__main__":main()

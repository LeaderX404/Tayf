"""Native A64 scalar engine differential gate (not the privileged Linux engine)."""
import argparse
import hashlib
import random
import re
import subprocess
import tempfile
from pathlib import Path

from burhan_devices import Cases, ROOT, pair
from burhan_oracle import SEED_SHA256
from universal.a64 import Machine, Trap

def cases():
    c = Cases("A64 scalar, RAM fetch and full register state")
    rng = random.Random(0xA64)
    def words(*w):
        return b"".join(x.to_bytes(4,"little") for x in w)
    def reset(code, base=0x40000000):
        m = Machine(code, base)
        c.add([0,*pair(base),*code],[7])
        return m
    def snapshot(m):
        c.add([4],[*pair(m.pc),m.steps,*[v for r in m.x for v in pair(r)],*pair(m.sp)])
    def setreg(m,n,v):
        if n==31: m.sp=v
        else:m.x[n]=v
        c.add([1,n,*pair(v)],[1])
    def execute(m,word=None):
        try:
            result=m.step() if word is None else m.execute(word)
            expected=[1] if result is None else [2,*pair(result.address),result.value]
        except Trap:
            expected=[0]
        c.add([3] if word is None else [2,word],expected)
        snapshot(m)
    raw=(ROOT/"src/guest.h").read_text()
    body=re.search(r"tayf_guest\[\]\s*=\s*\{([^}]+)\}",raw)[1]
    fixture=bytes(int(x,16) for x in re.findall(r"0x([0-9a-f]{2})",body))
    for base in (0x40000000,0xfffffffc,0xfffffffffffff000):
        m=reset(fixture,base)
        for _ in range(3):execute(m)
    for base in (0,0xfffffffc,0xffff800000000000,0xffffffffffffff00):
        m=reset(words(0x94000003,0xD2800081,0x14000003,0xD28000E0,0xD65F03C0,0x14000000),base)
        for _ in range(8):execute(m)
        for n in range(32):setreg(m,n,rng.getrandbits(64))
        for _ in range(700):
            sf=rng.randrange(2)<<31
            rd,rn,rm=(rng.randrange(32) for _ in range(3))
            kind=rng.randrange(10)
            if kind==0:
                w=sf|rng.choice((0x12800000,0x52800000,0x72800000))|rng.randrange(4)<<21|rng.randrange(65536)<<5|rd
            elif kind==1:
                w=sf|rng.choice((0x11000000,0x51000000))|rng.randrange(2)<<22|rng.randrange(4096)<<10|rn<<5|rd
            elif kind==2:
                w=sf|0x14000000|rng.randrange(1<<26)
            elif kind==3:
                w=sf|0x34000000|rng.randrange(2)<<24|rng.randrange(1<<19)<<5|rd
            elif kind==4:
                w=rng.choice((0xD61F0000,0xD63F0000,0xD65F0000))|rn<<5
            elif kind in (5,6,7):
                w=sf|rng.choice((0x0B000000,0x4B000000))|rng.randrange(4)<<22|rm<<16|rng.randrange(64)<<10|rn<<5|rd
            elif kind==8:
                w=0x39000000|rng.randrange(4096)<<10|rn<<5|rd
            else:
                w=rng.getrandbits(32)
            execute(m,w)
    return c

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--seed",required=True,type=Path)
    seed=p.parse_args().seed.resolve(strict=True)
    if hashlib.sha256(seed.read_bytes()).hexdigest()!=SEED_SHA256:raise SystemExit("unpinned compiler")
    with tempfile.TemporaryDirectory(prefix="tayf-a64-") as d:
        exe=Path(d)/"a64"
        src=ROOT/"أصلي/اختبار-محرك-آرم.برهان"
        subprocess.run([seed,"--check",src],check=True,timeout=30)
        subprocess.run([seed,src,"-o",exe],check=True,timeout=30)
        n=cases().execute(exe)
        print(f"TAYF_BURHAN_A64={n}/{n} (scalar only)")
        smoke=Path(d)/"smoke"
        src=ROOT/"أصلي/تشغيل-آرم.برهان"
        subprocess.run([seed,src,"-o",smoke],check=True,timeout=30)
        body=re.search(r"tayf_guest\[\]\s*=\s*\{([^}]+)\}",(ROOT/"src/guest.h").read_text())[1]
        fixture=bytes(int(x,16) for x in re.findall(r"0x([0-9a-f]{2})",body))
        def run(code):
            return subprocess.run([smoke],input=",".join(map(str,code))+"\n",
                                  text=True,capture_output=True,timeout=10)
        actual=run(fixture)
        assert actual.returncode==0 and actual.stdout.strip()=="TAYF_A64_NATIVE=84",actual
        for code in (b"\0"*4,bytes.fromhex("00000014"),bytes.fromhex("00000039"),fixture[:4],b"\0"):
            rejected=run(code)
            assert rejected.returncode!=0 and "TAYF_A64_NATIVE=" not in rejected.stdout,rejected
        print("TAYF_A64_NATIVE_UART=6/6")

if __name__=="__main__":main()

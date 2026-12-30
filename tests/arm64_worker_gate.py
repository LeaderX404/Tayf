"""Cross-architecture worker parity; not a KVM execution certificate."""
import argparse,json,platform,random,struct,subprocess
from pathlib import Path

def cases():
    h=bytearray(64);h[56:60]=b"ARM\x64";struct.pack_into("<QQQ",h,8,0x80000,0x300000,0)
    f=struct.pack(">10I",0xd00dfeed,72,56,72,40,17,16,0,0,16)
    result=[]
    for rd in (0,1,512,0x200000,0x10000000):
        result.append(("plan",f"64,72,{rd}\n{h.hex()}\n{f.hex()}\n"))
    for offset in (0,1,0x80000,0x1ffffff,0x10000000,0x7fffffffffffffff):
        a=bytearray(h);struct.pack_into("<Q",a,8,offset)
        result.append(("plan",f"64,72,0\n{a.hex()}\n{f.hex()}\n"))
    for version in (0,16,17,18):
        a=bytearray(f);struct.pack_into(">I",a,20,version)
        result.append(("plan",f"64,72,0\n{h.hex()}\n{a.hex()}\n"))
    result.append(("plan","64,72,0\nzz\n"+f.hex()+"\n"))
    result.extend(("board",w+"\n") for w in ("0,0,0,0,0","1,0,0,0,0",
                  "1,0,1075838976,0,1075843072","1,4294967295,4294967295,0,0",
                  "2,0,0,0,0","1,4294967296,0,0,0","1,-1,0,0,0"))
    rng=random.Random(0x41524d64)
    for _ in range(24):
        fields=[1]+[rng.randrange(2**32) for _ in range(4)]
        result.append(("board",",".join(map(str,fields))+"\n"))
    return result

def observe(path,wire):
    p=subprocess.run([str(path)],input=wire,text=True,capture_output=True,timeout=15)
    if p.returncode==0:
        assert not p.stderr and p.stdout.endswith("\n"),(path,p)
        return {"ok":True,"stdout":p.stdout}
    assert p.returncode==1 and not p.stdout,(path,p.returncode,p.stdout,p.stderr)
    return {"ok":False,"stdout":""}

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("mode",choices=("generate","verify"))
    p.add_argument("--bin",type=Path,required=True);p.add_argument("--expected",type=Path,required=True)
    a=p.parse_args()
    assert platform.machine()==("x86_64" if a.mode=="generate" else "aarch64")
    if a.mode=="verify":
        probe=subprocess.run([str(a.bin/"arm-probe")],capture_output=True,text=True,timeout=10,check=True)
        assert (probe.stdout,probe.stderr)==("42\n",""),probe
    observed=[observe(a.bin/("tayf-kvm-"+kind),wire) for kind,wire in cases()]
    for kind in ("plan","board"):
        decisions={x["ok"] for (k,_),x in zip(cases(),observed) if k==kind}
        assert decisions=={True,False},(kind,decisions)
    if a.mode=="generate":
        a.expected.write_text(json.dumps(observed,separators=(",",":"))+"\n")
    else:
        expected=json.loads(a.expected.read_text())
        assert observed==expected,[(i,x,y) for i,(x,y) in enumerate(zip(observed,expected)) if x!=y]
        print(f"TAYF_ARM64_NATIVE_WORKERS={len(observed)}/{len(observed)} exact x86-64 parity; no KVM_RUN claim")

if __name__=="__main__":main()

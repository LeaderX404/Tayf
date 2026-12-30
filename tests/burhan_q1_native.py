"""Native software binary32 arithmetic and complete Q1 differential."""
import argparse, hashlib, math, random, struct, subprocess, tempfile
from pathlib import Path
from burhan_devices import ROOT,SEED_SHA256
from universal.npu_q1 import q1, iksir_fixture
from npu_q1_reference import q1 as reference, iksir_fixture as ref_fixture
from universal.rv32 import Trap

def f(x):return struct.unpack("<f",struct.pack("<I",x))[0]
def b(x):
    try:
        ans=struct.unpack("<I",struct.pack("<f",x))[0]
        return ans if ans>>23&255!=255 else -1
    except OverflowError:return -1
def main():
    p=argparse.ArgumentParser();p.add_argument("--seed",type=Path,required=True);a=p.parse_args()
    seed=a.seed.resolve();assert hashlib.sha256(seed.read_bytes()).hexdigest()==SEED_SHA256
    rng=random.Random(0x5131)
    edge=[0,1,2,0x007ffffe,0x007fffff,0x00800000,0x00800001,0x3f800000,0x3f000000,0x7f7fffff,0x7f7ffffe,0x4b000001,0x33800000,0x33000000]
    edge += [x|0x80000000 for x in edge]
    pairs=[(a,b) for a in edge for b in edge]
    def finite():
        a=rng.getrandbits(32)
        return a if a>>23&255!=255 else 0
    pairs.extend((finite(),finite()) for _ in range(8000))
    cases=[]
    for x,y in pairs:
        cases.extend(((0,x,y,b(f(x)+f(y))),(1,x,y,b(f(x)*f(y))),(2,x,rng.randint(1,512),None)))
    cases=[(op,x,y,b(f(x)/y) if v is None else v) for op,x,y,v in cases]
    with tempfile.TemporaryDirectory() as d:
        exe=Path(d)/"float"
        subprocess.run([seed,ROOT/"أصلي/اختبار-عشري32.برهان","-o",exe],check=True)
        for i in range(0,len(cases),1000):
            batch=cases[i:i+1000];data=str(len(batch))+"\n"+"\n".join(f"{op},{x},{y}" for op,x,y,_ in batch)+"\n"
            result=subprocess.run([exe],input=data,text=True,capture_output=True,check=True,timeout=60)
            got=list(map(int,result.stdout.splitlines()))
            assert len(got)==len(batch)
            for case,v in zip(batch,got):assert case[3]==v,(case,v)
    print(f"Binary32 exact bit comparisons {len(cases)}/{len(cases)}",flush=True)
    count=0
    for i in range(180):
        group=rng.choice((8,16,24,32,64,128));cols=group*rng.randint(1,min(4,512//group));rows=rng.randint(1,16)
        weights=rng.randbytes(rows*cols//8)
        # Mixed normal, subnormal, signed zero, overflow and underflow.
        if i%3==0:
            acts=tuple(f(finite()) for _ in range(cols));scales=tuple(abs(f(finite())) for _ in range(rows*cols//group))
        else:
            acts=tuple(rng.uniform(-100,100) for _ in range(cols));scales=tuple(rng.random() for _ in range(rows*cols//group))
        def call(fn):
            try:return fn(weights,acts,scales,rows,cols,group)
            except Trap:return None
        got,want=call(q1),call(reference)
        assert (got is None)==(want is None),(i,got,want)
        if want:
            assert got["dots"]==want["dots"] and got["popcount_ops"]==want["popcount_ops"]
            assert tuple(map(b,got["output"]))==tuple(map(b,want["output"])),(i,got,want)
        count+=1
    shapes=((1,32),(1,512),(512,32),(3,64),(512,512))
    for rows,cols in shapes:
        w,x,s=iksir_fixture(rows,cols)
        rw,rx,rs=ref_fixture(rows,cols)
        assert w==rw and tuple(map(b,x))==tuple(map(b,rx)) and tuple(map(b,s))==tuple(map(b,rs)),(rows,cols)
    print(f"TAYF_NATIVE_Q1_FIXTURE={len(shapes)}/{len(shapes)} exact independent comparisons",flush=True)
    invalid=("0,32,-1","513,32,-1","1,31,-1","1,544,-1","1,33,-1")
    for head in invalid:
        r=subprocess.run([ROOT/"build/tayf-q1"],input=head+"\n",
                         text=True,capture_output=True,timeout=10)
        assert r.returncode!=0,head
    print(f"TAYF_NATIVE_Q1_FIXTURE_REJECT={len(invalid)}/{len(invalid)}",flush=True)
    for rows,cols in ((3,64),(512,512)):
        w,x,s=iksir_fixture(rows,cols)
        got=q1(w,x,s,rows,cols);want=reference(w,x,s,rows,cols)
        assert got["dots"]==want["dots"] and tuple(map(b,got["output"]))==tuple(map(b,want["output"]))
        count+=1
    print(f"TAYF_NATIVE_Q1={count}/{count} full operation comparisons, including maximum 512x512")
if __name__=="__main__":main()

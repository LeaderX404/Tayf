"""Native accelerator worker differential, boundary and original Q8 oracle."""
import random
import subprocess
from pathlib import Path
from universal.accelerators import GPU, NPU, iksir_q8_fixture
from accelerators_reference import GPU as RefGPU, NPU as RefNPU, iksir_q8_fixture as ref_fixture

def main():
    rng=random.Random(0x47454d56)
    count=0
    fixture_count=0
    sizes=[(1,1),(1,512),(512,1),(512,512),(33,65),(64,64),(65,33),(127,128)]
    sizes += [(rng.randint(1,48),rng.randint(1,48)) for _ in range(150)]
    for i,(r,c) in enumerate(sizes):
        w,x=iksir_q8_fixture(r,c) if i%2==0 else (tuple(rng.randint(-128,127) for _ in range(r*c)),
                                                 tuple(rng.randint(-128,127) for _ in range(c)))
        if i%2==0:
            assert (w,x)==ref_fixture(r,c), (r,c)
            fixture_count+=1
        width=(1,2,3,4,7,16,32,64)[i%8]
        if (r,c)==(512,512):width=32
        for actual,ref in [(GPU(width),RefGPU(width)),(NPU(width),RefNPU(width))]:
            result,want=actual.gemv(w,x,r,c),ref.gemv(w,x,r,c)
            assert (result.values,result.macs,result.issue_steps,result.idle_slots)==(want.values,want.macs,want.issue_steps,want.idle_slots), (r,c,width,type(actual))
            count += r+3
    worker=Path("build/tayf-gemv").resolve()
    invalid=["3,1,1,1\n","3,0,0,1\n","3,0,1,513\n","0,0,1,1\n1\n1\n","2,1,1,1\n1\n1\n","0,1,513,1\n","0,1,1,1\n128\n1\n",
             "0,1,1,1\n1\n-129\n","0,1,1,2\n1,2\n1\n","0,1,1,1\nabc\n1\n","0,1,1,1\n1\n"]
    for data in invalid:
        r=subprocess.run([worker],input=data,text=True,capture_output=True,timeout=5)
        assert r.returncode!=0,(data,r.stdout)
    print(f"TAYF_NATIVE_Q8_FIXTURE={fixture_count}/{fixture_count} exact independent comparisons")
    print(f"TAYF_NATIVE_GEMV: {count}/{count} numeric comparisons; {len(invalid)}/{len(invalid)} rejected inputs; {len(sizes)*2} native launches")

if __name__=="__main__":main()

"""Compare Iksir Q1 packed-bit model with a genuinely compiled Burhan scalar oracle."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile
from burhan_oracle import SEED_SHA256
from universal.npu_q1 import iksir_fixture,q1

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--seed",type=Path,required=True)
    seed=p.parse_args().seed.resolve(strict=True)
    if hashlib.sha256(seed.read_bytes()).hexdigest()!=SEED_SHA256:
        raise SystemExit("unpinned seed")
    source=Path(__file__).resolve().parent/"fixtures/iksir-q1-oracle.برهان"
    with tempfile.TemporaryDirectory() as d:
        binary=Path(d)/"oracle"
        subprocess.run((seed,"--check",source),check=True,timeout=30)
        subprocess.run((seed,source,"-o",binary),check=True,timeout=30)
        lines=subprocess.check_output((binary,),text=True,timeout=10).splitlines()
    if len(lines)!=6:
        raise SystemExit("unexpected oracle rows")
    weights,x,scales=iksir_fixture(3,64)
    result=q1(weights,x,scales,3,64)
    reference=[0.0]*3
    for index,line in enumerate(lines):
        row,group,dot,absolute=map(int,line.split(","))
        if (row,group)!=divmod(index,2) or result["dots"][row][group]!=dot:
            raise SystemExit("Q1 sign dot mismatch")
        # Exact rational target: mean(abs(n / 50)) * 0.05 * dot.
        reference[row]+=dot*absolute/32000.0
    error=max(abs(a-b) for a,b in zip(reference,result["output"]))
    if error>2e-6:
        raise SystemExit("Q1 scaled output mismatch")
    print(json.dumps({"schema":"tayf.iksir.q1.burhan.v1","groups_match":6,"rows_match":3,
                      "max_absolute_error":error,"dots":result["dots"],"output":result["output"],
                      "popcount_ops":result["popcount_ops"]},sort_keys=True))

if __name__=="__main__":
    main()

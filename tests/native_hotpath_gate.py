"""Check two complete bounded Linux prefixes from distinct engine builds."""
import argparse,json
from pathlib import Path
from native_checkpoint_gate import read_run,require

def gate(reference,optimized):
    x,y=read_run(reference),read_run(optimized)
    a,b=x[3],y[3]
    require(a["arch"]==b["arch"]=="aarch64" and a["identity"]["engine_sha256"]!=b["identity"]["engine_sha256"],"distinct ARM64 engines")
    require(dict(a,identity=dict(a["identity"],engine_sha256=b["identity"]["engine_sha256"]))==b,"complete state mismatch")
    require(x[0]==y[0] and x[1]==y[1],"receipt or UART mismatch")
    return {"schema":"tayf.arm64.hotpaths.fresh-equivalence.v1","status":"pass",
            "scope":"bounded kernel prefix; not PID1","steps":y[0]["steps"],"user_steps":y[0]["user_steps"],
            "reference_engine":a["identity"]["engine_sha256"],"optimized_engine":b["identity"]["engine_sha256"],
            "state_equal_except_engine_identity":True,"receipt_equal":True,
            "reference_state_sha256":x[4],"optimized_state_sha256":y[4],
            "kernel_sha256":y[0]["kernel_sha256"],"ram_sha256":b["ram_sha256"],
            "serial_sha256":y[0]["serial_sha256"]}

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    for n in ("reference","optimized"):
        p.add_argument("--"+n,type=Path,required=True)
    a=p.parse_args()
    print(json.dumps(gate(a.reference,a.optimized),sort_keys=True))

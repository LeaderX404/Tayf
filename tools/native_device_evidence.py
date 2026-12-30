"""Transport of a bounded disk and observed counters to native Burhan."""
from pathlib import Path
import subprocess

WORKER=Path(__file__).resolve().parents[1]/"build"/"tayf-linux-device-evidence"
COUNTERS=("read_ops","write_ops","flush_ops","peer_matches","net_tx","net_rx")

def prove(disk,counters):
    if not isinstance(disk,(bytes,bytearray)) or len(disk)>2097152:
        raise ValueError("device evidence disk bounds")
    if not isinstance(counters,dict) or set(counters)!=set(COUNTERS) or any(type(counters[k]) is not int or not 0<=counters[k]<=2**63-1 for k in COUNTERS):
        raise ValueError("device evidence counter bounds")
    if not WORKER.is_file():
        raise ValueError("native device evidence gate missing: make build/tayf-linux-device-evidence BURHAN_SEED=...")
    disk=bytes(disk)
    wire=",".join(map(str,(len(disk),*(counters[k] for k in COUNTERS))))+"\n"
    wire+="".join(disk[i:i+512].hex()+"\n" for i in range(0,len(disk),512))
    try:
        p=subprocess.run([str(WORKER)],input=wire,text=True,capture_output=True,timeout=120)
    except (OSError,subprocess.TimeoutExpired) as exc:
        raise ValueError("native device evidence gate unavailable") from exc
    if p.returncode or p.stderr or p.stdout not in ("0,0\n","1,0\n","1,1\n"):
        raise ValueError("invalid native device evidence receipt")
    return {"disk_match":p.stdout[0]=="1","accepted":p.stdout[2]=="1"}

"""Transport only: produce the fixed Linux PID1 ELF in native Burhan."""
from pathlib import Path
import subprocess

_WORKER=Path(__file__).resolve().parents[1]/"build/tayf-native-pid1"

def build(arch,nonce):
    if not isinstance(arch,str) or not isinstance(nonce,str):
        raise ValueError("native PID1 input type")
    if not _WORKER.is_file():
        raise ValueError("native PID1 worker missing: make build/tayf-native-pid1 BURHAN_SEED=...")
    if len(arch)>256 or len(nonce)>256:
        raise ValueError("native PID1 transport bounds")
    wire=arch.encode("utf-8").hex()+"\n"+nonce.encode("utf-8").hex()+"\n"
    try:
        p=subprocess.run([str(_WORKER)],input=wire,text=True,capture_output=True,timeout=30)
        if p.returncode or len(p.stdout.splitlines())!=1:
            raise ValueError("native PID1 worker rejected")
        report=p.stdout.splitlines()[0]
        if len(report)!=16500 or any(c not in "0123456789abcdef" for c in report):
            raise ValueError("invalid native PID1 report")
        image=bytes.fromhex(report)
        if image[:7]!=b"\x7fELF\x02\x01\x01":
            raise ValueError("invalid native PID1 image header")
        return image
    except (OSError,subprocess.TimeoutExpired) as exc:
        raise ValueError("native PID1 worker unavailable") from exc

"""Explicit native Burhan direct-Image runner (no Python CPU fallback).

The current native workers expose PID1 observations only. This command does
not claim device-level, checkpoint, KVM, timing, or architectural closure.
"""
import argparse
import hashlib
import json
import re
import secrets
import subprocess
from pathlib import Path
from universal.linux_plan import plan
from tools.make_initramfs import build as archive
from tools.native_guest import build as guest
from universal.linux_evidence import serial_marker_count

ROOT=Path(__file__).resolve().parents[1]
RUNNERS={"riscv64":("tayf-rv64-linux",0x80000000,243,("sbi-shutdown","sbi-legacy-shutdown")),
         "aarch64":("tayf-arm64-linux",0x40000000,183,("psci-system-off",))}
class NativeWorkerFailure(ValueError):
    def __init__(self,proc,layout,engine_sha256):
        self.kind="native_worker_failed"
        if "تجاوز مخزن تشغيل برهان" in proc.stderr:self.kind="runtime_arena_exhausted"
        elif "تجاوز حد خطوات التنفيذ" in proc.stderr:self.kind="runtime_step_limit"
        self.details={"failure_kind":self.kind,"worker_returncode":proc.returncode,
                      "layout":layout,"engine_sha256":engine_sha256}
        super().__init__("native worker failed: "+proc.stderr[:512])

def sha(b):return hashlib.sha256(b).hexdigest()
def pair(a):return f"{a>>32},{a&0xffffffff}"

def execute(arch,kernel,initramfs,*,ram_size,budget,cmdline,timeout):
    if arch not in RUNNERS or not 1<=budget<=500_000_000:
        raise ValueError("native engine configuration")
    worker,base,_,_=RUNNERS[arch]
    worker=ROOT/"build"/worker
    if not worker.is_file():raise ValueError(f"native executable absent: make build/{worker.name} BURHAN_SEED=...")
    entry,rd,dt,size,cmdline,dtb=plan(arch,kernel,initramfs,ram_size,None,cmdline)
    parts=[]
    for addr,data in ((entry,kernel),(rd,initramfs),(dt,dtb)):
        for off in range(0,len(data),512):
            chunk=data[off:off+512]
            if any(chunk):parts.append((addr+off,chunk))
    if len(parts)>1048576:raise ValueError("native sparse chunk budget")
    lines=[pair(base),str(ram_size),str(budget),pair(entry),pair(dt),"0",str(len(parts))]
    for addr,data in parts:lines.extend(("0",pair(addr),data.hex()))
    # Worker must finish and produce its full report. A timeout or arena
    # exhaustion cannot be converted into a partial success receipt.
    proc=subprocess.run([str(worker)],input="\n".join(lines)+"\n",text=True,
                        capture_output=True,timeout=timeout)
    layout={"entry":entry,"initramfs_address":rd,"dtb_address":dt,"kernel_effective_size":size,
            "ram_bytes":ram_size,"cmdline":cmdline,"dtb_sha256":sha(dtb)}
    engine_sha256=sha(worker.read_bytes())
    if proc.returncode:
        raise NativeWorkerFailure(proc,layout,engine_sha256)
    report=proc.stdout.splitlines()
    if len(report)!=3:raise ValueError("invalid native worker receipt")
    reason=report[0]
    counters=list(map(int,report[1].split(",")))
    if len(counters)!=5:raise ValueError("invalid native worker counters")
    steps,user,hi,lo,traps=counters
    if not (0<=user<=steps<=budget and 0<=hi<2**32 and 0<=lo<2**32 and traps>=0):
        raise ValueError("invalid native worker counters")
    serial=bytes.fromhex(report[2])
    return {"steps":steps,"user_steps":user,"last_pc":hex((hi<<32)|lo),"trap_count":traps,
            "shutdown":reason,"serial_bytes":len(serial),"serial_sha256":sha(serial),
            "layout":layout,"engine_sha256":engine_sha256},serial,dtb

def accept(arch,result,serial,marker):
    count=serial_marker_count(serial,marker)
    passed=(0<result["user_steps"] and result["shutdown"] in RUNNERS[arch][3] and count==1
            and all(s in serial for s in (b"Linux version ",b"Run /init as init process",b"reboot: Power down"))
            and b"Kernel panic - not syncing:" not in serial and b"TAYF_NATIVE_FAIL" not in serial)
    return {"status":"pass" if passed else "failed","pid1_status":"pass" if passed else "failed",
            "marker_count":count,"reason":None if passed else "Linux/PID1/shutdown evidence incomplete"}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--arch",choices=RUNNERS,required=True)
    p.add_argument("--kernel",type=Path,required=True);p.add_argument("--kernel-sha256",required=True)
    p.add_argument("--out",type=Path,required=True);p.add_argument("--ram-mib",type=int,default=128)
    p.add_argument("--budget",type=int,default=1_000_000);p.add_argument("--timeout",type=int,default=120)
    p.add_argument("--nonce",default=None);p.add_argument("--cmdline",default=None)
    a=p.parse_args()
    if not re.fullmatch(r"[0-9a-f]{64}",a.kernel_sha256) or not 1<=a.timeout<=3600 or not 1<=a.ram_mib<=512 or not 1<=a.budget<=500_000_000:
        p.error("invalid bounded boot inputs")
    a.out.mkdir(mode=0o700)
    result={"schema":"tayf.linux.burhan.v1","arch":a.arch,"backend":"tayf-burhan-native",
            "status":"failed","pid1_status":"failed","closure":"PID1 only; no device or checkpoint acceptance",
            "requested_budget":a.budget,"requested_ram_bytes":a.ram_mib<<20}
    rc=1
    try:
        if not a.kernel.is_file():
            result.update(status="blocked",reason="pinned Linux Image unavailable")
            return 77
        kernel=a.kernel.read_bytes()
        if sha(kernel)!=a.kernel_sha256:raise ValueError("Linux Image digest mismatch")
        nonce=a.nonce or secrets.token_hex(16)
        init=guest(a.arch,nonce,False);rd=archive(init,RUNNERS[a.arch][2])
        result.update(kernel_sha256=sha(kernel),nonce=nonce,init_sha256=sha(init),initramfs_sha256=sha(rd))
        receipt,serial,dtb=execute(a.arch,kernel,rd,ram_size=a.ram_mib<<20,budget=a.budget,
                                   cmdline=a.cmdline,timeout=a.timeout)
        result.update(receipt)
        result.update(accept(a.arch,result,serial,f"TAYF_NATIVE_PID1 {a.arch} {nonce}".encode()))
        (a.out/"initramfs.cpio").write_bytes(rd);(a.out/"board.dtb").write_bytes(dtb);(a.out/"serial.log").write_bytes(serial)
        if result["status"]=="pass":rc=0
    except NativeWorkerFailure as exc:result.update(reason=str(exc),**exc.details)
    except (ValueError,OSError,subprocess.TimeoutExpired) as exc:result["reason"]=str(exc)
    finally:
        (a.out/"receipt.json").write_text(json.dumps(result,sort_keys=True)+"\n")
        print(json.dumps(result,sort_keys=True))
    return rc
if __name__=="__main__":raise SystemExit(main())

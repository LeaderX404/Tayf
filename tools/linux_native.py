"""Run a pinned real Linux Image on the independent Tayf CPU, not QEMU."""
import argparse,hashlib,json,secrets
from pathlib import Path
from universal.native_boot import prepare,run
from tools.make_initramfs import build
from tools.native_pid1 import build as pid1
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--arch",choices=("riscv64","aarch64"),required=True)
    p.add_argument("--kernel",type=Path,required=True);p.add_argument("--kernel-sha256",required=True)
    p.add_argument("--out",type=Path,required=True);p.add_argument("--ram-mib",type=int,default=128);p.add_argument("--budget",type=int,default=5_000_000);p.add_argument("--nonce",default=None);p.add_argument("--cmdline",default=None)
    a=p.parse_args();a.out.mkdir(mode=0o700)
    result={"schema":"tayf.linux.native.v1","arch":a.arch,"backend":"tayf-native-independent","status":"failed","closure":"PID1 only; U6 also requires Linux device acceptance"}
    rc=1
    try:
        if not a.kernel.is_file():result.update(status="blocked",reason="pinned Linux Image unavailable");return 77
        kernel=a.kernel.read_bytes();sha=hashlib.sha256(kernel).hexdigest()
        if sha!=a.kernel_sha256:raise ValueError("Linux Image digest mismatch")
        nonce=a.nonce or secrets.token_hex(16);init=pid1(a.arch,nonce);rd=build(init,243 if a.arch=="riscv64" else 183)
        m,layout,dtb=prepare(a.arch,kernel,rd,ram_size=a.ram_mib<<20,budget=a.budget,cmdline=a.cmdline)
        (a.out/"initramfs.cpio").write_bytes(rd);(a.out/"board.dtb").write_bytes(dtb)
        result.update(kernel_sha256=sha,init_sha256=hashlib.sha256(init).hexdigest(),initramfs_sha256=hashlib.sha256(rd).hexdigest(),layout=layout)
        result.update(run(m,a.arch,require_marker=f"TAYF_NATIVE_PID1 {a.arch} {nonce}".encode()))
        (a.out/"serial.log").write_bytes(m.uart.output)
        if result["status"]=="pass":rc=0
    except (ValueError,OSError) as e:result["reason"]=str(e)
    finally:
        (a.out/"receipt.json").write_text(json.dumps(result,sort_keys=True)+"\n")
        print(json.dumps(result,sort_keys=True))
    return rc
if __name__=="__main__":raise SystemExit(main())

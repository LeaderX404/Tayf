"""Integration of native Image plan, archive, RV64/ARM64 workers and receipt gate."""
import hashlib,json,struct,subprocess,sys,tempfile
from pathlib import Path
from tools.linux_burhan import execute,accept,NativeWorkerFailure
from tools.native_guest import build as guest
from tools.make_initramfs import build as archive
from burhan_arm_linux_guest import make_image as arm_image
ROOT=Path(__file__).resolve().parents[1]
def rv_image():
    b=bytearray(128)
    struct.pack_into("<I",b,0,0x0400006f)
    struct.pack_into("<QQQ",b,8,0,len(b),0)
    b[56:60]=b"RSC\x05"
    struct.pack_into("<IIIII",b,64,0x04100513,0x00100893,0x73,0x00800893,0x73)
    return bytes(b)
def main():
    nonce="a"*32
    for arch,k,marker,machine,reason in (("riscv64",rv_image(),b"A",243,"sbi-legacy-shutdown"),
                                         ("aarch64",arm_image(),b"T",183,"psci-system-off")):
        rd=archive(guest(arch,nonce,False),machine)
        result,serial,dtb=execute(arch,k,rd,ram_size=8<<20,budget=100,cmdline=None,timeout=30)
        assert result["shutdown"]==reason and serial==marker,(result,serial)
        assert result["layout"]["dtb_sha256"]==hashlib.sha256(dtb).hexdigest()
        assert accept(arch,result,serial,marker)["status"]=="failed"
        with tempfile.TemporaryDirectory() as d:
            d=Path(d);image=d/"Image";image.write_bytes(k)
            cmd=[sys.executable,"-m","tools.linux_burhan","--arch",arch,"--nonce",nonce,"--ram-mib","8","--budget","100"]
            for n,p,sha,expected in (("valid",image,hashlib.sha256(k).hexdigest(),1),
              ("mismatch",image,"0"*64,1),("missing",d/"missing","0"*64,77)):
                out=d/n
                r=subprocess.run([*cmd,"--kernel",str(p),"--kernel-sha256",sha,"--out",str(out)],cwd=ROOT,capture_output=True,timeout=40)
                assert r.returncode==expected,(r.returncode,r.stdout,r.stderr)
                receipt=json.loads((out/"receipt.json").read_text())
                assert receipt["backend"]=="tayf-burhan-native" and receipt["status"]!="pass"
                if n=="valid":assert (out/"serial.log").read_bytes()==marker and receipt["shutdown"]==reason
                elif n=="missing":assert receipt["status"]=="blocked"
                else:assert receipt["reason"]=="Linux Image digest mismatch"
    # Refuse counterfeit receipts missing an actual user-mode transition or
    # containing a panic, even when the expected console markers appear.
    serial=b"Linux version witness\nRun /init as init process\nPID1\nreboot: Power down\n"
    for report,raw in (({"user_steps":0,"shutdown":"psci-system-off"},serial),
                       ({"user_steps":1,"shutdown":"psci-system-off"},serial+b"Kernel panic - not syncing: witness"),
                       ({"user_steps":1,"shutdown":"step-budget"},serial)):
        assert accept("aarch64",report,raw,b"PID1")["status"]=="failed"
    err=NativeWorkerFailure(subprocess.CompletedProcess([],1,stdout="",stderr="تجاوز مخزن تشغيل برهان"),{"entry":0x40000000},"a"*64)
    assert err.details["failure_kind"]=="runtime_arena_exhausted" and err.details["worker_returncode"]==1 and err.details["layout"]["entry"]==0x40000000
    err=NativeWorkerFailure(subprocess.CompletedProcess([],1,stdout="",stderr="تجاوز حد خطوات التنفيذ"),{"entry":0x40000000},"a"*64)
    assert err.details["failure_kind"]=="runtime_step_limit" and err.details["worker_returncode"]==1
    print("TAYF_NATIVE_LINUX_LAUNCHER=13/13 (synthetic guest integration and fail-closed receipts; no real Linux claim)")
if __name__=="__main__":main()

"""Fail-closed U6 receipt gate. No engine fallback or fabricated PASS.

A receipt is reproducible evidence, not a signature or independent certification.
The actual native/Linux and competitor runners must be executed first.
"""
import argparse,hashlib,json
from pathlib import Path
from tools.native_guest import build,initial_disk,written_sector
from tools.make_initramfs import build as archive
from universal.native_boot import serial_marker_count
KERNELS={"riscv64":"c7cb21efbf2810c8556cb055aa812807e82b2aaee76e5790f4b112ff1f9f9df5",
         "aarch64":"dbe1ff1bbc30e2771676a16a88eb397ad3e9884cba7c5b1db2bd576dc449fe40"}
ARCH={"riscv64":243,"aarch64":183}
def sha(b):return hashlib.sha256(b).hexdigest()
def load(path):return json.loads(path.read_text())
def blocked(reason):return {"status":"blocked","reason":reason}
def gate(ok,reason):return {"status":"pass"} if ok else {"status":"failed","reason":reason}
def diagnostic_args(r):
    args=r.get("layout",{}).get("cmdline","").split()
    allowed={"console","earlycon","keep_bootcon","loglevel","rdinit","panic","nokaslr","maxcpus","initcall_debug"}
    return [x for x in args if x.split("=",1)[0] not in allowed]
def valid_native(directory,arch,nonce,devices,only_pid1=False):
    if not directory:return blocked("native receipt not provided")
    r=load(directory/"receipt.json");serial=(directory/"serial.log").read_bytes()
    init=build(arch,nonce,devices);rd=archive(init,ARCH[arch])
    mark=(f"TAYF_NATIVE_U6_OK {arch} {nonce} block=pass net=pass" if devices else f"TAYF_NATIVE_PID1 {arch} {nonce}").encode()
    if only_pid1 and devices:mark=b"TAYF_DEVICE_STAGE mount"
    ok=((only_pid1 or r.get("status")=="pass") and r.get("backend")=="tayf-native-independent" and r.get("arch")==arch
        and r.get("kernel_sha256")==KERNELS[arch] and r.get("init_sha256")==sha(init)
        and r.get("initramfs_sha256")==sha(rd) and (directory/"initramfs.cpio").read_bytes()==rd
        and r.get("serial_sha256")==sha(serial) and r.get("serial_bytes")==len(serial)
        and r.get("user_steps",0)>0 and r.get("shutdown") in (("sbi-shutdown","sbi-legacy-shutdown") if arch=="riscv64" else ("psci-system-off",))
        and serial_marker_count(serial,mark)==1 and b"Linux version " in serial and b"Run /init as init process" in serial
        and b"reboot: Power down" in serial and b"Kernel panic - not syncing:" not in serial and (only_pid1 or b"TAYF_NATIVE_FAIL" not in serial))
    if devices and not only_pid1:
        p=r.get("device_proof",{})
        ok=ok and p.get("disk_match") is True and p.get("disk_sha256")==sha(initial_disk()[:512]+written_sector()+initial_disk()[1024:]) and all(p.get(k,0)>=n for k,n in (("read_ops",2),("write_ops",1),("flush_ops",1),("peer_matches",1),("net_tx",1),("net_rx",1)))
    report={**gate(ok,r.get("reason") or "native evidence incomplete"),"steps":r.get("steps"),"user_steps":r.get("user_steps"),"shutdown":r.get("shutdown")}
    extra=diagnostic_args(r)
    if extra:
        report["diagnostic_bootargs"]=extra
        if ok:report.update(status="diagnostic-pass",reason="functional evidence only; nonstandard boot options")
    return report
def pid1_receipt(directory,arch,nonce):
    if not directory:return blocked("native receipt not provided")
    r=load(directory/"receipt.json")
    devices=r.get("init_sha256")==sha(build(arch,nonce,True))
    return valid_native(directory,arch,nonce,devices,only_pid1=True)
def native_device_part(directory,arch,nonce,part):
    if not directory:return blocked("native device receipt not provided")
    r=load(directory/"receipt.json");serial=(directory/"serial.log").read_bytes()
    init=build(arch,nonce,True);rd=archive(init,ARCH[arch]);p=r.get("device_proof",{})
    base=(r.get("backend")=="tayf-native-independent" and r.get("arch")==arch and r.get("kernel_sha256")==KERNELS[arch]
          and r.get("init_sha256")==sha(init) and r.get("initramfs_sha256")==sha(rd)
          and (directory/"initramfs.cpio").read_bytes()==rd and r.get("serial_sha256")==sha(serial)
          and r.get("serial_bytes")==len(serial) and r.get("user_steps",0)>0
          and b"Linux version " in serial and b"Run /init as init process" in serial)
    if part=="block":
        ok=base and serial_marker_count(serial,b"TAYF_DEVICE_STAGE block_verified")==1 and p.get("disk_match") is True and p.get("disk_sha256")==sha(initial_disk()[:512]+written_sector()+initial_disk()[1024:]) and all(p.get(k,0)>=n for k,n in (("read_ops",2),("write_ops",1),("flush_ops",1)))
    elif part=="net":
        mark=f"TAYF_NATIVE_U6_OK {arch} {nonce} block=pass net=pass".encode()
        ok=base and serial_marker_count(serial,mark)==1 and all(p.get(k,0)>=1 for k in ("peer_matches","net_tx","net_rx"))
    else:raise ValueError("device part")
    result={**gate(ok,"Linux device evidence incomplete"),"steps":r.get("steps"),"proof":p}
    extra=diagnostic_args(r)
    if extra:
        result["diagnostic_bootargs"]=extra
        if ok:result.update(status="diagnostic-pass",reason="functional evidence only; diagnostic boot options")
    return result
def qemu_user(path):
    if not path:return blocked("QEMU user comparison not provided")
    r=load(path);a=r.get("arch",{})
    return gate(r.get("cases_per_arch")==64 and set(a)==set(ARCH) and all(v.get("qemu_user",{}).get("status")=="pass" and v["qemu_user"].get("matches")==64 and len(v["qemu_user"].get("sha256",""))==64 and v.get("tayf_vs_independent_integer_reference")==64 and v.get("tayf_native_cpu_matches")==64 for v in a.values()),"QEMU user differential incomplete")
def qemu_system(directory,arch,nonce):
    if not directory:return blocked("QEMU system receipt not provided")
    r=load(directory/"receipt.json");log=(directory/"serial.log").read_bytes();inputs=r.get("inputs",{})
    init=build(arch,nonce,True);rd=archive(init,ARCH[arch])
    mark=f"TAYF_NATIVE_U6_OK {arch} {nonce} block=pass net=pass".encode()
    return gate(r.get("status")=="pass" and r.get("backend")=="external-qemu-tcg" and r.get("native_tayf_cpu") is False and r.get("arch")==arch
                and inputs.get("kernel")==KERNELS[arch] and inputs.get("init")==sha(init) and inputs.get("initramfs")==sha(rd)
                and r.get("exit_code")==0 and r.get("disk_match") is True and r.get("shutdown") is True and r.get("peer",{}).get("received",0)>=1
                and r.get("serial_sha256")==sha(log) and serial_marker_count(log,mark)==1 and b"reboot: Power down" in log
                and (directory/"disk.raw").read_bytes()==initial_disk()[:512]+written_sector()+initial_disk()[1024:],"QEMU system device evidence incomplete")
def competitors(path):
    if not path:return blocked("gem5/GPGPU-Sim receipts not provided")
    r=load(path)
    for k in ("gem5-riscv64","gem5-aarch64","gpgpu-sim"):
        if r.get(k,{}).get("status")!="pass":return blocked(k+": "+r.get(k,{}).get("reason","missing or incomplete result"))
    return gate(all(r[k].get("matches")==8 and len(r[k].get("binary_sha256",""))==64 for k in ("gem5-riscv64","gem5-aarch64")) and r["gpgpu-sim"].get("semantic_outputs")==8 and len(r["gpgpu-sim"].get("raw_log_sha256",""))==64,"gem5/GPGPU-Sim comparison incomplete")
def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--nonce",required=True)
    for n in ("native-rv","native-arm","pid1-rv","pid1-arm","qemu-user","qemu-system-rv","qemu-system-arm","competitors"):p.add_argument("--"+n,type=Path)
    a=p.parse_args()
    if len(a.nonce)!=32 or any(c not in "0123456789abcdef" for c in a.nonce):p.error("nonce")
    functions={
        "native-rv-devices":lambda:valid_native(a.native_rv,"riscv64",a.nonce,True),
        "native-arm-devices":lambda:valid_native(a.native_arm,"aarch64",a.nonce,True),
        "native-rv-pid1":lambda:pid1_receipt(a.pid1_rv or a.native_rv,"riscv64",a.nonce),
        "native-arm-pid1":lambda:pid1_receipt(a.pid1_arm or a.native_arm,"aarch64",a.nonce),
        "native-rv-block":lambda:native_device_part(a.native_rv,"riscv64",a.nonce,"block"),
        "native-rv-net":lambda:native_device_part(a.native_rv,"riscv64",a.nonce,"net"),
        "native-arm-block":lambda:native_device_part(a.native_arm,"aarch64",a.nonce,"block"),
        "native-arm-net":lambda:native_device_part(a.native_arm,"aarch64",a.nonce,"net"),
        "qemu-user":lambda:qemu_user(a.qemu_user),
        "qemu-system-riscv64":lambda:qemu_system(a.qemu_system_rv,"riscv64",a.nonce),
        "qemu-system-aarch64":lambda:qemu_system(a.qemu_system_arm,"aarch64",a.nonce),
        "gem5-gpgpu-sim":lambda:competitors(a.competitors)}
    result={}
    for k,f in functions.items():
        try:result[k]=f()
        except (OSError,ValueError,TypeError,KeyError) as e:result[k]={"status":"failed","reason":str(e)}
    status="pass" if all(v["status"]=="pass" for v in result.values()) else "open"
    print(json.dumps({"schema":"tayf.u6.closure.v1","status":status,"gates":result},sort_keys=True))
    return 0 if status=="pass" else 1 if any(v["status"]=="failed" for v in result.values()) else 77
if __name__=="__main__":raise SystemExit(main())

"""Run a pinned real Linux Image on the independent Tayf CPU, not QEMU."""
import argparse,hashlib,json,secrets,sys
from pathlib import Path
from universal.native_boot import prepare,run
from tools.make_initramfs import build
from tools.native_guest import build as pid1,initial_disk,written_sector,frame
from universal.virtio_net import Net
from universal.native_checkpoint import fingerprint,read_checkpoint,write_checkpoint
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--arch",choices=("riscv64","aarch64"),required=True)
    p.add_argument("--kernel",type=Path,required=True);p.add_argument("--kernel-sha256",required=True)
    p.add_argument("--out",type=Path,required=True);p.add_argument("--ram-mib",type=int,default=128);p.add_argument("--budget",type=int,default=5_000_000);p.add_argument("--nonce",default=None);p.add_argument("--cmdline",default=None);p.add_argument("--progress",action="store_true");p.add_argument("--devices",action="store_true");p.add_argument("--no-translation-cache",action="store_true")
    p.add_argument("--resume",type=Path,help="resume a local checkpoint with identical boot inputs")
    p.add_argument("--checkpoint-every",type=int,default=0,metavar="STEPS",
                   help="atomically replace out/checkpoint.zip at completed instruction boundaries")
    a=p.parse_args()
    if a.resume and not a.nonce:p.error("--resume requires the original --nonce")
    if not 0<=a.checkpoint_every<=500_000_000:p.error("invalid checkpoint interval")
    a.out.mkdir(mode=0o700)
    result={"schema":"tayf.linux.native.v1","arch":a.arch,"backend":"tayf-native-independent","status":"failed","closure":"PID1 only; U6 also requires Linux device acceptance"}
    rc=1
    try:
        if not a.kernel.is_file():result.update(status="blocked",reason="pinned Linux Image unavailable");return 77
        kernel=a.kernel.read_bytes();sha=hashlib.sha256(kernel).hexdigest()
        if sha!=a.kernel_sha256:raise ValueError("Linux Image digest mismatch")
        nonce=a.nonce or secrets.token_hex(16);init=pid1(a.arch,nonce,a.devices);rd=build(init,243 if a.arch=="riscv64" else 183)
        m,layout,dtb=prepare(a.arch,kernel,rd,ram_size=a.ram_mib<<20,budget=a.budget,cmdline=a.cmdline,disk=initial_disk() if a.devices else None)
        m.mem.cache.enabled=not a.no_translation_cache
        (a.out/"initramfs.cpio").write_bytes(rd);(a.out/"board.dtb").write_bytes(dtb)
        result.update(nonce=nonce,devices=a.devices,translation_cache=not a.no_translation_cache,kernel_sha256=sha,init_sha256=hashlib.sha256(init).hexdigest(),initramfs_sha256=hashlib.sha256(rd).hexdigest(),layout=layout)
        def progress(machine):
            (a.out/"serial.log").write_bytes(machine.uart.output)
            if machine.steps%1048576==0:print(f"{a.arch}: {machine.steps} steps PC={machine.pc:#x} serial={len(machine.uart.output)}",file=sys.stderr,flush=True)
        matches=0
        if a.devices:
            result["closure"]="PID1, Linux block and isolated Ethernet"
            peer=Net(bytearray(4096));m.net.connect(peer)
            tx=frame(nonce);rx=frame(nonce,True)
            def service():
                nonlocal matches
                if peer.frames:
                    data=peer.frames.pop(0)
                    if data==tx:
                        matches+=1;m.net.receive(rx)
                        if m.net.status&15==15 and m.net.queues[0]["ready"]:m.net.process(0)
            mark=f"TAYF_NATIVE_U6_OK {a.arch} {nonce} block=pass net=pass"
        else:mark=f"TAYF_NATIVE_PID1 {a.arch} {nonce}"
        resume=None
        save=None
        if a.resume or a.checkpoint_every:
            identity={k:result[k] for k in ("arch","nonce","devices","translation_cache",
                                           "kernel_sha256","init_sha256","initramfs_sha256","layout")}
            identity["engine_sha256"]=fingerprint(Path(__file__).resolve().parents[1])
            if a.resume:
                resume,matches=read_checkpoint(a.resume,m,a.arch,identity)
                with a.resume.open("rb") as f:
                    result.update(resumed_from_steps=m.steps,checkpoint_input_sha256=hashlib.file_digest(f,"sha256").hexdigest())
            if a.checkpoint_every:
                def save(machine,state):
                    write_checkpoint(a.out/"checkpoint.zip",machine,a.arch,identity,state,matches)
                    result["last_checkpoint_steps"]=machine.steps
                    print(f"{a.arch}: checkpoint at {machine.steps} steps",file=sys.stderr,flush=True)
        result.update(run(m,a.arch,require_marker=mark.encode(),pid1_marker=b"TAYF_DEVICE_STAGE mount" if a.devices else mark.encode(),progress=progress if a.progress else None,service=service if a.devices else None,
                          resume=resume,checkpoint=save,checkpoint_interval=a.checkpoint_every))
        if a.devices:
            expected=initial_disk()[:512]+written_sector()+initial_disk()[1024:]
            proof={"disk_match":m.block.disk==expected,"disk_sha256":hashlib.sha256(m.block.disk).hexdigest(),"read_ops":m.block.total_reads,"write_ops":m.block.total_writes,"flush_ops":m.block.total_flushes,"peer_matches":matches,"net_tx":m.net.total_tx,"net_rx":m.net.total_rx}
            result["device_proof"]=proof
            if not(proof["disk_match"] and proof["read_ops"]>=2 and proof["write_ops"]>=1 and proof["flush_ops"]>=1 and matches>=1 and proof["net_tx"]>=1 and proof["net_rx"]>=1):
                result.update(status="failed",reason=result.get("reason") or "independent device proof incomplete")
        (a.out/"serial.log").write_bytes(m.uart.output)
        if result["status"]=="pass":rc=0
    except (ValueError,OSError) as e:result["reason"]=str(e)
    finally:
        (a.out/"receipt.json").write_text(json.dumps(result,sort_keys=True)+"\n")
        print(json.dumps(result,sort_keys=True))
    return rc
if __name__=="__main__":raise SystemExit(main())

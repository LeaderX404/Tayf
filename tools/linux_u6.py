"""Real Linux PID1 + block/net gate, explicitly using the external QEMU-TCG backend.
No downloads or host networking. A local socketpair is an isolated Ethernet peer.
Never labels QEMU's CPU/devices as Tayf's independent reference models.
"""
import argparse,hashlib,json,os,secrets,shutil,socket,struct,subprocess,threading,datetime
from pathlib import Path
try:
    from .make_initramfs import build
except ImportError:
    from make_initramfs import build
ARCH={"aarch64":(183,"ttyAMA0","cortex-a72"),"riscv64":(243,"ttyS0","rv64")}
def digest(p):
    with p.open("rb") as f:return hashlib.file_digest(f,"sha256").hexdigest()
def exact(p,want):
    if not p.is_file() or len(want)!=64 or digest(p)!=want:raise ValueError("untrusted or mismatched input: "+str(p))
def frame(nonce,reply=False):
    local=bytes.fromhex("525400123456");peer=bytes.fromhex("020000000002")
    return (local+peer if reply else peer+local)+b"\x88\xb5"+nonce.encode()+bytes([2 if reply else 1])+bytes(13)
def ethernet(sock,nonce,state):
    def read(n):
        b=bytearray()
        while len(b)<n:
            part=sock.recv(n-len(b))
            if not part:raise EOFError
            b.extend(part)
        return bytes(b)
    with sock:
        sock.settimeout(120)
        try:
            for _ in range(512):
                n=struct.unpack(">I",read(4))[0]
                if not 14<=n<=65536:raise ValueError("QEMU Ethernet frame length")
                data=read(n)
                if data==frame(nonce):
                    reply=frame(nonce,True);sock.sendall(struct.pack(">I",len(reply))+reply)
                    state["received"]+=1
        except (OSError,EOFError):pass
        except ValueError as e:state["error"]=str(e)
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--arch",choices=ARCH,required=True)
    for name in ("kernel","init","out"):p.add_argument("--"+name,type=Path,required=True)
    for name in ("kernel-sha256","init-sha256"):p.add_argument("--"+name,required=True)
    p.add_argument("--qemu");p.add_argument("--firmware",type=Path);p.add_argument("--firmware-sha256")
    p.add_argument("--timeout",type=int,default=120)
    a=p.parse_args()
    if not 10<=a.timeout<=300:p.error("timeout range 10..300")
    out=a.out.resolve();out.mkdir(mode=0o700)
    result={"schema":"tayf.linux.u6.v1","arch":a.arch,"backend":"external-qemu-tcg","native_tayf_cpu":False,"status":"failed"}
    rc=1
    try:
        q=shutil.which(a.qemu or "qemu-system-"+a.arch)
        if not q:
            result.update(status="blocked",reason="QEMU executable unavailable");rc=77;return rc
        kernel,init=a.kernel.resolve(),a.init.resolve()
        exact(kernel,a.kernel_sha256);exact(init,a.init_sha256)
        result["inputs"]={"kernel":a.kernel_sha256,"init":a.init_sha256,"qemu":digest(Path(q).resolve())}
        if a.arch=="riscv64":
            if not a.firmware or not a.firmware_sha256:raise ValueError("RISC-V requires pinned OpenSBI firmware")
            exact(a.firmware,a.firmware_sha256);result["inputs"]["firmware"]=a.firmware_sha256
        elif a.firmware or a.firmware_sha256:raise ValueError("unexpected ARM firmware")
        result["qemu_version"]=subprocess.check_output([q,"--version"],text=True,timeout=5).splitlines()[0]
        nonce=secrets.token_hex(16);machine,console,cpu=ARCH[a.arch]
        rd=out/"initramfs.cpio";rd.write_bytes(build(init.read_bytes(),machine));result["inputs"]["initramfs"]=digest(rd)
        disk=out/"disk.raw";initial=bytes((i*73+31)&255 for i in range(512))+bytes(512*2047);disk.write_bytes(initial)
        expected=initial[:512]+bytes((i*17+93)&255 for i in range(512))+initial[1024:]
        host,guest=socket.socketpair();peer={"received":0};worker=threading.Thread(target=ethernet,args=(host,nonce,peer),daemon=True);worker.start()
        cmd=[q,"-machine","virt","-accel","tcg","-cpu",cpu,"-m","512","-smp","1","-nodefaults","-display","none","-monitor","none","-serial","stdio","-no-reboot","-kernel",str(kernel),"-initrd",str(rd),"-append",f"console={console} rdinit=/init panic=0 tayf_nonce={nonce}","-global","virtio-mmio.force-legacy=false",
             "-blockdev",json.dumps({"driver":"raw","file":{"driver":"file","filename":str(disk)},"node-name":"disk"}),"-device","virtio-blk-device,drive=disk","-netdev",f"socket,id=net,fd={guest.fileno()}","-device","virtio-net-device,netdev=net,mac=52:54:00:12:34:56"]
        if a.firmware:cmd+=["-bios",str(a.firmware.resolve())]
        try:
            with (out/"serial.log").open("xb") as stdout,(out/"stderr.log").open("xb") as stderr:
                proc=subprocess.Popen(cmd,stdout=stdout,stderr=stderr,pass_fds=(guest.fileno(),))
                guest.close()
                try:code=proc.wait(timeout=a.timeout)
                except subprocess.TimeoutExpired:proc.kill();proc.wait();raise ValueError("Linux boot timed out")
        finally:
            guest.close()
            try:host.shutdown(socket.SHUT_RDWR)
            except OSError:pass
            worker.join(timeout=2);host.close()
        serial=(out/"serial.log").read_bytes()
        mark=f"TAYF_U6_OK {a.arch} {nonce} block=pass net=pass".encode()
        result.update(exit_code=code,marker_count=serial.splitlines().count(mark),peer=peer,serial_sha256=digest(out/"serial.log"),disk_sha256=digest(disk))
        if code or result["marker_count"]!=1 or not peer["received"] or peer.get("error") or disk.read_bytes()!=expected or b"TAYF_U6_FAIL" in serial:raise ValueError("Linux PID1/device evidence mismatch")
        exact(kernel,a.kernel_sha256);exact(init,a.init_sha256)
        if a.firmware:exact(a.firmware,a.firmware_sha256)
        result["status"]="pass";rc=0
    except (OSError,ValueError,subprocess.SubprocessError) as e:result["reason"]=str(e)
    finally:
        (out/"receipt.json").write_text(json.dumps(result,sort_keys=True)+"\n");print(json.dumps(result,sort_keys=True))
    return rc
if __name__=="__main__":raise SystemExit(main())

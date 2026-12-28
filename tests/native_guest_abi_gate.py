"""Execute direct-open ELF probes against actual QEMU user-mode Linux ABIs."""
import argparse,hashlib,json,os,subprocess,tempfile
from pathlib import Path
from tools.native_guest import Assembler,direct_open_flags

def elf(arch,path,flags):
    a=Assembler(arch)
    name=a.obj(os.fsencode(path)+b"\0")
    a.call(56,-100,name,flags,0);a.nonnegative()
    a.call(93,0);a.jump("halt")
    a.label("fail");a.call(93,1)
    a.label("halt");a.jump("halt")
    return a.finish()

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--qemu-arm",type=Path,required=True);p.add_argument("--qemu-rv",type=Path,required=True)
    a=p.parse_args();results={}
    with tempfile.TemporaryDirectory() as t:
        d=Path(t);data=d/"regular-file";data.write_bytes(bytes(4096))
        for arch,engine in (("aarch64",a.qemu_arm),("riscv64",a.qemu_rv)):
            expected=direct_open_flags(arch);wrong=0x4002 if arch=="aarch64" else 0x10002
            r={}
            # On both architectures the correct flag must successfully open a
            # regular file. ARM64's historical wrong flag is O_DIRECTORY.
            for name,flag in (("correct",expected),("other_arch",wrong)):
                f=d/f"{arch}-{name}.elf";f.write_bytes(elf(arch,data,flag));f.chmod(0o700)
                x=subprocess.run([str(engine.resolve()),str(f)],capture_output=True,timeout=10)
                r[name]={"flags":hex(flag),"exit_code":x.returncode}
            if r["correct"]["exit_code"]!=0 or r["other_arch"]["exit_code"]!=1:
                raise AssertionError((arch,r))
            results[arch]={"engine_sha256":hashlib.sha256(engine.read_bytes()).hexdigest(),**r}
    print(json.dumps({"schema":"tayf.native.guest-direct-open-abi.v1","status":"pass","scope":"user-mode openat flag ABI; not system VirtIO acceptance","results":results},sort_keys=True))

if __name__=="__main__":main()

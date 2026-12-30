"""Direct guest ELF/disk/frame/ABI comparisons against independent Python oracle."""
import argparse,random,subprocess,tempfile,os
from pathlib import Path
import native_guest_reference as ref
from burhan_native_guest import ref_open

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--worker",type=Path,required=True)
    a=p.parse_args();worker=a.worker.resolve()
    rng=random.Random(0x4755455354)
    nonces=["0"*32,"f"*32,"0123456789abcdef"*2,"a"*32]+[rng.randbytes(16).hex() for _ in range(12)]
    count=0
    def check(argv,want):
        nonlocal count
        got=subprocess.run([worker,*argv],capture_output=True,timeout=30)
        if want is None:
            assert got.returncode!=0 and not got.stdout,(argv,got.stderr)
        else:
            assert got.returncode==0 and not got.stderr and got.stdout==want,(argv,got.stderr)
        count+=1
    with tempfile.TemporaryDirectory() as t:
        d=Path(t);raw=d/"مدخل ثنائي"
        for arch in ("riscv64","aarch64"):
            for nonce in nonces:
                for devices in (False,True):
                    check(["build",arch,nonce,str(int(devices))],ref.build(arch,nonce,devices))
            check(["flags",arch],f"{ref.direct_open_flags(arch)}\n".encode())
            for path in (b"/tmp/data",b"/dev/vda",b"a"*4096,b"\xff\x80a"):
                raw.write_bytes(path)
                for flags in (0,0x10002,0x4002,-1,0xffffffff):
                    check(["open",arch,raw,str(flags)],ref_open(arch,path,flags))
        for nonce in nonces+["","برهان","\n\0","x"*4096]:
            for reply in (False,True):
                raw.write_bytes(nonce.encode())
                args=["frame",raw,str(int(reply))] if nonce else ["frame-empty",str(int(reply))]
                check(args,ref.frame(nonce,reply))
        check(["disk"],ref.initial_disk())
        check(["sector"],ref.written_sector())
        for path in (b"",b"\0",b"a"*4097):
            raw.write_bytes(path)
            check(["open","aarch64",raw,"0"],None)
        raw.write_bytes(b"a")
        bad=[[],["build"],["build","x86_64","a"*32,"0"],["build","aarch64","a"*31,"0"],["build","aarch64","A"*32,"0"],["build","aarch64","a"*32,"2"],["build","aarch64","ب"*32,"0"],["open","aarch64",raw,"4294967296"],["frame",raw,"2"],["frame",raw,"01"],["frame-empty","2"],["frame-empty","1","extra"],["flags","x86_64"],["unknown"],["disk","extra"],["sector","extra"]]
        for args in bad:check(args,None)
        os.mkfifo(d/"fifo")
        for path in (d/"fifo",d/"missing",d,Path("/dev/null")):
            check(["open","riscv64",path,"0"],None)
            check(["frame",path,"0"],None)
    print(f"TAYF_NATIVE_GUEST_BINARY={count}/{count}; independent ELF ABI, frame, disk and rejection")
if __name__=="__main__":main()

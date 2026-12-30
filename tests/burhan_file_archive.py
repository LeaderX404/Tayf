"""Direct binary archive CLI qualification against an independent CPIO reference."""
import os
import random
import subprocess
import tempfile
from pathlib import Path
from burhan_initramfs import elf
from initramfs_reference import build as reference

def main():
    import argparse
    p=argparse.ArgumentParser()
    p.add_argument("--worker", type=Path, required=True)
    args=p.parse_args()
    worker=args.worker.resolve()
    rng=random.Random(234)
    count=0
    with tempfile.TemporaryDirectory() as t:
        d=Path(t)
        f=d/"مدخل ملف"
        for machine in (183,243):
            cases=[elf(machine,[1]),elf(machine,[0,1,0],512),
                   elf(machine,[0]*4095+[1]),elf(machine,[0]*65534+[1]),
                   elf(machine,[1])+rng.randbytes(3*1024*1024),
                   elf(machine,[1])+rng.randbytes(4194304-120),
                   elf(machine,[1,2]),elf(machine,[1,3]),
                   elf(machine,[0]),b"",b"\0"*64,elf(62,[1]),elf(machine,[1])[:-1]]
            for i in range(40):
                b=bytearray(elf(machine,[rng.choice([0,1,2,3,4,7,0x6474e551]) for _ in range(rng.randrange(1,15))],rng.choice([64,128,512])))
                if i%3==0:b[rng.choice([16,18,32,36,54,56])]^=1
                cases.append(bytes(b))
            for b in cases:
                f.write_bytes(b)
                try:
                    expected=reference(b,machine)
                    if len(expected)>4194304: expected=None
                except ValueError: expected=None
                got=subprocess.run([worker,f,str(machine)],capture_output=True,timeout=90)
                if expected is None:
                    assert got.returncode!=0 and not got.stdout,(machine,len(b),got.stderr)
                else:
                    assert got.returncode==0 and not got.stderr and got.stdout==expected,(machine,len(b),got.returncode,got.stderr[:300])
                count+=1
        os.mkfifo(d/"fifo")
        for path in (d/"missing",d,d/"fifo",Path("/dev/null")):
            got=subprocess.run([worker,path,"183"],capture_output=True,timeout=5)
            assert got.returncode!=0 and not got.stdout
            count+=1
        for argv in ([],[f],[f,"62"],[f,"183","extra"]):
            got=subprocess.run([worker,*argv],capture_output=True,timeout=5)
            assert got.returncode!=0 and not got.stdout
            count+=1
    print(f"TAYF_NATIVE_BINARY_ARCHIVE={count}/{count}; exact newc and fail-closed validation")
if __name__=="__main__":main()

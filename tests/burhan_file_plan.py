"""Differential CLI for native binary-file planning; no positive KVM claim."""
import os, random, subprocess, tempfile
from pathlib import Path
from test_boot_plan import header,fdt

ROOT=Path(__file__).resolve().parents[1]
def main():
    rng=random.Random(0x46494c45)
    with tempfile.TemporaryDirectory() as d:
        d=Path(d);image=d/"Image";dtb=d/"board.dtb";rd=d/"initrd"
        count=0
        def compare(args):
            nonlocal count
            old=subprocess.run([ROOT/"build/tayf","plan",*args],capture_output=True,timeout=15)
            new=subprocess.run([ROOT/"build/tayf-plan-files",*args],capture_output=True,timeout=15)
            assert new.returncode==old.returncode,(args,old,new)
            assert new.stdout==old.stdout,(args,old,new)
            if new.returncode:assert new.returncode==1 and not new.stdout
            else:assert not new.stderr
            count+=1
        def fixture(h,tree,ib=64,rb=0):
            image.write_bytes(h)
            with image.open("r+b") as f:f.truncate(ib)
            dtb.write_bytes(tree)
            rd.write_bytes(b"")
            with rd.open("r+b") as f:f.truncate(rb)
            compare([image,dtb,*([rd] if rb else [])])
        for offset in (0,4,0x80000,0x200000,0x10000000-4,2,2**64-4):
            for effective in (0,64,0x300000,0x10000000,2**64-1):
                for flags in (0,2,14,15):
                    fixture(header(offset,effective,flags),fdt(),rb=4096)
        for kw in (dict(version=16),dict(total=73),dict(reserve_at=44),
                   dict(tree_bytes=20),dict(strings_at=55),dict(strings_bytes=1),
                   dict(tree_at=0xfffffffc)):
            fixture(header(),fdt(**kw))
        for _ in range(50):
            fixture(header(rng.randrange(0x10000000)//4*4,rng.randrange(64,0x10000000),2*rng.randrange(8)),
                    fdt(),rng.choice((64,65,6<<20)),rng.choice((0,1,1<<20)))
        fixture(header(),fdt(),63)
        fixture(header(),fdt()[:39])
        fixture(header(magic=0),fdt())
        fixture(header(),fdt(),6<<20,1<<20)
        rd.write_bytes(b"")
        compare([image,dtb,rd])
        compare([d/"absent",dtb])
        compare([d,dtb])
        fifo=d/"fifo";os.mkfifo(fifo)
        compare([fifo,dtb])
        print(f"TAYF_NATIVE_FILE_PLAN={count}/{count} C CLI parity")
if __name__=="__main__":main()

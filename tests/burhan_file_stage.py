"""Check raw staging bytes and untouched RAM, not KVM execution."""
import os, tempfile, subprocess, random
from pathlib import Path
from test_boot_plan import header, fdt
ROOT=Path(__file__).resolve().parents[1]
def main():
    with tempfile.TemporaryDirectory() as d:
        d=Path(d);image=d/"Image";dtb=d/"dtb";rd=d/"initrd"
        rng=random.Random(0x53544147)
        count=0;compared=0
        def check_stage(im,tree,init):
            nonlocal count,compared
            image.write_bytes(im);dtb.write_bytes(tree)
            args=[image,dtb]
            if init is not None:
                rd.write_bytes(init);args.append(rd)
            old=subprocess.run([ROOT/"build/tayf","stage",*args],capture_output=True,timeout=15)
            new=subprocess.run([ROOT/"build/tayf-stage-files",*args],capture_output=True,timeout=60)
            assert (old.returncode,old.stdout)==(new.returncode,new.stdout),(old,new)
            count+=1
            if old.returncode:return
            plan=subprocess.check_output([ROOT/"build/tayf","plan",*args],text=True)
            p=dict(x.split("=") for x in plan.splitlines())
            base=int(p["ram_base"],16)
            regions=[(int(p["image_pc"],16)-base,im),(int(p["x0_dtb"],16)-base,tree)]
            if init is not None:regions.append((int(p["initrd_start"],16)-base,init))
            # Entire source payload plus zero-filled holes around each region.
            probes=[]
            for off,data in regions:
                for i in range(0,len(data),4096):
                    probes.append((off+i,data[i:i+4096]))
                if off>0:probes.append((off-1,b"\0"))
                end=off+len(data)
                probes.append((end,b"\0"*min(32,(256<<20)-end)))
            probes.append(((256<<20)-32,bytes(32)))
            wire=str(len(probes))+"\n"+"".join(f"{off},{len(v)}\n" for off,v in probes)
            got=subprocess.run([ROOT/"build/test-stage-files",*args],input=wire,text=True,
                               capture_output=True,timeout=120)
            assert got.returncode==0,(got.returncode,got.stderr,got.stdout[-128:])
            assert len(got.stdout.splitlines())==len(probes)
            for line,(off,want) in zip(got.stdout.splitlines(),probes):
                actual=bytes.fromhex(line)
                assert actual==want,(off,len(want))
                compared+=len(want)
        check_stage(header()+b"tail",fdt(),None)
        check_stage(header()+b"tail",fdt(),b"test")
        # 1 MiB-plus data, including arbitrary non-UTF8, and crossing transfer boundaries.
        check_stage(header()+rng.randbytes(1<<20),fdt(),rng.randbytes((1<<18)+17))
        check_stage(header(magic=0),fdt(),None)
        check_stage(header(),fdt(version=16),None)
        check_stage(header(),fdt(),b"")
        fifo=d/"fifo";os.mkfifo(fifo)
        for bad in (fifo,d,d/"missing"):
            new=subprocess.run([ROOT/"build/tayf-stage-files",bad,dtb],capture_output=True,timeout=3)
            assert new.returncode==1 and not new.stdout
            count+=1
        print(f"TAYF_NATIVE_FILE_STAGE={count}/{count}; {compared} bytes exact; no hardware claim")
if __name__=="__main__":main()

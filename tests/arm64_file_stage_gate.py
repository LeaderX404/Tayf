"""Native worker smoke on ARM64, independent expected layout and bytes."""
import random, subprocess, tempfile
from pathlib import Path
from test_boot_plan import header,fdt

ROOT=Path(__file__).resolve().parents[1]
def main():
    with tempfile.TemporaryDirectory() as d:
        d=Path(d);image=d/"Image";dtb=d/"board.dtb";rd=d/"initrd"
        rng=random.Random(0x41524d)
        im=header()+rng.randbytes(1<<20);tree=fdt();init=rng.randbytes((1<<18)+17)
        image.write_bytes(im);dtb.write_bytes(tree);rd.write_bytes(init)
        args=[image,dtb,rd]
        plan=subprocess.check_output([ROOT/"build/tayf-plan-files",*args],text=True)
        p=dict(s.split("=") for s in plan.splitlines())
        assert p=={"ram_base":"0x40000000","ram_bytes":"268435456","image_pc":"0x40080000",
            "image_file_bytes":str(len(im)),"image_reserved_bytes":"3145728",
            "x0_dtb":"0x40400000","dtb_bytes":str(len(tree)),
            "x1":"0","x2":"0","x3":"0","initrd_start":"0x40600000","initrd_end":hex(0x40600000+len(init))},p
        assert subprocess.check_output([ROOT/"build/tayf-stage-files",*args])==b"TAYF_FILES_STAGED\n"
        probes=[]
        for addr,data in ((0x80000,im),(0x400000,tree),(0x600000,init)):
            probes.extend((addr+i,data[i:i+4096]) for i in range(0,len(data),4096))
            probes.extend(((addr-1,b"\0"),(addr+len(data),bytes(32))))
        probes.append(((256<<20)-32,bytes(32)))
        wire=str(len(probes))+"\n"+"".join(f"{a},{len(b)}\n" for a,b in probes)
        output=subprocess.check_output([ROOT/"build/test-stage-files",*args],input=wire,text=True,timeout=120)
        assert [bytes.fromhex(s) for s in output.splitlines()]==[b for a,b in probes]
        print(f"TAYF_NATIVE_ARM64_FILE_STAGE={sum(len(b) for a,b in probes)} exact bytes")
if __name__=="__main__":main()

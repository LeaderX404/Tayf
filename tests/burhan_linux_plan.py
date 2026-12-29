"""Differential gate for original Linux Image validation, layout and FDT bytes."""
import random,struct
from universal.linux_plan import image_info,plan
from universal.native_boot import prepare
from linux_plan_reference import image_info as reference_info,plan as reference_plan

def image(arch,offset=0,size=4096,flags=0,actual=64,magic=None):
    b=bytearray(max(64,actual))
    struct.pack_into("<QQQ",b,8,offset,size,flags)
    b[56:60]=magic or (b"RSC\x05" if arch=="riscv64" else b"ARM\x64")
    return bytes(b[:actual])

def outcome(fn,*args):
    try:return fn(*args)
    except ValueError:return None

def main():
    rng=random.Random(0x464454)
    headers=plans=loads=0
    for arch in ("riscv64","aarch64"):
        quantum=2097152 if arch=="riscv64" else 4096
        valid=[]
        for i in range(80):
            actual=rng.randint(64,4096)
            k=image(arch,quantum*rng.randrange(0,50),rng.randint(actual,8<<20),0 if arch=="riscv64" else rng.choice([0,2,8,1<<63,0x100000002]),actual)
            valid.append(k)
            assert image_info(arch,k)==reference_info(arch,k)
            headers+=1
        invalid=[b"",b"\0"*63,b"\0"*64,image(arch,magic=b"BAD!"),image(arch,size=63),image(arch,size=0),image(arch,actual=4096,size=4095),image(arch,size=(512<<20)+1),image(arch,size=1<<63),image(arch,offset=1),image(arch,offset=1<<63),image(arch,offset=(256<<20)+quantum),image(arch,flags=1),image(arch,flags=4),image(arch,flags=6)]
        if arch=="riscv64":invalid.extend([image(arch,flags=8),image(arch,flags=1<<63)])
        for k in invalid:
            assert outcome(image_info,arch,k)==outcome(reference_info,arch,k)==None,(arch,k[:64].hex())
            headers+=1
        for i,k in enumerate(valid):
            ram=rng.choice([8<<20,32<<20,128<<20,256<<20,512<<20])
            rd=b"r"*rng.randint(1,32768)
            cmd=rng.choice([None,"","console=test quiet",r"root=/dev/vda test=[]{}!@#$%^&*()_+\|;:~?<>,'"+'"', "x"*4096, "x\x00", "ع", "x"*4097])
            disk=None if i%2 else b"disk"
            args=(arch,k,rd,ram,disk,cmd)
            got=outcome(plan,*args);want=outcome(reference_plan,*args)
            assert got==want,(arch,i,ram,cmd[:30] if cmd is not None else None, None if got is None else got[:5], None if want is None else want[:5])
            plans+=1
        # Explicit boundaries and all four board variants; independently load a
        # synthetic header into the original machine, not a Linux boot receipt.
        for disk in (None,bytes(512)):
            for cmd in (None,"","a"*4096):
                k=image(arch)
                rd=b"initramfs witness"
                a=(arch,k,rd,8<<20,disk,cmd)
                assert plan(*a)==reference_plan(*a)
                plans+=1
                m,layout,dtb=prepare(arch,k,rd,ram_size=8<<20,disk=disk,cmdline=cmd,budget=1)
                e,r,d,s,c,b=reference_plan(*a)
                assert (m.pc,layout["initramfs_address"],layout["dtb_address"],layout["kernel_effective_size"],layout["cmdline"],dtb)==(e,r,d,s,c,b)
                assert m.mem.data[e-m.mem.base:e-m.mem.base+len(k)]==k
                assert m.mem.data[r-m.mem.base:r-m.mem.base+len(rd)]==rd
                assert m.mem.data[d-m.mem.base:d-m.mem.base+len(b)]==b
                assert (m.regs[10:12]==[0,d] if arch=="riscv64" else m.x[:4]==[d,0,0,0])
                loads+=1
        for ram,rd in ((4096,b"x"),(8<<20,b""),(8193,b"x"),(513<<20,b"x"),(8<<20,b"x"*((32<<20)+1))):
            a=(arch,image(arch),rd,ram,None,None)
            assert outcome(plan,*a)==outcome(reference_plan,*a)==None
            plans+=1
    print(f"TAYF_LINUX_IMAGE={headers}/{headers} header comparisons; TAYF_LINUX_PLAN={plans}/{plans} full layout/FDT comparisons; TAYF_LINUX_LOAD={loads}/{loads} synthetic guest loads")
if __name__=="__main__":main()

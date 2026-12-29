"""Byte-exact native CPIO and static ELF64 differential tests."""
import random,struct,stat
from tools.make_initramfs import build,entry
from tools.native_pid1 import build as pid1
from tools.native_guest import build as guest
from initramfs_reference import build as reference,entry as reference_entry
def elf(machine,kinds,off=64):
    ident=b"\x7fELF\x02\x01\x01"+bytes(9)
    body=struct.pack("<HHIQQQIHHHHHH",2,machine,1,0,off,0,0,64,56,len(kinds),0,0,0)
    return (ident+body).ljust(off,b"\0")+b"".join(struct.pack("<I",k)+bytes(52) for k in kinds)
def value(fn,*args):
    try:return fn(*args)
    except ValueError:return None
def main():
    rng=random.Random(0x4350494f);entries=archives=0
    for i in range(120):
        mode=rng.choice([0,stat.S_IFDIR,stat.S_IFREG,stat.S_IFCHR,stat.S_IFBLK,stat.S_IFLNK])|rng.randrange(512)
        name=rng.choice(["","dev/foo","z"*4096,"punct!a,b;c?[]","./init","dir/a"])
        payload=rng.randbytes(rng.randrange(4096))
        args=(name,rng.getrandbits(32),mode,payload,(rng.getrandbits(32),rng.getrandbits(32)))
        assert entry(*args)==reference_entry(*args)
        entries+=1
    for arch,m in (("riscv64",243),("aarch64",183)):
        inputs=[pid1(arch,"a"*32),guest(arch,"b"*32,False),guest(arch,"c"*32,True),elf(m,[1]),elf(m,[0,1,0],128),elf(m,[0]*4095+[1]),elf(m,[0]*65534+[1]),elf(m,[1,2]),elf(m,[1,3]),elf(m,[0]),b"",b"\0"*64,elf(62,[1]),elf(m,[1])[:-1]]
        for i in range(80):
            k=elf(m,[rng.choice([0,1,2,3,4,7,0x6474e551]) for _ in range(rng.randrange(1,15))],rng.choice([64,128,512]))
            b=bytearray(k)
            if i%3==0:
                f=rng.choice([16,18,32,36,54,56]);b[f]^=1
            inputs.append(bytes(b))
        for b in inputs:
            got=value(build,b,m);want=value(reference,b,m)
            assert got==want,(arch,len(b),b[:64].hex(),got is None,want is None)
            archives+=1
    print(f"TAYF_NATIVE_NEWC={entries}/{entries} entries; TAYF_NATIVE_INITRAMFS={archives}/{archives} static ELF/archive comparisons")
if __name__=="__main__":main()

"""Native file-to-FDT comparison against independent board/layout oracles."""
import argparse,os,random,subprocess,tempfile,struct
from pathlib import Path
from test_boot_plan import header
from board_reference import build as reference
from test_board import parse

def expected(image, size):
    if len(image)<64 or len(image)>268435456 or (size is not None and not 0<size<=268435456):
        return None
    off,effective,flags=struct.unpack_from("<QQQ",image,8)
    if (struct.unpack_from("<I",image,56)[0]!=0x644D5241 or off%4 or off>=268435456
        or effective<64 or flags>14 or flags%2 or max(len(image),effective)>268435456-off):
        return None
    align=lambda n:(n+2097151)//2097152*2097152
    initial=reference((0,0) if size is not None else None)
    dtb=align(off+max(len(image),effective))
    if dtb>=268435456 or len(initial)>268435456-dtb:return None
    rd=align(dtb+len(initial))
    if size is not None and (rd>=268435456 or size>268435456-rd):return None
    return reference(None if size is None else (0x40000000+rd,0x40000000+rd+size))

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--worker",type=Path,required=True)
    p.add_argument("--c-oracle",type=Path)
    a=p.parse_args()
    worker=a.worker.resolve()
    rng=random.Random(0x4b564d)
    with tempfile.TemporaryDirectory() as t:
        d=Path(t);im=d/"صورة Linux";rd=d/"تهيئة";out=d/"board"
        n=0
        cases=[(header(),None),(header(),b"x"),(header()+rng.randbytes(262144),rng.randbytes(2097153)),(header(magic=0),None),(bytes(63),None),(header(),b""),(header(offset=268435456-64,effective=64),None),(header(offset=0,effective=268435456-2097152),b"x")]
        for i in range(90):
            off=rng.choice([0,4,0x80000,1,0x10000000,0x100000000])
            eff=rng.choice([0,64,0x300000,0x10000000,0x100000000])
            flags=rng.choice([0,2,14,3,16,0x100000000])
            cases.append((header(off,eff,flags)+rng.randbytes(rng.randrange(512)),rng.choice([None,b"x",b""])))
        for image,init in cases:
            im.write_bytes(image)
            argv=[worker,im]
            if init is not None:rd.write_bytes(init);argv.append(rd)
            want=expected(image,None if init is None else len(init))
            r=subprocess.run(argv,capture_output=True,timeout=15)
            if want is None:
                assert r.returncode and not r.stdout,(image[:64].hex(),r.stderr)
            else:
                assert r.returncode==0 and not r.stderr and r.stdout==want,(image[:64].hex(),r.stderr)
                parse(r.stdout)
                if a.c_oracle:
                    out.write_bytes(r.stdout)
                    c=subprocess.run([a.c_oracle.resolve(),"plan",im,out,*([rd] if init is not None else [])],capture_output=True,timeout=5)
                    assert c.returncode==0,c.stderr
            n+=1
        im.write_bytes(header())
        os.mkfifo(d/"fifo")
        for bad in (d/"missing",d,d/"fifo",Path("/dev/null")):
            for argv in ([worker,bad],[worker,im,bad]):
                r=subprocess.run(argv,capture_output=True,timeout=5)
                assert r.returncode and not r.stdout
                n+=1
        for argv in ([worker],[worker,im,rd,"extra"]):
            r=subprocess.run(argv,capture_output=True,timeout=5)
            assert r.returncode and not r.stdout
            n+=1
    print(f"TAYF_NATIVE_BINARY_BOARD={n}/{n}; independent exact FDT/layout and fail-closed")
if __name__=="__main__":main()

"""Host-independent KVM planning and UART/marker parity against original C."""
import argparse
import ctypes
import hashlib
import random
import subprocess
import tempfile
from pathlib import Path

from burhan_devices import ROOT, SEED_SHA256, pair
from test_boot_plan import header, fdt

class UART(ctypes.Structure):
    _fields_=[(x,ctypes.c_uint8) for x in ("ier","lcr","mcr","scr","dll","dlm")]

def test(exe,d):
    rng=random.Random(0x4b564d)
    rows=[];expected=[]
    def add(row,want):rows.append(row);expected.append(want)
    image,dtb,initrd=[d/x for x in ("Image","dtb","initrd")]
    def plan(h,tree,ib=64,db=72,rd=0):
        def write(path,data,size):
            with path.open("wb") as f:
                f.write(data)
                f.truncate(size)
        write(image,h,ib);write(dtb,tree,db);write(initrd,b"",rd)
        p=subprocess.run([ROOT/"build/tayf","plan",image,dtb,*([initrd] if rd else [])],text=True,capture_output=True,timeout=3)
        if p.returncode==0:
            got=dict(s.split("=") for s in p.stdout.splitlines())
            want=[1,int(got["image_pc"],16),int(got["image_reserved_bytes"]),int(got["x0_dtb"],16),
                  int(got["initrd_start"],16) if rd else (int(got["x0_dtb"],16)+db+2097151)//2097152*2097152]
        else:
            assert p.returncode==1,p
            want=[0]
        add(f"0,{ib},{db},{rd}\n{h[:min(ib,64)].hex()}\n{tree[:min(db,40)].hex()}",want)
    for offset in (0,4,0x80000,0x200000,0x10000000-4,2,2**64-4):
        for effective in (0,64,0x300000,0x10000000,2**64-1):
            for flags in (0,2,14,15):
                plan(header(offset,effective,flags),fdt(),rd=4096)
    for kw in (dict(version=16),dict(total=73),dict(reserve_at=44),dict(tree_bytes=20),dict(strings_at=55),
               dict(strings_bytes=1),dict(tree_at=0xfffffffc),dict(tree_at=56,strings_at=72,strings_bytes=0)):
        plan(header(),fdt(**kw))
    for _ in range(180):
        offset=rng.randrange(0x10000000)//4*4
        effective=rng.randrange(64,0x10000000)
        filesz=rng.choice((64,65,2**22,2**26))
        rd=rng.choice((0,1,2**20,2**28))
        plan(header(offset,effective,2*rng.randrange(8)),fdt(),filesz,72,rd)
    plan(header(),fdt(),63)
    plan(header(),fdt(),64,39)
    plan(header(magic=0),fdt())
    subprocess.run(["cc","-shared","-fPIC",ROOT/"src/uart.c","-o",d/"uart.so"],check=True)
    lib=ctypes.CDLL(str(d/"uart.so"))
    lib.tayf_uart_access.argtypes=[ctypes.POINTER(UART),ctypes.c_uint64,ctypes.c_uint,ctypes.c_int,ctypes.POINTER(ctypes.c_uint8)]
    lib.tayf_uart_access.restype=ctypes.c_int
    u=UART()
    add("2",[1])
    for j in range(4096):
        a=rng.choice((0x09000000+rng.randrange(-1,9),0x109000000,0xffffffffffffffff))
        if j%3==0:a=0x09000000+rng.randrange(8)
        n=rng.choice((1,1,1,1,2,4,8))
        w=rng.randrange(2)
        v=rng.randrange(256)
        b=ctypes.c_uint8(v)
        r=lib.tayf_uart_access(ctypes.byref(u),a,n,w,ctypes.byref(b))
        add(",".join(map(str,[1,*pair(a),n,w,v])),[r,b.value])
    for a in (0x10000000,0x10000001,0x110000000,0):
        for n in (1,2,4):
            for w in (0,1):
                for v in (0,84,255):
                    add(",".join(map(str,[3,*pair(a),n,w,v])),[int(a==0x10000000 and n==1 and w==1 and v==84)])
    data=str(len(rows))+"\n"+"\n".join(rows)+"\n"
    p=subprocess.run([exe],input=data,text=True,capture_output=True,check=True,timeout=60)
    actual=[list(map(int,row.split(","))) for row in p.stdout.splitlines()]
    assert len(actual)==len(expected),(len(actual),len(expected))
    for index,(a,b) in enumerate(zip(actual,expected)):
        assert a==b,(index,rows[index],a,b)
    # The standalone native executable has exactly the established plan output format.
    for rd in (0,4,2097152):
        image.write_bytes(header());dtb.write_bytes(fdt())
        initrd.write_bytes(bytes(rd))
        c=subprocess.run([ROOT/"build/tayf","plan",image,dtb,*([initrd] if rd else [])],text=True,capture_output=True,check=True)
        data=f"64,72,{rd}\n{header().hex()}\n{fdt()[:40].hex()}\n"
        native=subprocess.run([ROOT/"build/tayf-kvm-plan"],input=data,text=True,capture_output=True,check=True)
        assert native.stdout==c.stdout,(native.stdout,c.stdout)
    print("Standalone plan output: 3/3 byte-identical")
    print(f"TAYF_NATIVE_KVM_PLAN_UART_MARKER={len(actual)}/{len(actual)} (no hardware KVM claim)")

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--seed",type=Path,required=True)
    seed=p.parse_args().seed.resolve()
    assert hashlib.sha256(seed.read_bytes()).hexdigest()==SEED_SHA256
    with tempfile.TemporaryDirectory() as tmp:
        d=Path(tmp);exe=d/"test-plan"
        subprocess.run([seed,ROOT/"أصلي/اختبار-خطة-عتاد.برهان","-o",exe],check=True)
        test(exe,d)
if __name__=="__main__":main()

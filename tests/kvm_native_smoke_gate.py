"""KVM smoke ELF instruction trace with synthetic responses only.
The real kernel test must never claim KVM_RUN when /dev/kvm is absent.
"""
import argparse
import os
from pathlib import Path
import platform
import struct
import subprocess
import tempfile
from universal.a64_linux import Machine

MASK=(1<<64)-1
GUEST=0x1000010000
RUN=0x2000020000
GUEST_CODE=bytes.fromhex("0000a2d2810a80520100003900000014")
MARKER=b"TAYF_GUEST_OK\n"

def trace(blob,fail=None,bad_mmio=None,interrupt=False,mmap_size=65536):
    m=Machine(ram_base=0,ram_size=1<<20,budget=2000)
    for off in (64,120):
        _,_,pos,va,_,size,_,_=struct.unpack_from("<IIQQQQQQ",blob,off)
        m.mem.load(va,blob[pos:pos+size])
    m.pc=0x10000
    maps={}
    original=m.access
    def memory(addr,n,write=None,execute=False):
        for base,b in maps.items():
            if base<=addr and addr+n<=base+len(b):
                assert not execute
                off=addr-base
                if write is None:return int.from_bytes(b[off:off+n],"little")
                b[off:off+n]=(write&((1<<(8*n))-1)).to_bytes(n,"little")
                return
        return original(addr,n,write,execute)
    m.access=memory
    path=0x20000;init=0x20010
    expected=[
        (56,(-100&MASK,path,os.O_RDWR|os.O_CLOEXEC,0),3),
        (29,(3,0xae00,0),12),(29,(3,0xae01,0),4),
        (29,(4,0x8020aeaf,init),0),(29,(4,0xae41,0),5),
        (29,(5,0x4020aeae,init),0),
        (222,(0,65536,3,34,MASK,0),GUEST),
        (29,(4,0x4020ae46,None),0),(29,(5,0x4010aeac,None),0),
        (29,(3,0xae04,0),mmap_size),(222,(0,mmap_size,3,1,5,0),RUN),
        (103,(0,None,0),0),(29,(5,0xae80,0),0),
        (103,(0,None,0),0),
        (215,(RUN,mmap_size),0),(215,(GUEST,65536),0),
        (57,(5,),0),(57,(4,),0),(57,(3,),0)]
    i=0;messages=[];retries=0
    def data(p,n):
        assert 0x20000<=p and p+n<=0x30000
        return bytes(m.ram[p:p+n])
    for _ in range(2000):
        if m.mem.access(m.pc,4)!=0xd4000001:
            m.step();continue
        nr=m.x[8]
        if nr==93:return m.x[0],messages,i,retries
        if nr==64:
            fd,addr,n=m.x[:3];msg=data(addr,n)
            result=n
            if fd==1 and fail==len(expected):result=-5
            else:messages.append((fd,msg))
        else:
            assert i<len(expected),(i,nr)
            want,args,result=expected[i]
            assert nr==want and all(v is None or m.x[k]==v for k,v in enumerate(args)),(i,nr,m.x[:len(args)],args)
            if i==0:assert data(path,9)==b"/dev/kvm\0"
            if i==3:
                assert data(init,32)==bytes(32)
                m.mem.load(init,struct.pack("<8I",5,1,2,3,4,5,6,7))
            if i==5:assert data(init,32)==struct.pack("<8I",5,1,2,3,4,5,6,7)
            if i==7:
                assert bytes(maps[GUEST][:16])==GUEST_CODE
                assert struct.unpack("<IIQQQ",data(m.x[2],32))==(0,0,0x40000000,65536,GUEST)
            if i==8:
                reg,p=struct.unpack("<QQ",data(m.x[2],16))
                assert reg==0x6030000000100040 and data(p,8)==struct.pack("<Q",0x40000000)
            if i in (11,13):assert struct.unpack("<4Q",data(m.x[1],32))==((0,0,3,0) if i==11 else (0,0,0,0))
            if i==12 and interrupt and retries==0:
                result=-4;retries+=1
                m.x[0]=result&MASK;m.pc+=4;continue
            if fail==i:result=-5
            elif i in (6,10):maps[result]=bytearray(65536 if i==6 else mmap_size)
            elif i==12:
                b=maps[RUN]
                for off,fmt,value in ((8,"I",6),(32,"Q",0x10000000),(40,"B",84),(48,"I",1),(52,"B",1)):
                    struct.pack_into("<"+fmt,b,off,value)
                if bad_mmio is not None:
                    off,fmt,value=bad_mmio
                    struct.pack_into("<"+fmt,b,off,value)
            elif i in (14,15):del maps[m.x[0]]
            i+=1
        m.x[0]=result&MASK;m.pc+=4
    raise AssertionError("probe failed to terminate")

def generate(generator,out):
    out.mkdir(parents=True,exist_ok=True)
    binary=out/"smoke"
    subprocess.run([generator,"smoke",binary],check=True,timeout=30)
    blob=binary.read_bytes()
    assert struct.unpack_from("<H",blob,18)==(183,)
    for off in (64,120):assert struct.unpack_from("<Q",blob,off+48)==(65536,)
    for interrupt in (False,True):
        rc,msg,i,retries=trace(blob,interrupt=interrupt)
        assert (rc,msg,i,retries)==(0,[(1,MARKER)],19,int(interrupt))
    for i in range(20):
        rc,msg,_,_=trace(blob,fail=i)
        assert rc==(77 if i==0 else 1) and all(fd!=1 for fd,_ in msg),(i,rc,msg)
    for bad in ((8,"I",5),(32,"Q",0x110000000),(40,"B",83),(48,"I",2),(52,"B",0)):
        rc,msg,_,_=trace(blob,bad_mmio=bad)
        assert rc==1 and all(fd!=1 for fd,_ in msg),bad
    for n in (2351,16777217):
        rc,msg,_,_=trace(blob,mmap_size=n)
        assert rc==1 and all(fd!=1 for fd,_ in msg),n
    print("TAYF_KVM_SMOKE=2/2 synthetic positive/retry; 27/27 synthetic rejection paths; 64-bit host pointers")

def native(out):
    assert platform.machine()=="aarch64" and platform.system()=="Linux"
    p=subprocess.run([out/"smoke"],capture_output=True,timeout=10)
    if p.returncode==0:
        assert (p.stdout,p.stderr)==(MARKER,b"")
        print("TAYF_KVM_SMOKE_HARDWARE=KVM_RUN MMIO marker verified")
    elif not Path("/dev/kvm").exists() or not os.access("/dev/kvm",os.R_OK|os.W_OK):
        assert (p.returncode,p.stdout,p.stderr)==(77,b"",b"TAYF_KVM_UNAVAILABLE\n"),p
        print("TAYF_KVM_SMOKE_HARDWARE=unavailable; positive KVM_RUN untested")
    else:raise AssertionError(("KVM present but smoke rejected",p))

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("mode",choices=("generate","native"))
    p.add_argument("--out",type=Path,required=True);p.add_argument("--generator",type=Path)
    a=p.parse_args()
    if a.mode=="generate":generate(a.generator.resolve(),a.out.resolve())
    else:native(a.out.resolve())

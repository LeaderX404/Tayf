"""Independent ELF and synthetic syscall traces; actual ARM64 refusal tests.
A positive synthetic trace is NOT a KVM or hardware qualification.
"""
import argparse
import os
import platform
from pathlib import Path
import stat
import struct
import subprocess
import tempfile

from native_guest_reference import Assembler, Reg
from universal.a64_linux import Machine

PATHS = {"hardware": b"/dev/kvm", "null": b"/dev/null",
         "missing": b"/dev/tayf-qualification-absent"}

def reference(path):
    a=Assembler("aarch64")
    p=a.obj(path+b"\0"); init=a.obj(bytes(32))
    def message(fd,msg,check=False):
        addr=a.obj(msg)
        a.call(64,fd,addr,len(msg))
        if check:a.check(len(msg))
    a.call(56,-100,p,os.O_RDWR|os.O_CLOEXEC,0);a.nonnegative("missing");a.mov(19,0)
    a.call(29,Reg(19),0xae00,0);a.check(12)
    a.call(29,Reg(19),0xae01,0);a.nonnegative();a.mov(20,0)
    a.call(29,Reg(20),0x8020aeaf,init);a.check(0)
    a.call(29,Reg(20),0xae41,0);a.nonnegative();a.mov(21,0)
    a.call(29,Reg(21),0x4020aeae,init);a.check(0)
    for fd in (21,20,19):
        a.call(57,Reg(fd));a.check(0)
    message(1,b"TAYF_KVM_READY\n",True);a.call(93,0);a.jump("halt")
    a.label("missing");message(2,b"TAYF_KVM_UNAVAILABLE\n");a.call(93,77);a.jump("halt")
    a.label("fail");message(2,b"TAYF_KVM_REJECTED\n");a.call(93,1)
    a.label("halt");a.jump("halt")
    blob=a.finish()
    head=bytearray(blob[:176])
    for pos,value in ((72,65536),(112,65536),(128,131072),(168,65536)):
        struct.pack_into("<Q",head,pos,value)
    return bytes(head).ljust(65536,b"\0")+blob[4096:8192].ljust(65536,b"\0")+blob[8192:]

def trace(blob,path,fail_at=None,failure=-1):
    # Trap SVC in an independent CPU witness. No real host syscall is issued.
    m=Machine(ram_base=0,ram_size=1<<20,budget=1000)
    for off in (64,120):
        _,_,pos,va,_,size,_,_=struct.unpack_from("<IIQQQQQQ",blob,off)
        m.mem.load(va,blob[pos:pos+size])
    m.pc=0x10000
    ptr=0x20000; init=(ptr+len(path)+1+7)//8*8
    expected=[
        (56,(-100 & ((1<<64)-1),ptr,os.O_RDWR|os.O_CLOEXEC,0),3),
        (29,(3,0xae00,0),12),(29,(3,0xae01,0),4),
        (29,(4,0x8020aeaf,init),0),(29,(4,0xae41,0),5),
        (29,(5,0x4020aeae,init),0),(57,(5,),0),(57,(4,),0),(57,(3,),0),
    ]
    calls=[];out=[];i=0
    for _ in range(1000):
        if m.mem.access(m.pc,4)!=0xd4000001:
            m.step();continue
        nr=m.x[8]
        if nr==93:
            assert i==(len(expected) if fail_at is None or fail_at==len(expected) else fail_at+1),(i,fail_at)
            return m.x[0],out,calls
        if nr==64:
            fd,addr,n=m.x[:3]
            msg=bytes(m.ram[addr:addr+n]);out.append((fd,msg))
            result=n
            if fd==1 and fail_at==len(expected):
                result=failure
                # A failed write must not become a successful ready message.
                if result<0:out.pop()
        else:
            assert i<len(expected),(nr,i)
            want,args,result=expected[i]
            assert nr==want and tuple(m.x[:len(args)])==args,(i,nr,m.x[:len(args)],args)
            if i==0:assert bytes(m.ram[ptr:ptr+len(path)+1])==path+b"\0"
            if i==3:
                assert bytes(m.ram[init:init+32])==bytes(32)
                # Kernel's preferred-target reply is opaque and must be passed unchanged.
                m.mem.load(init,struct.pack("<I7I",5,1,2,3,4,5,6,7))
            if i==5:assert bytes(m.ram[init:init+32])==struct.pack("<I7I",5,1,2,3,4,5,6,7)
            calls.append(nr)
            if fail_at==i:result=failure
            i+=1
        m.x[0]=result&((1<<64)-1);m.pc+=4
    raise AssertionError("probe failed to terminate")

def generate(generator,out):
    out.mkdir(parents=True,exist_ok=True)
    for mode,path in PATHS.items():
        target=out/mode
        subprocess.run([generator,mode,target],check=True,timeout=30)
        assert stat.S_IMODE(target.stat().st_mode)==0o700
        actual=target.read_bytes()
        assert actual==reference(path),(mode,"ELF mismatch")
    payload=(out/"hardware").read_bytes()
    code,log,called=trace(payload,PATHS["hardware"])
    assert code==0 and log==[(1,b"TAYF_KVM_READY\n")] and len(called)==9
    for i in range(10):
        code,log,_=trace(payload,PATHS["hardware"],i)
        assert code==(77 if i==0 else 1) and all(fd!=1 for fd,_ in log),(i,code,log)
    code,log,_=trace(payload,PATHS["hardware"],1,13)
    assert code==1 and all(fd!=1 for fd,_ in log)
    with tempfile.TemporaryDirectory() as d:
        target=Path(d)/"no"
        bad=[[],["unknown",str(target)],["hardware"],["hardware",str(target),"extra"]]
        for args in bad:
            p=subprocess.run([generator,*args],capture_output=True,timeout=10)
            assert p.returncode and not target.exists()
        # Exclusive output: do not overwrite an existing file.
        target.write_bytes(b"sentinel")
        p=subprocess.run([generator,"hardware",target],capture_output=True,timeout=10)
        assert p.returncode and target.read_bytes()==b"sentinel"
    print("TAYF_KVM_PROBE_ELF=3/3 exact; 12/12 synthetic syscall paths; 5/5 invalid invocations")

def native(out):
    assert platform.machine()=="aarch64" and platform.system()=="Linux"
    assert not Path(os.fsdecode(PATHS["missing"])).exists()
    for mode,rc,msg in (("missing",77,b"TAYF_KVM_UNAVAILABLE\n"),("null",1,b"TAYF_KVM_REJECTED\n")):
        p=subprocess.run([out/mode],capture_output=True,timeout=10)
        assert (p.returncode,p.stdout,p.stderr)==(rc,b"",msg),(mode,p)
    p=subprocess.run([out/"hardware"],capture_output=True,timeout=10)
    if p.returncode==0:
        assert (p.stdout,p.stderr)==(b"TAYF_KVM_READY\n",b"")
        print("TAYF_KVM_PROBE_HARDWARE=VM/vCPU initialized; KVM_RUN not tested")
    elif not Path("/dev/kvm").exists() or not os.access("/dev/kvm",os.R_OK|os.W_OK):
        assert (p.returncode,p.stdout,p.stderr)==(77,b"",b"TAYF_KVM_UNAVAILABLE\n"),p
        print("TAYF_KVM_PROBE_HARDWARE=unavailable; no positive KVM claim")
    else:
        raise AssertionError(("KVM present but probe rejected",p))
    print("TAYF_KVM_PROBE_ARM64=2/2 real kernel rejection paths")

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("mode",choices=("generate","native"));p.add_argument("--out",type=Path,required=True)
    p.add_argument("--generator",type=Path)
    a=p.parse_args()
    if a.mode=="generate":
        if a.generator is None:p.error("--generator required")
        generate(a.generator.resolve(),a.out.resolve())
    else:native(a.out.resolve())

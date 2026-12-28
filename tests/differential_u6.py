"""Same static ELF bytes for Tayf and QEMU user mode; no fake comparator results."""
import argparse,hashlib,json,random,shutil,struct,subprocess,tempfile
from pathlib import Path
from universal.elf64 import Process
from universal.rv64_linux import Machine as NativeRV
from universal.a64_linux import Machine as NativeARM

def elf(arch,a,b,sub):
    # Two independent loads, add/sub, store the actual 64-bit result to RW
    # data; write(1,...) and exit(0) through the actual guest ISA.
    text=0x10000;data=0x20000
    if arch==243:
        addi=lambda rd,rs,v:(v&4095)<<20|rs<<15|rd<<7|0x13
        w=[0x000205b7,addi(5,0,a),addi(6,0,b),(32 if sub else 0)<<25|6<<20|5<<15|7<<7|0x33,
           7<<20|11<<15|3<<12|0x23,addi(10,0,1),addi(12,0,8),addi(17,0,64),0x73,addi(10,0,0),addi(17,0,93),0x73]
    else:
        mov=lambda r,v:0xd2800000|v<<5|r
        w=[0xd2a00041,mov(5,a),mov(6,b),(0xcb000000 if sub else 0x8b000000)|6<<16|5<<5|7,
           0xf9000027,mov(0,1),mov(2,8),mov(8,64),0xd4000001,mov(0,0),mov(8,93),0xd4000001]
    code=struct.pack("<"+"I"*len(w),*w)
    h=struct.pack("<16sHHIQQQIHHHHHH",b"\x7fELF\x02\x01\x01"+bytes(9),2,arch,1,text,64,0,0,64,56,2,0,0,0)
    ph=lambda f,o,v,n:struct.pack("<IIQQQQQQ",1,f,o,v,v,n,n,4096)
    return (h+ph(5,4096,text,len(code))+ph(6,8192,data,8)).ljust(4096,b"\0")+code.ljust(4096,b"\0")+bytes(8)
def native_cpu_fixture(arch,image):
    # Test-only syscall witness: the native Linux CPU actually executes the
    # same guest ELF instructions and takes user-mode syscall exceptions.
    # This harness is NOT used by Linux boot, and is not a Linux emulator.
    rv=arch==243;m=(NativeRV if rv else NativeARM)(ram_base=0,ram_size=0x30000,budget=64)
    for i in range(2):
        typ,flags,off,va,pa,filesz,memsz,align=struct.unpack_from("<IIQQQQQQ",image,64+i*56)
        if typ!=1 or off+filesz>len(image) or memsz!=filesz:raise ValueError("fixture ELF")
        m.mem.load(va,image[off:off+filesz])
    m.pc=0x10000
    if rv:m.mode=0
    else:m.el=0
    result=bytearray()
    for _ in range(64):
        pc=m.pc;m.step()
        if (m.mode if rv else m.el)==0:continue
        if rv:
            if not m.traps or m.traps[-1]!=(0,pc,8,0):raise AssertionError("unexpected native RV exception")
            regs=m.regs;nr,a,b,n=regs[17],regs[10],regs[11],regs[12]
        else:
            if not m.exceptions or m.exceptions[-1][0:3]!=(0,pc+4,(0x15<<26)|(1<<25)):raise AssertionError("unexpected native A64 exception")
            regs=m.x;nr,a,b,n=regs[8],regs[0],regs[1],regs[2]
        if nr==93 and a==0:return 0,bytes(result)
        if nr!=64 or a!=1 or n!=8 or b!=0x20000:raise AssertionError("unexpected fixture syscall")
        result.extend(m.mem.data[b:b+n])
        if rv:m.mode=0;regs[10]=n
        else:m.el=0;regs[0]=n;m.sp=m.sys["sp_el0"]
        m.pc=pc+4
    raise AssertionError("native fixture did not exit")
def run(qemu=True):
    rng=random.Random(51183);result={"schema":"tayf.differential.u6.v1","cases_per_arch":64,"arch":{}}
    with tempfile.TemporaryDirectory() as d:
        for name,arch in (("riscv64",243),("aarch64",183)):
            q=shutil.which("qemu-"+name) if qemu else None
            report={"tayf_vs_independent_integer_reference":0,"tayf_native_cpu_matches":0,"qemu_user":{"status":"blocked","reason":"QEMU user-mode executable unavailable","matches":0}}
            if q:
                v=subprocess.run([q,"--version"],capture_output=True,text=True,timeout=4)
                if v.returncode:v=subprocess.run([q,"-version"],capture_output=True,text=True,timeout=4)
                if v.returncode:raise RuntimeError("QEMU version unavailable")
                report["qemu_user"]={"status":"pass","version":(v.stdout or v.stderr).splitlines()[0],"sha256":hashlib.sha256(Path(q).read_bytes()).hexdigest(),"matches":0}
            hashes=[]
            for i in range(64):
                a,b=rng.randrange(2048),rng.randrange(2048);sub=bool(i&1);image=elf(arch,a,b,sub)
                expected=struct.pack("<Q",(a-b if sub else a+b)%2**64)
                code,stdout=Process(image).run()
                if (code,stdout)!=(0,expected):raise AssertionError((name,i,code,stdout,expected))
                report["tayf_vs_independent_integer_reference"]+=1
                if native_cpu_fixture(arch,image)!=(code,stdout):raise AssertionError("native CPU fixture mismatch")
                report["tayf_native_cpu_matches"]+=1
                hashes.append(hashlib.sha256(image).digest())
                if q:
                    path=Path(d)/"guest.elf";path.write_bytes(image);path.chmod(0o700)
                    r=subprocess.run([q,str(path)],capture_output=True,timeout=10)
                    if (r.returncode,r.stdout)!=(code,stdout):
                        report["qemu_user"].update(status="failed",first_mismatch={"case":i,"exit_code":r.returncode,"stdout_hex":r.stdout[:128].hex(),"expected_hex":stdout.hex(),"stderr":r.stderr[:512].decode(errors="replace")})
                        q=None
                    else:report["qemu_user"]["matches"]+=1
            report["corpus_sha256"]=hashlib.sha256(b"".join(hashes)).hexdigest()
            result["arch"][name]=report
    return result
if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--require-qemu",action="store_true");a=p.parse_args();r=run();print(json.dumps(r,sort_keys=True))
    if any(v["qemu_user"]["status"]=="failed" for v in r["arch"].values()):raise SystemExit(1)
    if a.require_qemu and any(v["qemu_user"]["status"]!="pass" for v in r["arch"].values()):raise SystemExit(77)

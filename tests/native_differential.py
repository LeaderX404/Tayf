"""Execute identical guest bytes in native Tayf and independently built TinyEMU."""
import argparse,hashlib,json,random,struct,subprocess,tempfile
from pathlib import Path
from universal.rv64_linux import Machine
from universal.rvc import expand

COMMIT="7cc6525934fc8983c67b81868c78610f3ad3797b"
END=0x0000006f # jal x0,0: common end for exact architectural state
def r(op,rd,a,b,f=0,f7=0):return f7<<25|b<<20|a<<15|f<<12|rd<<7|op
def i(op,rd,a,v,f=0):return (v&4095)<<20|a<<15|f<<12|rd<<7|op
def store(a,b,v,f):return ((v>>5)&127)<<25|b<<20|a<<15|f<<12|(v&31)<<7|0x23
def amo(op,rd,a,b,f):return op<<27|b<<20|a<<15|f<<12|rd<<7|0x2f
def run(reference,unicorn=None):
    rng=random.Random(20261227);counts={};h=hashlib.sha256();cases=0
    src=Path(reference);uc=Path(unicorn) if unicorn else None
    def case(group,code,regs=None,data=None,steps=1):
        nonlocal cases
        regs=regs or [0]+[rng.getrandbits(64) for _ in range(31)]
        data=data or rng.randbytes(128);code+=struct.pack("<I",END)
        p=struct.pack("<II32Q",steps+1,len(code),*regs)+code+data
        m=Machine(ram_base=0,ram_size=1<<20,budget=100);m.mode=3;m.pc=0x1000;m.regs=regs.copy();m.mem.load(0x1000,code);m.mem.load(0x4000,data)
        for _ in range(steps+1):m.step()
        if m.traps:raise AssertionError(("Tayf trap",group,code.hex(),m.traps))
        want=struct.pack("<33Q",m.pc,*m.regs)+m.ram[0x4000:0x4080]
        result=subprocess.run([str(src.resolve())],input=p,capture_output=True,timeout=3)
        if result.returncode or result.stdout!=want:
            ref=struct.unpack_from("<33Q",result.stdout) if len(result.stdout)>=264 else ()
            raise AssertionError((group,cases,code.hex(),result.returncode,result.stderr.decode(errors="replace"),[(j,hex(a),hex(b)) for j,(a,b) in enumerate(zip(struct.unpack_from("<33Q",want),ref)) if a!=b],result.stdout[264:].hex(),want[264:].hex()))
        if uc:
            u=subprocess.run([str(uc.resolve()),"riscv64"],input=p,capture_output=True,timeout=3)
            if u.returncode or u.stdout!=want:
                ref=struct.unpack_from("<33Q",u.stdout) if len(u.stdout)>=264 else ()
                raise AssertionError(("Unicorn RV64",group,cases,code.hex(),u.returncode,u.stderr.decode(errors="replace"),[(j,hex(a),hex(b)) for j,(a,b) in enumerate(zip(struct.unpack_from("<33Q",want),ref)) if a!=b]))
        h.update(p);h.update(want);counts[group]=counts.get(group,0)+1;cases+=1
    for j in range(320):
        op=(0x33,0x3b,0x13,0x1b)[j%4];rd=rng.randrange(1,32);a=rng.randrange(32);b=rng.randrange(32)
        if op in (0x33,0x3b):
            f=rng.choice(range(8) if op==0x33 else (0,1,5));f7=32 if f in (0,5) and j%7==0 else 0
            if j%5==0:f=rng.choice(range(8) if op==0x33 else (0,4,5,6,7));f7=1
            w=r(op,rd,a,b,f,f7)
        else:
            f=rng.choice(range(8) if op==0x13 else (0,1,5));v=rng.randrange(-2048,2048)
            if f in (1,5):v=rng.randrange(64 if op==0x13 else 32)|(0x400 if f==5 and j%3==0 else 0)
            w=i(op,rd,a,v,f)
        case("integer",struct.pack("<I",w))
    # Sample valid compressed arithmetic by encoding, including all subfamilies.
    pool=[]
    for c in range(65536):
        if c&3==3:continue
        try:w=expand(c)
        except ValueError:continue
        if w&127 in (0x13,0x1b,0x33,0x3b,0x37) and not (w&127==0x13 and (w>>15)&31==2 and (w>>7)&31!=2):pool.append(c)
    for c in rng.sample(pool,384):case("compressed-integer",struct.pack("<H",c))
    # Random valid compressed loads/stores within 128 bytes of shared scratch.
    pool=[]
    for c in range(65536):
        if c&3==3:continue
        try:w=expand(c)
        except ValueError:continue
        op=w&127
        if op not in (3,0x23):continue
        off=w>>20 if op==3 else ((w>>25)<<5)|((w>>7)&31)
        if off<=120:pool.append(c)
    for c in rng.sample(pool,256):
        w=expand(c);regs=[0]+[rng.getrandbits(64) for _ in range(31)];regs[(w>>15)&31]=0x4000
        case("compressed-memory",struct.pack("<H",c),regs)
    for j in range(180):
        f=2+(j&1);op=(0,1,4,8,12,16,20,24,28)[j%9]
        regs=[0]+[rng.getrandbits(64) for _ in range(31)];regs[5]=0x4000+(j%8)*8
        case("atomic-rmw",struct.pack("<I",amo(op,7,5,6,f)),regs)
    for j in range(64):
        regs=[0]+[rng.getrandbits(64) for _ in range(31)];regs[5]=0x4000
        code=[amo(2,7,5,0,3),amo(3,8,5,6,3)]
        if j&1:code.insert(1,store(5,6,0,3))
        # Same-hart store between LR/SC is implementation-dependent. For
        # comparison only use successful LR/SC or isolated SC (must fail).
        if j&1:code=[amo(3,8,5,6,3)]
        case("lr-sc",struct.pack("<"+"I"*len(code),*code),regs,steps=len(code))
    for j in range(64):
        # C.BEQZ/C.BNEZ +4: taken skips 16-bit C.ADDI x7,1; not-taken includes it.
        regs=[0]+[rng.getrandbits(64) for _ in range(31)];regs[8]=j&1
        c=(0xe001 if j&2 else 0xc001)|(1<<4)
        taken=bool(regs[8])==bool(j&2)
        case("compressed-branch",struct.pack("<HH",c,0x0385),regs,steps=1 if taken else 2)
    return {"schema":"tayf.native.differential.v1","reference":"TinyEMU (sysprog21/riscv-emu)","source_commit":COMMIT,"reference_sha256":hashlib.sha256(src.read_bytes()).hexdigest(),"cases":cases,"matches":cases,"groups":counts,"corpus_and_state_sha256":h.hexdigest(),"compared":["pc","32 integer registers","128 bytes of guest scratch RAM"],"scope":"RV64 integer/compressed/atomic subset, not Linux, FP, timing, or full ISA certification","unicorn_matches":cases if uc else 0,"unicorn_harness_sha256":hashlib.sha256(uc.read_bytes()).hexdigest() if uc else None}
if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--reference",required=True);p.add_argument("--out",type=Path);p.add_argument("--unicorn")
    a=p.parse_args();v=run(a.reference,a.unicorn);report=json.dumps(v,sort_keys=True)
    if a.out:a.out.write_text(report+"\n")
    print(report)

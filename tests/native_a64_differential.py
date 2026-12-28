"""Compare actual AArch64 instruction bytes against an external Unicorn build."""
import argparse,hashlib,json,random,struct,subprocess
from pathlib import Path
from universal.a64_linux import Machine
from universal.rv32 import Trap

def run(reference):
    rng=random.Random(20261228);counts={};h=hashlib.sha256();path=Path(reference).resolve()
    def case(group,words,regs=None,sp=0x4080,nzcv=None,data=None,steps=None):
        regs=regs or [rng.getrandbits(64) for _ in range(31)]
        if nzcv is None:nzcv=rng.randrange(16)
        data=data or rng.randbytes(128);code=struct.pack("<"+"I"*(len(words)+1),*words,0x14000000)
        n=steps+1 if steps is not None else len(words)+1
        p=struct.pack("<II33Q",n,len(code),*regs,sp,nzcv<<28)+code+data
        m=Machine(ram_base=0,ram_size=1<<20,budget=100);m.pc=0x1000;m.x=regs.copy();m.sp=sp;m.nzcv=nzcv;m.mem.load(0x1000,code);m.mem.load(0x4000,data)
        for _ in range(n):m.step()
        if m.exceptions:raise AssertionError(("Tayf exceptions",group,words,m.exceptions))
        want=struct.pack("<34Q",m.pc,*m.x,m.sp,m.nzcv<<28)+m.ram[0x4000:0x4080]
        r=subprocess.run([str(path),"aarch64"],input=p,capture_output=True,timeout=3)
        if r.returncode or r.stdout!=want:
            diffs=[(j,hex(a),hex(b)) for j,(a,b) in enumerate(zip(struct.unpack_from("<34Q",want),struct.unpack_from("<34Q",r.stdout))) if a!=b] if len(r.stdout)>=272 else []
            raise AssertionError((group,[hex(w) for w in words],r.returncode,r.stderr.decode(errors="replace"),diffs,r.stdout[272:].hex(),want[272:].hex()))
        counts[group]=counts.get(group,0)+1;h.update(p);h.update(want)
    for j in range(256):
        sf=j&1;width=64 if sf else 32;rd=rng.randrange(31);rn=rng.randrange(31);rm=rng.randrange(31)
        op=(j>>1)&1;s=(j>>2)&1
        if j&8:
            w=0x11000000|sf<<31|op<<30|s<<29|rng.randrange(2)<<22|rng.randrange(4096)<<10|rn<<5|rd
        else:w=0x0b000000|sf<<31|op<<30|s<<29|rng.randrange(3)<<22|rm<<16|rng.randrange(width)<<10|rn<<5|rd
        case("arithmetic-flags",[w])
    for j in range(192):
        sf=j&1;width=64 if sf else 32;rd=rng.randrange(31);rn=rng.randrange(31);rm=rng.randrange(31)
        if j&2:
            n=sf;imms=rng.randrange(width-1);immr=rng.randrange(width)
            w=0x12000000|sf<<31|rng.randrange(4)<<29|n<<22|immr<<16|imms<<10|rn<<5|rd
        else:w=0x0a000000|sf<<31|rng.randrange(4)<<29|rng.randrange(4)<<22|rng.randrange(2)<<21|rm<<16|rng.randrange(width)<<10|rn<<5|rd
        case("logical",[w])
    for j in range(192):
        sf=j&1;width=64 if sf else 32;rd=rng.randrange(31);rn=rng.randrange(31);rm=rng.randrange(31)
        if j%4:w=0x13000000|sf<<31|rng.randrange(3)<<29|sf<<22|rng.randrange(width)<<16|rng.randrange(width)<<10|rn<<5|rd
        else:w=0x13800000|sf<<31|sf<<22|rm<<16|rng.randrange(width)<<10|rn<<5|rd
        case("bitfield-extract",[w])
    for j in range(128):
        sf=j&1;rd=rng.randrange(31);rn=rng.randrange(31);rm=rng.randrange(31)
        if j%3==0:w=0x1b000000|sf<<31|rm<<16|rng.randrange(2)<<15|rng.randrange(32)<<10|rn<<5|rd
        elif j%3==1:w=0x1ac00000|sf<<31|rm<<16|rng.choice((2,3,8,9,10,11))<<10|rn<<5|rd
        else:w=0x1a800000|sf<<31|rng.randrange(2)<<30|rm<<16|rng.randrange(16)<<12|rng.randrange(2)<<10|rn<<5|rd
        case("mul-div-select",[w])
    for j in range(160):
        sf=j&1;rd,rn,rm=(rng.randrange(31) for _ in range(3))
        if j%4==0:w=0x1a000000|sf<<31|rng.randrange(2)<<30|rng.randrange(2)<<29|rm<<16|rn<<5|rd
        elif j%4==1:w=0x3a400000|sf<<31|rng.randrange(2)<<30|rm<<16|rng.randrange(16)<<12|rng.randrange(2)<<11|rn<<5|rng.randrange(16)
        elif j%4==2:w=0x5ac00000|sf<<31|rng.choice((0,1,2,3,4,5) if sf else (0,1,2,4,5))<<10|rn<<5|rd
        else:w=0x9b200000|rng.randrange(2)<<23|rm<<16|rng.randrange(2)<<15|rng.randrange(32)<<10|rn<<5|rd
        case("carry-conditional-bit-longmul",[w])
    for j in range(64):
        regs=[rng.getrandbits(64) for _ in range(31)];regs[5]=0x4040;size=j%4
        # LDXR/LDAXR, STXR/STLXR; independent reference sees actual reservation.
        l=0x085f7c00|size<<30|((j>>2)&1)<<15|5<<5|7
        st=0x08007c00|size<<30|((j>>3)&1)<<15|9<<16|5<<5|8
        case("exclusive-memory",[l,st],regs)
    for j in range(32):
        regs=[rng.getrandbits(64) for _ in range(31)];regs[5]=0x4040;sf=j&1
        l=0x887f0000|sf<<30|((j>>1)&1)<<15|8<<10|5<<5|7
        st=0x88200000|sf<<30|((j>>2)&1)<<15|9<<16|11<<10|5<<5|10
        case("paired-exclusive-memory",[l,st],regs)
    for j in range(160):
        regs=[rng.getrandbits(64) for _ in range(31)];regs[5]=0x4040;regs[6]=rng.randrange(4);rt=7;size=j%4;opc=(j//4)&1
        if j%5==0:
            # STP/LDP X7,X8 using offset / pre / post.
            mode=(1,2,3)[j%3];regsize=8;w=0xa8000000|mode<<23|opc<<22|(rng.randrange(-6,6)&127)<<15|8<<10|5<<5|7
        elif j%5==1:w=0x39000000|size<<30|opc<<22|rng.randrange(1,64>>size)<<10|5<<5|rt
        elif j%5==2:w=0x38000000|size<<30|opc<<22|(rng.randrange(-32,32)&511)<<12|rng.choice((0,1,3))<<10|5<<5|rt
        elif j%5==3:w=0x38200800|size<<30|opc<<22|6<<16|3<<13|rng.randrange(2)<<12|5<<5|rt
        else:w=0x39000000|size%3<<30|2<<22|rng.randrange(4)<<10|5<<5|rt # signed load
        case("guest-memory",[w],regs)
    for j in range(64):
        regs=[rng.getrandbits(64) for _ in range(31)];nzcv=rng.randrange(16)
        # Conditional B +8; skipped MOVZ equivalent to testing condition.
        m=Machine(ram_base=0,ram_size=4096,budget=5);m.nzcv=nzcv
        cond=j%16;taken=m.cond(cond)
        case("conditional-branch",[0x54000040|cond,0xd2800547],regs,nzcv=nzcv,steps=1 if taken else 2)
    for j in range(32):
        sf=j&1;rd=rng.randrange(31);imm=rng.randrange(-0x10000,0x10000)&0x1fffff
        case("pc-relative",[0x10000000|sf<<31|(imm&3)<<29|(imm>>2)<<5|rd])
    # Architectural PAuth HINT aliases are NOP on a CPU lacking the feature;
    # SEV/SEVL have no visible register changes in this single-CPU witness.
    for w in (0xd503211f,0xd503215f,0xd503219f,0xd50321df,0xd503231f,
              0xd503233f,0xd503235f,0xd503237f,0xd503239f,0xd50323bf,
              0xd50323df,0xd50323ff,0xd50320ff,0xd503209f,0xd50320bf,0xd503229f):
        case("feature-absent-hints",[w])
    n=sum(counts.values())
    return {"schema":"tayf.native.a64.differential.v1","reference":"Unicorn Engine external CPU emulator","cases":n,"matches":n,"groups":counts,"compared":["PC","31 integer registers","SP","NZCV","128-byte scratch RAM"],"corpus_and_state_sha256":h.hexdigest(),"harness_sha256":hashlib.sha256(path.read_bytes()).hexdigest(),"scope":"AArch64 scalar subset, not system boot or full architectural certification"}
if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--reference",required=True);p.add_argument("--out",type=Path);a=p.parse_args()
    r=run(a.reference);s=json.dumps(r,sort_keys=True);print(s)
    if a.out:a.out.write_text(s+"\n")

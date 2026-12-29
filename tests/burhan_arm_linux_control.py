"""Differential ARM Linux EL1/EL0 register, timer, IRQ and firmware control gate."""
import argparse,hashlib,random,struct,subprocess,tempfile
from pathlib import Path
from burhan_devices import Cases,pair,ROOT,SEED_SHA256
from universal.a64_linux import Machine,SYS,Trap

KEYS=sorted(SYS)
ENC={name:k for k,name in SYS.items()}

def group(name):
    c=Cases(name)
    m=Machine(ram_base=0,ram_size=65536,budget=100000)
    c.add([0],[1])
    def reg(n,v):
        m.x[n]=v;c.add([1,n,*pair(v)],[1])
    def raw(k,v):
        m.sys[k]=v;c.add([2,ENC[k],*pair(v)],[1])
    def state(pc=0x1000,sp=0x8000,sp1=0x9000,el=1,nzcv=0,daif=960,steps=0):
        m.pc,m.sp,m.sp_el1,m.el,m.nzcv,m.daif,m.steps=pc,sp,sp1,el,nzcv,daif,steps
        c.add([3,*pair(pc),*pair(sp),*pair(sp1),el,nzcv,daif,steps],[1])
    def snapshot():
        want=[m.el,m.nzcv,m.daif,m.steps,int(m.stopped),len(m.exceptions),*pair(m.pc),*pair(m.sp),*pair(m.sp_el1)]
        want.extend([0] if m.reservation is None else [3,*pair(m.reservation[0]),m.reservation[1]])
        for x in m.x:want.extend(pair(x))
        for k in KEYS:want.extend(pair(m.sys[SYS[k]]))
        if m.exceptions:
            el,pc,esr,far,irq=m.exceptions[-1]
            want.extend([el,*pair(pc),esr,int(irq),int(far is not None)])
            if far is not None:want.extend(pair(far))
        c.add([5,*KEYS],want)
    def step(w,write=True,scalar=False):
        if write:m.mem.load(m.pc,struct.pack("<I",w))
        try:m.step();want=[1]
        except Trap:want=[0]
        c.add([4,w,int(write),int(scalar)],want)
        snapshot()
    def mmio(a,v):
        m.access(a,4,v);c.add([6,a,v],[1])
    def sysread(k):
        c.add([7,ENC[k]],pair(m.sysread(k)))
    return c,m,reg,raw,state,step,mmio,sysread

def main():
    p=argparse.ArgumentParser();p.add_argument("--seed",type=Path,required=True);a=p.parse_args()
    seed=a.seed.resolve();assert hashlib.sha256(seed.read_bytes()).hexdigest()==SEED_SHA256
    rng=random.Random(0x4143544c)
    groups=[]
    # All MRS/MSR encodings at both exception levels, including rejected writes
    # and special reads. Each group has a bounded independent arena.
    for el in (0,1):
        for reading in (False,True):
            for key in KEYS:
                c,m,reg,raw,state,step,mmio,sysread=group(f"EL{el} {'MRS' if reading else 'MSR'} {SYS[key]}")
                state(el=el,nzcv=9,steps=123)
                reg(2,rng.getrandbits(64))
                step(key+(0x200000 if reading else 0)+2)
                groups.append(c)
    for kind in ("cntp","cntv"):
        c,m,reg,raw,state,step,mmio,sysread=group(f"{kind} time compare, mask, IRQ")
        state(steps=100,daif=960)
        for val in (20,0xffffffef,0x80000000,0x7fffffff):
            state(steps=100,daif=960)
            reg(2,val);step(ENC[kind+"_tval"]+2)
            for ctl in range(4):
                reg(2,ctl);step(ENC[kind+"_ctl"]+2)
                sysread(kind+"_ctl");sysread(kind+"_tval")
        groups.append(c)
        c,m,reg,raw,state,step,mmio,sysread=group(f"{kind} interrupt entry and ERET")
        state(steps=120,nzcv=11,daif=0);raw("vbar",0x2000)
        raw(kind+"_ctl",1);raw(kind+"_cval",120)
        mmio(0x8000000,1);mmio(0x8000100,1<<(30 if kind=="cntp" else 27))
        mmio(0x8010000,1);mmio(0x8010004,255)
        step(0xd503201f)
        raw(kind+"_ctl",0)
        step(0xd69f03e0)
        groups.append(c)
    for el in (0,1):
        c,m,reg,raw,state,step,mmio,sysread=group(f"EL{el} SVC and return")
        state(el=el,nzcv=10,daif=0x240);raw("vbar",0x2000)
        step(0xd4000001|(0x1234<<5))
        step(0xd69f03e0)
        groups.append(c)
        c,m,reg,raw,state,step,mmio,sysread=group(f"EL{el} instruction abort")
        state(pc=0x1002,el=el,nzcv=15,daif=0);raw("vbar",0x2000)
        step(0,False)
        groups.append(c)
    for mode in (0,5,4,15):
        c,m,reg,raw,state,step,mmio,sysread=group(f"ERET mode {mode}")
        state();raw("elr",0x3000);raw("spsr",0xa0000240|mode);raw("sp_el0",0xcafe0000)
        step(0xd69f03e0);groups.append(c)
    for el in (0,1):
        for fid,arg in ((0x84000000,0),(0x84000008,0),(0x8400000a,0x84000008),(0x8400000a,0x1234),(0xc4000000,0)):
            c,m,reg,raw,state,step,mmio,sysread=group(f"EL{el} PSCI {fid:x}/{arg:x}")
            state(el=el);reg(0,fid);reg(1,arg);step(0xd4000002);groups.append(c)
    for el in (0,1):
        c,m,reg,raw,state,step,mmio,sysread=group(f"EL{el} DAIF, hints and maintenance")
        state(el=el,daif=0)
        for w in (0xd50342df,0xd50341df,0xd50342ff,0xd503201f,0xd503203f,0xd503229f,0xd503233f,0xd5033f9f,0xd5033fdf,0xd5033f5f,0xd508871f,0xd50b7b20,0xd5080000):
            step(w)
        groups.append(c)
    c,m,reg,raw,state,step,mmio,sysread=group("PAuth advertised must reject")
    state();raw("id_aa64isar1",0x100);step(0xd503233f);groups.append(c)
    # Native scalar integration: flags, conditional branches, memory operands and
    # sign extension. The reference is the actual Linux scalar machine.
    for i in range(16):
        c,m,reg,raw,state,step,mmio,sysread=group(f"scalar arithmetic {i}")
        state()
        for j in range(12):
            sf=rng.randrange(2);sub=rng.randrange(2);flags=rng.randrange(2);imm=rng.randrange(4096)
            reg(3,rng.getrandbits(64));reg(4,rng.getrandbits(64))
            w=(sf<<31)|(sub<<30)|(flags<<29)|0x11000000|(imm<<10)|(3<<5)|4
            step(w,scalar=True)
            w=(sf<<31)|(sub<<30)|(flags<<29)|0x0b000000|(4<<16)|(rng.randrange(3)<<22)|(rng.randrange(32 if not sf else 64)<<10)|(3<<5)|5
            step(w,scalar=True)
            state(nzcv=m.nzcv);step(0x54000000|(4<<5)|rng.randrange(16),scalar=True)
        groups.append(c)
    c,m,reg,raw,state,step,mmio,sysread=group("scalar memory normal/cross-page/fault")
    state();raw("vbar",0x2000)
    for address in (0x8000,0x8ffd,0xffff):
        for sz in (0,1,2,3):
            n=1<<sz
            for opc in range(4):
                state();reg(3,address);reg(4,rng.getrandbits(64))
                data=rng.randbytes(n)
                if address+n<=65536:
                    m.mem.load(address,data);c.add([8,address,*data],[1])
                step(0x39000000|(sz<<30)|(opc<<22)|(3<<5)|4,scalar=True)
                if address+n<=65536:c.add([9,address,n],m.mem.data[address:address+n])
    groups.append(c)
    with tempfile.TemporaryDirectory() as d:
        exe=Path(d)/"arm-control"
        subprocess.run([seed,ROOT/"أصلي/اختبار-تحكم-لينكس-آرم.برهان","-o",exe],check=True)
        total=sum(c.execute(exe) for c in groups)
    print(f"TAYF_NATIVE_A64_CONTROL={total}/{total} state/operation comparisons across {len(groups)} sessions")
if __name__=="__main__":main()

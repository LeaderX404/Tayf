"""Independent AArch64 EL1/EL0 boot prototype, scalar A64 and 4KiB stage-1.

No external emulator, host syscall bridge, FP/SIMD, full architectural
feature set, SMP, EL2, cache timing or Linux qualification.
"""
from functools import lru_cache
from .a64 import Machine as Scalar,MASK64 as MASK
from .a64_system import Abort,SYS as EARLY_SYS
from .rv32 import Trap,sx
from .linux_memory import RAM,UART
from .virtio_net import Net,BASE as NET
from .virtio_block import Block,BASE as BLK
from .gic_linux import GIC
from .gicv2 import DIST,CPU

UART_BASE=0x09000000
SYS={**EARLY_SYS,0xd5182020:"ttbr1",0xd518a200:"mair",0xd518a300:"amair",0xd5181040:"cpacr",
     0xd5181020:"actlr",0xd518d080:"contextidr",0xd518d040:"tpidr_el1",0xd53bd040^0x200000:"tpidr_el0",
     0xd53bd060^0x200000:"tpidrro_el0",0xd5180000:"midr",0xd51800a0:"mpidr",
     0xd5180400:"id_aa64pfr0",0xd5180420:"id_aa64pfr1",0xd5180600:"id_aa64isar0",
     0xd5180620:"id_aa64isar1",0xd5180640:"id_aa64isar2",0xd5180500:"id_aa64dfr0",
     0xd5180700:"id_aa64mmfr0",0xd5180720:"id_aa64mmfr1",0xd5180740:"id_aa64mmfr2",0xd5180760:"id_aa64mmfr3",0xd5101380:"osdlr",0xd5101080:"oslar",0xd5100080:"dbgbvr0",0xd51000a0:"dbgbcr0",0xd51000c0:"dbgwvr0",0xd51000e0:"dbgwcr0",0xd5100240:"mdscr",0xd51b9e00:"pmuserenr",
     0xd51800c0:"revidr",0xd51900e0:"aidr",0xd5180520:"id_aa64dfr1",0xd5180660:"id_aa64isar3",0xd5180780:"id_aa64mmfr4",0xd5180440:"id_aa64pfr2",0xd5180480:"id_aa64_reserved_4",0xd51804a0:"id_aa64_reserved_5",0xd51804e0:"id_aa64fpfr0",0xd5190020:"clidr",0xd51b0020:"ctr",0xd51b00e0:"dczid",0xd51b4200:"nzcv",0xd51b4220:"daif",
     0xd5184240:"currentel",0xd5184210:"spsel",0xd51be000:"cntfrq",
     0xd51be020:"cntpct",0xd51be040:"cntvct",0xd518e100:"cntkctl",
     0xd51be200:"cntp_tval",0xd51be220:"cntp_ctl",0xd51be240:"cntp_cval",
     0xd51be300:"cntv_tval",0xd51be320:"cntv_ctl",0xd51be340:"cntv_cval"}
# Encodings not advertised as a real CPU model; only fields used by the subset.
READONLY={"midr","mpidr","id_aa64pfr0","id_aa64pfr1","id_aa64isar0","id_aa64isar1","id_aa64isar2","id_aa64dfr0","id_aa64mmfr0","id_aa64mmfr1","id_aa64mmfr2","id_aa64mmfr3","clidr","ctr","dczid","currentel","cntpct","cntvct"}
READONLY.update({"revidr","aidr","id_aa64dfr1","id_aa64isar3","id_aa64mmfr4","id_aa64pfr2","id_aa64_reserved_4","id_aa64_reserved_5","id_aa64fpfr0"})
USER_SYS={"nzcv","tpidr_el0","tpidrro_el0"}
PA_MASK=0x0000fffffffff000
def mask(n):return MASK if n==64 else 0xffffffff if n==32 else (1<<n)-1
def ror(v,n,w):
    n%=w;m=mask(w);v&=m;return ((v>>n)|(v<<(w-n)))&m
@lru_cache(maxsize=16384)
def bitmasks(n,s,r,w,logical):
    length=((n<<6)|(~s&63)).bit_length()-1
    if length<1:raise Trap("A64 reserved bitmask")
    e=1<<length
    if e>w:raise Trap("A64 invalid bitmask width")
    levels=e-1;S=s&levels;R=r&levels
    if logical and S==levels:raise Trap("A64 reserved logical immediate")
    def rep(v):return sum(v<<i for i in range(0,w,e))
    return rep(ror(mask(S+1),R,e)),rep(mask(((S-R)&levels)+1))

class Machine(Scalar):
    def __init__(self,*,ram_base=0x40000000,ram_size=64<<20,disk=None,budget=10_000_000):
        if not 1<=budget<=500_000_000:raise ValueError("A64 budget")
        super().__init__(bytes(4),base=ram_base)
        self.mem=RAM(ram_base,ram_size);self.ram=self.mem.data;self.el=1;self.sp_el1=0
        self.sys={k:0 for k in SYS.values()};self.sys.update(midr=0x000f0000,mpidr=0x80000000,
             id_aa64pfr0=0x0000000000ff0011,id_aa64mmfr0=5,ctr=0x8444c004,dczid=0x10,cntfrq=10_000_000)
        self.nzcv=0;self.daif=0x3c0;self.budget=budget;self.exceptions=[];self.reservation=None
        self.uart=UART("pl011");self.net=Net(self.ram,ram_base=ram_base,dma_write=self.dma_write,mac=bytes.fromhex("525400123456"));self.block=Block(self.ram,disk,ram_base=ram_base,dma_write=self.dma_write) if disk is not None else None
        self.gic=GIC({27:lambda:self.timer_irq("cntv"),30:lambda:self.timer_irq("cntp"),48:lambda:bool(self.net.irq),49:lambda:bool(self.block and self.block.irq)})
        self.stopped=False;self.stop_reason=None;self.device_faults=[]
    def dma_write(self,a,n):
        self.mem.cache.write(a,n)
        r=self.reservation
        if r and a<r[0]+r[1] and a+n>r[0]:self.reservation=None
    def timer_irq(self,k):return bool(self.sys[k+"_ctl"]&1 and not self.sys[k+"_ctl"]&2 and self.steps>=self.sys[k+"_cval"])
    def sysread(self,k):
        if k=="nzcv":return self.nzcv<<28
        if k=="daif":return self.daif
        if k=="currentel":return self.el<<2
        if k=="spsel":return int(self.el==1)
        if k in ("cntpct","cntvct"):return self.steps
        if k.endswith("_tval"):return (self.sys[k[:-5]+"_cval"]-self.steps)&0xffffffff
        if k.endswith("_ctl"):return self.sys[k]|(4 if self.sys[k]&1 and self.steps>=self.sys[k[:-4]+"_cval"] else 0)
        return self.sys[k]
    def syswrite(self,k,v):
        if k in READONLY or k=="tpidrro_el0" and self.el==0:raise Trap("read-only A64 system register")
        if k in ("osdlr","oslar"):
            if v:raise Trap("debug locks unsupported")
            return
        if k in ("dbgbcr0","dbgwcr0") and v&1:raise Trap("active hardware debug comparators unsupported")
        if k=="nzcv":self.nzcv=v>>28&15;return
        if k=="daif":self.daif=v&0x3c0;return
        if k=="spsel":
            if v!=1:raise Trap("EL1t not modeled")
            return
        if k.endswith("_tval"):self.sys[k[:-5]+"_cval"]=(self.steps+sx(v&0xffffffff,32))&MASK;return
        if k.endswith("_ctl"):v&=3
        self.sys[k]=v&MASK
    def translate(self,va,write=False,execute=False):
        if not self.sys["sctlr"]&1:return va
        t=self.sys["tcr"];upper=bool(va>>63)
        root=self.sys["ttbr1" if upper else "ttbr0"]
        key=(t,root,self.el,self.sys["sctlr"],va>>12,write,execute)
        hit=self.mem.cache.get(key)
        if hit is not None:return hit|(va&4095)
        pages=[]
        bits=64-((t>>16)&63 if upper else t&63)
        if not 25<=bits<=48 or upper and t&(1<<23) or not upper and t&(1<<7):raise Abort(va,0,execute,write)
        if upper and va>>bits!=mask(64-bits) or not upper and va>>bits:raise Abort(va,0,execute,write)
        if upper and (t>>30)&3!=2 or not upper and (t>>14)&3!=0:raise Trap("only A64 4 KiB granule supported")
        if upper and self.el==0:raise Abort(va,15,execute,write)
        table=root&PA_MASK
        first=4-((bits-12+8)//9);hier=0
        for level in range(first,4):
            shift=39-9*level
            pages.append(table)
            try:d=self.mem.access(table+((va>>shift)&511)*8,8)
            except Trap:raise Abort(va,4+level,execute,write)
            if not d&1 or level==3 and d&3!=3:raise Abort(va,4+level,execute,write)
            if level<3 and d&3==3:
                hier|=d>>59&31;table=d&PA_MASK;continue
            if level==0:raise Abort(va,4,execute,write)
            if not d&(1<<10):raise Abort(va,8+level,execute,write)
            ap=d>>6&3
            if (self.el==0 and (not ap&1 or hier&4) or write and (ap&2 or hier&8) or execute and (d&(1<<(54 if self.el==0 else 53)) or hier&(2 if self.el==0 else 1))):raise Abort(va,12+level,execute,write)
            pa=d&PA_MASK
            if pa&mask(shift):raise Abort(va,4+level,execute,write)
            pa|=va&mask(shift);self.mem.cache.put(key,pa,pages);return pa
        raise Abort(va,0,execute,write)
    def access(self,a,n,write=None,execute=False):
        if execute and a&3:raise Abort(a,0x21,True)
        pa=self.translate(a,write is not None,execute)
        # A scalar access crossing a virtual page must validate every byte.
        if (a&4095)+n>4096:
            pas=[self.translate((a+j)&MASK,write is not None,execute) for j in range(n)]
            if not all(self.mem.contains(p,1) for p in pas):raise Abort(a,0x10,execute,write is not None)
            if write is None:return sum(self.mem.access(p,1)<<(8*j) for j,p in enumerate(pas))
            for j,p in enumerate(pas):self.mem.access(p,1,write>>(8*j))
            self.reservation=None;return
        try:
            if self.mem.contains(pa,n):
                v=self.mem.access(pa,n,write)
                if write is not None and self.reservation and pa<self.reservation[0]+self.reservation[1] and pa+n>self.reservation[0]:self.reservation=None
                return v
            if execute or self.el==0:raise Trap("A64 physical access")
            if UART_BASE<=pa<UART_BASE+0x1000:return self.uart.access(pa-UART_BASE,n,write)
            if n==4 and NET<=pa<NET+0x100:return self.net.reg(pa-NET,write)
            if NET+0x100<=pa<NET+0x106:return self.net.config(pa-NET,n,write)
            if self.block and BLK+0x100<=pa<BLK+0x108:return self.block.config(pa-BLK,n,write)
            if n==4 and self.block and BLK<=pa<BLK+0x100:return self.block.reg(pa-BLK,write)
            if DIST<=pa<DIST+0x1000 or CPU<=pa<CPU+0x2000:return self.gic.reg(pa,n,write)
        except Trap as e:
            if NET<=pa<BLK+0x1000 and len(self.device_faults)<64:self.device_faults.append([self.steps,hex(pa),n,write,str(e)])
            raise Abort(a,0x10,execute,write is not None) from e
        raise Abort(a,0x10,execute,write is not None)
    def exception(self,esr,pc,far=None,irq=False):
        if len(self.exceptions)>=65536:raise Trap("A64 exception trace budget")
        origin=self.el;self.exceptions.append((origin,pc,esr,far,irq));self.reservation=None
        self.sys["spsr"]=(self.nzcv<<28)|self.daif|(5 if origin==1 else 0)
        self.sys["elr"]=pc;self.sys["esr"]=esr
        if far is not None:self.sys["far"]=far
        if origin==0:self.sys["sp_el0"],self.sp=self.sp,self.sp_el1
        self.el=1;self.daif=0x3c0;self.pc=self.sys["vbar"]+(0x200 if origin else 0x400)+(0x80 if irq else 0)
    def wr(self,rd,v,w=64,sp=False):
        if rd!=31:self.x[rd]=v&mask(w)
        elif sp:self.sp=v&mask(w)
    def shift(self,v,k,n,w):
        m=mask(w);v&=m
        if not 0<=n<w:raise Trap("A64 shift amount")
        if k==0:return (v<<n)&m
        if k==1:return v>>n
        if k==2:return (sx(v,w)>>n)&m
        if k==3:return ((v>>n)|(v<<(w-n)))&m
        raise Trap("A64 shift kind")
    def cond(self,c):
        n,z,carry,v=(bool(self.nzcv&(1<<i)) for i in (3,2,1,0))
        out=(z,carry,n,v,carry and not z,n==v,not z and n==v,True)[c>>1]
        return not out if c&1 and c!=15 else out
    def arithmetic(self,a,b,w,sub,flags):
        a&=mask(w);b&=mask(w);full=a-b if sub else a+b;res=full&mask(w)
        if flags:
            sign=1<<(w-1);carry=a>=b if sub else full>mask(w)
            overflow=bool((a^b)&(a^res)&sign) if sub else bool(~(a^b)&(a^res)&sign)
            self.nzcv=(bool(res&sign)<<3)|((res==0)<<2)|(carry<<1)|overflow
        return res
    def loadstore(self,w,addr,size,opc,rt):
        if opc==0:self.access(addr,size,self.reg(rt));return
        if opc==1:self.wr(rt,self.access(addr,size));return
        if size==8 and opc==2:return # PRFM / PRFUM is a non-faulting cache hint
        if size==8 or opc==3 and size==4:raise Trap("reserved signed load")
        self.wr(rt,sx(self.access(addr,size),size*8),64 if opc==2 else 32)
    def execute_instruction(self,w):
        rd=w&31;rn=w>>5&31;rm=w>>16&31;width=64 if w>>31 else 32;nxt=(self.pc+4)&MASK
        key=w&0xffffffe0
        if key in SYS or key^0x200000 in SYS:
            reading=key not in SYS;k=SYS[key^0x200000] if reading else SYS[key]
            if self.el==0 and k not in USER_SYS:raise Trap("EL0 system register")
            if reading:self.wr(rd,self.sysread(k))
            else:self.syswrite(k,self.reg(rd))
        elif w==0xd69f03e0:
            s=self.sys["spsr"];mode=s&15
            if self.el!=1 or mode not in (0,5):raise Trap("unsupported ERET")
            self.nzcv=s>>28&15;self.daif=s&0x3c0;nxt=self.sys["elr"]
            if mode==0:self.sp_el1,self.sp=self.sp,self.sys["sp_el0"];self.el=0
        elif w&0xffe0001f==0xd4000001:self.exception((0x15<<26)|(1<<25)|(w>>5&65535),nxt);return
        elif w&0xffe0001f in (0xd4000002,0xd4000003):
            if self.el!=1:raise Trap("EL0 PSCI call")
            fid=self.x[0]
            if fid==0x84000000:self.x[0]=2
            elif fid==0x84000008:self.stopped=True;self.stop_reason="psci-system-off"
            elif fid==0x8400000a:self.x[0]=0 if self.x[1] in (0x84000000,0x84000008,0x8400000a) else MASK
            else:self.x[0]=MASK
        elif w&0xfffff0ff in (0xd50340df,0xd50340ff):
            if self.el!=1:raise Trap("EL0 DAIF")
            m=(w>>8&15)<<6
            self.daif=self.daif|m if w&0xff==0xdf else self.daif&~m
        elif w in (0xd503211f,0xd503215f,0xd503219f,0xd50321df,0xd503231f,0xd503233f,0xd503235f,0xd503237f,0xd503239f,0xd50323bf,0xd50323df,0xd50323ff,0xd50320ff):
            # PAuth instructions in the architectural HINT space are NOP when
            # FEAT_PAuth is absent. Do not claim or emulate authentication.
            if self.sys["id_aa64isar1"]&0xff000ff0:raise Trap("A64 PAuth feature unsupported")
        elif w==0xd503229f:pass # CSDB: no speculative execution in this functional core
        elif w&0xfffff09f==0xd503309f or w in (0xd503201f,0xd503203f,0xd503205f,0xd503207f,0xd503209f,0xd50320bf,0xd503241f,0xd503245f,0xd503249f,0xd50324df):pass # barriers / functional single-CPU event/wait hints (no timed sleep)
        elif w&0xfff80000==0xd5080000 and self.el==1:
            self.mem.cache.clear()
            # Selected cache/TLB maintenance: no caches or TLB; reject unknown sys ops.
            if w&0xffffffe0 not in (0xd508871f&~31,0xd508831f&~31,0xd5088720,0xd50883e0,0xd5088320,0xd5088360,0xd50883a0,0xd5088760,0xd50887e0,0xd50b7a20,0xd50b7b20,0xd50b7e20,0xd5087620,0xd508751f&~31,0xd508711f&~31,0xd50b7520):
                raise Trap("unsupported A64 SYS instruction")
        elif w&0x1f000000==0x10000000:
            imm=sx((w>>29&3)|((w>>5&0x7ffff)<<2),21)
            self.wr(rd,(self.pc&~4095)+(imm<<12) if w>>31 else self.pc+imm)
        elif w&0x1f000000==0x11000000:
            flags=bool(w&(1<<29));imm=(w>>10&4095)<<(12 if w&(1<<22) else 0)
            self.wr(rd,self.arithmetic(self.reg(rn,True),imm,width,bool(w&(1<<30)),flags),width,not flags)
        elif w&0x1f200000==0x0b000000:
            flags=bool(w&(1<<29));k=w>>22&3
            if k==3:raise Trap("A64 arithmetic shift")
            self.wr(rd,self.arithmetic(self.reg(rn),self.shift(self.reg(rm),k,w>>10&63,width),width,bool(w&(1<<30)),flags),width)
        elif w&0x1f200000==0x0b200000:
            flags=bool(w&(1<<29));option=w>>13&7;shift=w>>10&7
            if shift>4:raise Trap("A64 extend shift")
            bits=(8,16,32,64)[option&3];v=self.reg(rm)&mask(bits)
            if option&4:v=sx(v,bits)
            self.wr(rd,self.arithmetic(self.reg(rn,True),v<<shift,width,bool(w&(1<<30)),flags),width,not flags)
        elif w&0x1f000000==0x0a000000 or w&0x1f800000==0x12000000:
            op=w>>29&3
            if w&0x1f000000==0x0a000000:
                b=self.shift(self.reg(rm),w>>22&3,w>>10&63,width)
                if w&(1<<21):b=~b
            else:b,_=bitmasks(w>>22&1,w>>10&63,w>>16&63,width,True)
            a=self.reg(rn);res=(a|b if op==1 else a^b if op==2 else a&b)&mask(width);self.wr(rd,res,width,sp=(w&0x1f800000==0x12000000 and op!=3))
            if op==3:self.nzcv=(bool(res&(1<<(width-1)))<<3)|((res==0)<<2)
        elif w&0x1f800000==0x13000000:
            op=w>>29&3;s=w>>10&63;r=w>>16&63;n=w>>22&1
            if n!=(width==64) or s>=width or r>=width or op==3:raise Trap("A64 bitfield encoding")
            wm,tm=bitmasks(n,s,r,width,False);src=self.reg(rn);bot=ror(src,r,width)&wm
            if op==0:out=(mask(width) if src>>s&1 else 0)&~tm|bot&tm
            elif op==1:
                old=self.reg(rd);out=(old&~tm)|(((old&~wm)|bot)&tm)
            else:out=bot&tm
            self.wr(rd,out,width)
        elif w&0x1f800000==0x13800000:
            n=w>>22&1;shift=w>>10&63
            if n!=(width==64) or shift>=width:raise Trap("A64 EXTR width")
            self.wr(rd,((self.reg(rn)&mask(width))<<width|self.reg(rm)&mask(width))>>shift,width)
        elif w&0xff000010==0x54000000:
            if self.cond(w&15):nxt=(self.pc+sx(w>>5&0x7ffff,19)*4)&MASK
        elif w&0x7e000000==0x36000000:
            bit=(w>>31)<<5|(w>>19&31)
            if bool(self.reg(rd)>>bit&1)==bool(w&(1<<24)):nxt=(self.pc+sx(w>>5&0x3fff,14)*4)&MASK
        elif w&0x3fe00410==0x3a400000: # CCMP/CCMN register or immediate
            if self.cond(w>>12&15):
                b=rm if w&(1<<11) else self.reg(rm)
                self.arithmetic(self.reg(rn),b,width,bool(w&(1<<30)),True)
            else:self.nzcv=w&15
        elif w&0x3fe00c00==0x1a800000 or w&0x3fe00c00==0x1a800400:
            v=self.reg(rn) if self.cond(w>>12&15) else self.reg(rm)
            if not self.cond(w>>12&15):
                if w&(1<<30):v=~v
                if w&(1<<10):v+=1
            self.wr(rd,v,width)
        elif w&0xff600000==0x9b200000: # SMADDL / UMADDL, subtract variant
            a=self.reg(rn)&0xffffffff;b=self.reg(rm)&0xffffffff
            if not w&(1<<23):a,b=sx(a,32),sx(b,32)
            product=a*b;acc=self.reg(w>>10&31)
            self.wr(rd,acc-product if w&(1<<15) else acc+product)
        elif w&0xff60fc00==0x9b407c00: # SMULH / UMULH
            a,b=self.reg(rn),self.reg(rm)
            if not w&(1<<23):a,b=sx(a,64),sx(b,64)
            self.wr(rd,(a*b)>>64)
        elif w&0x1fe00000==0x1b000000:
            a=self.reg(rn)*self.reg(rm);b=self.reg(w>>10&31);self.wr(rd,b-a if w&(1<<15) else b+a,width)
        elif w&0x7fe00000==0x5ac00000: # one-source bit operations
            if rm:raise Trap("A64 one-source reserved encoding")
            op=w>>10&63;a=self.reg(rn)&mask(width)
            if op==0:res=int(f"{a:0{width}b}"[::-1],2)
            elif op in (1,2,3):
                n=1<<op
                if n>width//8:raise Trap("A64 REV width")
                raw=a.to_bytes(width//8,"little");res=int.from_bytes(b"".join(raw[j:j+n][::-1] for j in range(0,len(raw),n)),"little")
            elif op==4:res=width-a.bit_length()
            elif op==5:res=width-(a^mask(width) if a>>(width-1) else a).bit_length()-1
            else:raise Trap("unsupported A64 one-source")
            self.wr(rd,res,width)
        elif w&0x1fe0fc00==0x1a000000: # ADC/SBC
            a=self.reg(rn)&mask(width);b=self.reg(rm)&mask(width);c=(self.nzcv>>1)&1
            if w&(1<<30):b^=mask(width)
            full=a+b+c;res=full&mask(width)
            if w&(1<<29):
                sign=1<<(width-1);self.nzcv=(bool(res&sign)<<3)|((res==0)<<2)|((full>mask(width))<<1)|bool(~(a^b)&(a^res)&sign)
            self.wr(rd,res,width)
        elif w&0x7fe00000==0x1ac00000:
            op=w>>10&63;a=self.reg(rn)&mask(width);b=self.reg(rm)&mask(width)
            if op in (2,3):
                if op==3:a,b=sx(a,width),sx(b,width)
                q=abs(a)//abs(b) if b else 0
                if (a<0)!=(b<0):q=-q
                self.wr(rd,q,width)
            elif op in (8,9,10,11):self.wr(rd,self.shift(a,op-8,b%width,width),width)
            else:raise Trap("unsupported two-source A64")
        elif w&0x3fa00000==0x08200000: # LDXP/LDAXP/STXP/STLXP
            size=1<<(w>>30);addr=self.reg(rn,True);load=bool(w&(1<<22));rs=w>>16&31;rt2=w>>10&31
            if size not in (4,8) or load and rs!=31:raise Trap("reserved paired exclusive")
            n=size*2
            if addr%n:raise Abort(addr,0x21,False,not load)
            pa=self.translate(addr,not load)
            if not self.mem.contains(pa,n):raise Abort(addr,0x10,False,not load)
            if load:
                value=self.access(addr,n);self.reservation=(pa,n)
                self.wr(rd,value,8*size);self.wr(rt2,value>>(8*size),8*size)
            else:
                ok=self.reservation==(pa,n);self.reservation=None
                if ok:self.access(addr,n,(self.reg(rd)&mask(size*8))|((self.reg(rt2)&mask(size*8))<<(size*8)))
                self.wr(rs,int(not ok),32)
        elif w&0x3f207c00==0x08007c00: # single-register exclusives and acquire/release
            size=1<<(w>>30);addr=self.reg(rn,True);load=bool(w&(1<<22));ordered=bool(w&(1<<23));rs=w>>16&31
            if addr%size:raise Abort(addr,0x21,False,not load)
            if ordered:
                if rs!=31 or not w&(1<<15):raise Trap("reserved acquire/release encoding")
                if load:self.wr(rd,self.access(addr,size))
                else:self.access(addr,size,self.reg(rd))
            elif load:
                if rs!=31:raise Trap("reserved exclusive load")
                value=self.access(addr,size);pa=self.translate(addr)
                if not self.mem.contains(pa,size):raise Abort(addr,0x10)
                self.reservation=(pa,size);self.wr(rd,value)
            else:
                pa=self.translate(addr,True)
                if not self.mem.contains(pa,size):raise Abort(addr,0x10,False,True)
                ok=self.reservation==(pa,size);self.reservation=None
                if ok:self.access(addr,size,self.reg(rd))
                self.wr(rs,int(not ok),32)
        elif w&0xfffff0ff==0xd503305f:self.reservation=None # CLREX
        elif w&0x3a000000==0x28000000 and not w&(1<<26):
            opc=w>>30;mode=w>>23&3;load=bool(w&(1<<22));rt2=w>>10&31
            if opc==3 or opc==1 and not load:raise Trap("A64 pair encoding")
            size=8 if opc==2 else 4;base=self.reg(rn,True);off=sx(w>>15&127,7)*size;addr=(base+(0 if mode==1 else off))&MASK
            if load:
                a,b=self.access(addr,size),self.access((addr+size)&MASK,size)
                if opc==1:a,b=sx(a,32),sx(b,32)
                self.wr(rd,a);self.wr(rt2,b)
            else:self.access(addr,size,self.reg(rd));self.access((addr+size)&MASK,size,self.reg(rt2))
            if mode in (1,3):self.wr(rn,base+off,sp=True)
        elif w&0x3b000000==0x39000000 and not w&(1<<26):
            size=1<<(w>>30);addr=(self.reg(rn,True)+(w>>10&4095)*size)&MASK;self.loadstore(w,addr,size,w>>22&3,rd)
        elif w&0x3b200000==0x38000000 and not w&(1<<26):
            size=1<<(w>>30);base=self.reg(rn,True);off=sx(w>>12&511,9);mode=w>>10&3
            addr=(base+(0 if mode==1 else off))&MASK;self.loadstore(w,addr,size,w>>22&3,rd)
            if mode in (1,3):self.wr(rn,base+off,sp=True)
        elif w&0x3b200c00==0x38200800 and not w&(1<<26):
            size=1<<(w>>30);opt=w>>13&7;off=self.reg(rm)
            if opt in (2,6):off&=0xffffffff
            elif opt not in (3,7):raise Trap("A64 register offset option")
            if opt&4:off=sx(off,32 if opt==6 else 64)
            if w&(1<<12):off*=size
            self.loadstore(w,(self.reg(rn,True)+off)&MASK,size,w>>22&3,rd)
        elif w&0x3b000000==0x18000000 and not w&(1<<26):
            op=w>>30;addr=(self.pc+sx(w>>5&0x7ffff,19)*4)&MASK
            if op==3:pass # PRFM
            elif op==2:self.wr(rd,sx(self.access(addr,4),32))
            else:self.wr(rd,self.access(addr,4<<op))
        else:
            super().execute(w);self.steps-=1;return
        if nxt&3:raise Abort(nxt,0x21,True)
        self.pc=nxt
    def step(self):
        if self.stopped:raise Trap("A64 already stopped")
        if self.steps>=self.budget:raise Trap("A64 native step budget")
        if not self.daif&128 and self.gic.pending():self.exception(0,self.pc,irq=True)
        else:
            pc=self.pc
            try:self.execute_instruction(self.access(pc,4,execute=True))
            except Abort as e:
                ec=(0x20 if self.el==0 else 0x21) if e.instruction else (0x24 if self.el==0 else 0x25)
                self.exception((ec<<26)|(1<<25)|(int(e.write)<<6)|e.status,pc,e.address)
        self.steps+=1

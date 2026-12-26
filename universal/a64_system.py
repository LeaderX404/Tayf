"""AArch64 EL1h/EL0 stage-1 reference witness, 4KiB pages, TTBR0 only.

No SMMU/EL2/EL3, TLB, interrupts, ASIDs, block descriptors or real board.
Only the listed system registers, A64 scalar subset and synchronous traps.
"""
from dataclasses import dataclass
from .a64 import Machine as Scalar, MASK64
from .rv32 import Trap
from .fabric import Aperture

RAM=1<<20
# MSR instruction encodings with Rt=0; MRS adds bit 21.
SYS={
    0xD5181000:"sctlr",0xD5182000:"ttbr0",0xD5182040:"tcr",
    0xD518C000:"vbar",0xD5184020:"elr",0xD5184000:"spsr",
    0xD5184100:"sp_el0",0xD5185200:"esr",0xD5186000:"far",
}
PA_MASK=0x0000FFFFFFFFF000
TCR=(1<<23)|16  # EPD1, TG0=4 KiB, 48-bit input, 32-bit output

@dataclass(frozen=True)
class Abort(Exception):
    address: int
    status: int
    instruction: bool=False
    write: bool=False


class Machine(Scalar):
    def __init__(self,code=b"",base=0x1000,*,aperture=None):
        super().__init__(b"\0"*4,base)
        if type(code) is not bytes or base%4 or not 0<=base<=RAM-len(code) or len(code)%4:
            raise ValueError("invalid A64 system image")
        if aperture is not None and type(aperture) is not Aperture:
            raise ValueError("invalid A64 fabric aperture")
        self.aperture=aperture
        self.ram=bytearray(RAM)
        self.ram[base:base+len(code)]=code
        self.el=1
        self.sys={name:0 for name in SYS.values()}
        self.sp_el1=0
        self.exceptions=[]

    def physical(self,addr,size,write=None):
        if not 0<=addr<=RAM-size:
            raise Trap("A64 physical access fault")
        if write is not None:
            self.ram[addr:addr+size]=(write&((1<<(size*8))-1)).to_bytes(size,"little")
            return
        return int.from_bytes(self.ram[addr:addr+size],"little")

    def translate(self,va,write=False,execute=False):
        if not self.sys["sctlr"]&1:
            return va
        if self.sys["tcr"]!=TCR:
            raise Trap("unsupported TCR configuration")
        if not 0<=va<1<<48:
            raise Abort(va,0,execute,write)
        table=self.sys["ttbr0"]
        for level,shift in enumerate((39,30,21,12)):
            if table&4095 or not 0<=table<=RAM-4096:
                raise Trap("invalid A64 table address")
            d=self.physical(table+((va>>shift)&511)*8,8)
            if d&3!=3:
                raise Abort(va,4+level,execute,write)
            if level<3:
                if d&0xFFFF000000000000:
                    raise Trap("table hierarchical attributes unsupported")
                table=d&PA_MASK
            else:
                if not d&(1<<10):
                    raise Abort(va,11,execute,write)  # AF level 3
                ap=(d>>6)&3
                if (self.el==0 and not ap&1 or write and ap&2 or
                    execute and d&(1<<(54 if self.el==0 else 53))):
                    raise Abort(va,15,execute,write)
                return (d&PA_MASK)|(va&4095)
        raise Trap("invalid page walk")

    def access(self,addr,size,write=None,execute=False):
        if execute and addr&3:
            raise Abort(addr,0x21,True)
        mapped=[self.translate(addr+i,write=write is not None,execute=execute) for i in range(size)]
        if self.aperture is not None and not execute and mapped==list(range(mapped[0],mapped[0]+size)) and self.aperture.contains(mapped[0],size):
            try:
                if write is None:
                    return int.from_bytes(self.aperture.read(mapped[0],size),"little")
                self.aperture.write(mapped[0],size,write)
                return
            except Trap as exc:
                raise Abort(addr,0x10,execute,write is not None) from exc
        if any(not 0<=p<RAM for p in mapped):
            raise Abort(addr,0x10,execute,write is not None)
        if write is None:
            return sum(self.ram[p]<<(8*i) for i,p in enumerate(mapped))
        for i,p in enumerate(mapped):
            self.ram[p]=(write>>(8*i))&255

    def exception(self,esr,return_pc,far=None):
        if len(self.exceptions)>=4096:
            raise Trap("A64 exception budget")
        origin=self.el
        if origin==0:
            self.sys["sp_el0"],self.sp=self.sp,self.sp_el1
        self.sys["elr"],self.sys["spsr"],self.sys["esr"]=return_pc,0 if origin==0 else 5,esr
        if far is not None:
            self.sys["far"]=far
        self.exceptions.append((origin,return_pc,esr,far))
        self.el=1
        self.pc=self.sys["vbar"]+(0x400 if origin==0 else 0x200)

    def step(self):
        if self.steps>=200000:
            raise Trap("A64 system step budget")
        start=self.pc
        try:
            w=self.access(start,4,execute=True)
            self.system_instruction(w)
        except Abort as f:
            ec=(0x20 if self.el==0 else 0x21) if f.instruction else (0x24 if self.el==0 else 0x25)
            self.exception((ec<<26)|(1<<25)|(int(f.write)<<6)|f.status,start,f.address)
            self.steps+=1

    def system_instruction(self,w):
        rd=w&31
        nxt=(self.pc+4)&MASK64
        key=w&0xFFFFFFE0
        if key in SYS or key^0x00200000 in SYS:
            if self.el!=1:
                self.exception((0x00<<26)|(1<<25),self.pc)
                self.steps+=1
                return
            if key in SYS:
                name=SYS[key]
                value=self.reg(rd)
                if name=="ttbr0" and (value&4095 or value>=RAM) or name=="vbar" and value&2047:
                    raise Trap("unsupported aligned system register value")
                if name=="tcr" and value!=TCR:
                    raise Trap("unsupported TCR")
                if name=="sctlr" and value&~1:
                    raise Trap("only SCTLR.M modeled")
                self.sys[name]=value
            else:
                name=SYS[key^0x00200000]
                if rd!=31:
                    self.x[rd]=self.sys[name]
        elif w==0xD69F03E0:  # ERET
            if self.el!=1 or self.sys["spsr"] not in (0,5):
                raise Trap("unsupported ERET state")
            nxt=self.sys["elr"]
            if nxt&3:
                raise Trap("misaligned ELR")
            if self.sys["spsr"]==0:
                self.sp_el1,self.sp=self.sp,self.sys["sp_el0"]
                self.el=0
        elif w&0xFFE0001F==0xD4000001:  # SVC
            self.exception((0x15<<26)|(1<<25)|((w>>5)&65535),nxt)
            self.steps+=1
            return
        elif w&0x3F800000==0x39000000:  # LDR/STR unsigned immediate
            size=1<<(w>>30)
            addr=(self.reg((w>>5)&31,sp=True)+((w>>10)&4095)*size)&MASK64
            if w&(1<<22):
                value=self.access(addr,size)
                if rd!=31:
                    self.x[rd]=value
            else:
                self.access(addr,size,self.reg(rd))
        elif w in (0xD503201F,0xD5033FDF,0xD5033F9F):  # NOP/ISB/DSB SY
            pass
        else:
            event=self.execute(w)
            if event is not None:
                raise Trap("unexpected scalar store path")
            return
        self.pc,self.steps=nxt,self.steps+1

    def run(self,steps):
        if type(steps) is not int or not 0<=steps<=200000-self.steps:
            raise ValueError("A64 run budget")
        for _ in range(steps):
            self.step()

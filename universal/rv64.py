"""Bounded RV64 integer / M-mode and U-mode reference witness.

Physical RAM only; no S-mode, PMP, Sv39, caches, compressed or atomic ISA.
Unknown/illegal instructions enter the direct M-mode trap handler.
"""
from dataclasses import dataclass
from .rv32 import Trap, sx
from .fabric import Aperture

MASK=(1<<64)-1
RAM=1<<20
MSTATUS, MIE, MTVEC, MSCRATCH, MEPC, MCAUSE, MTVAL, MIP = (0x300,0x304,0x305,0x340,0x341,0x342,0x343,0x344)
MTIMER=1<<7
MSTATUS_MASK=(3<<11)|(1<<7)|(1<<3)
MTIME=0x0200BFF8
MTIMECMP=0x02004000

@dataclass(frozen=True)
class Fault(Exception):
    cause: int
    value: int


class Machine:
    def __init__(self,code=b"",base=0x1000,*,aperture=None):
        if type(code) is not bytes or base%4 or not 0<=base<=RAM-len(code) or len(code)%4:
            raise ValueError("invalid RV64 image")
        if aperture is not None and (type(aperture) is not Aperture or aperture.base<=MTIME<aperture.base+aperture.fabric.size or aperture.base<=MTIMECMP<aperture.base+aperture.fabric.size):
            raise ValueError("invalid RV64 fabric aperture")
        self.aperture=aperture
        self.ram=bytearray(RAM)
        self.ram[base:base+len(code)]=code
        self.pc=base
        self.regs=[0]*32
        self.mode=3
        self.csrs={k:0 for k in (MSTATUS,MIE,MTVEC,MSCRATCH,MEPC,MCAUSE,MTVAL)}
        self.mtime=0
        self.mtimecmp=MASK
        self.steps=0
        self.traps=[]

    def memory(self,addr,size,write=None,fetch=False):
        cause=0 if fetch else 6 if write is not None else 4
        if addr%size:
            raise Fault(cause,addr)
        if not fetch and self.mode==3 and size==8 and addr in (MTIME,MTIMECMP):
            if write is None:
                return self.mtime if addr==MTIME else self.mtimecmp
            if addr==MTIME:
                self.mtime=write&MASK
            else:
                self.mtimecmp=write&MASK
            return
        if self.aperture is not None and not fetch and self.aperture.contains(addr,size):
            try:
                if write is None:
                    return int.from_bytes(self.aperture.read(addr,size),"little")
                self.aperture.write(addr,size,write)
                return
            except Trap as exc:
                raise Fault(cause+1,addr) from exc
        if not 0<=addr<=RAM-size:
            raise Fault(cause+1,addr)
        if write is None:
            return int.from_bytes(self.ram[addr:addr+size],"little")
        self.ram[addr:addr+size]=(write&((1<<(8*size))-1)).to_bytes(size,"little")

    def csr_read(self,csr):
        if self.mode!=3 or csr not in (*self.csrs,MIP):
            raise Fault(2,self.word)
        if csr==MIP:
            return MTIMER if self.mtime>=self.mtimecmp else 0
        return self.csrs[csr]

    def csr_write(self,csr,value):
        if csr not in self.csrs:
            raise Fault(2,self.word)
        if csr==MSTATUS and (value&~MSTATUS_MASK or (value>>11)&3 not in (0,3)):
            raise Fault(2,self.word)
        if csr==MIE and value&~MTIMER:
            raise Fault(2,self.word)
        if csr in (MTVEC,MEPC) and value&3:
            raise Fault(2,self.word)
        self.csrs[csr]=value&MASK

    def trap(self,cause,value,interrupt=False):
        if len(self.traps)>=4096:
            raise Trap("RV64 trap trace budget")
        status=self.csrs[MSTATUS]
        self.csrs[MSTATUS]=(self.mode<<11)|(((status>>3)&1)<<7)
        self.csrs[MEPC]=self.pc
        self.csrs[MCAUSE]=cause|((1<<63) if interrupt else 0)
        self.csrs[MTVAL]=value&MASK
        self.traps.append((self.mode,self.pc,self.csrs[MCAUSE],value&MASK))
        self.pc=self.csrs[MTVEC]
        self.mode=3

    def step(self):
        if self.steps>=200000:
            raise Trap("RV64 step budget")
        if self.mtime>=self.mtimecmp and self.csrs[MIE]&MTIMER and (self.mode!=3 or self.csrs[MSTATUS]&8):
            self.trap(7,0,True)
        else:
            try:
                self.word=self.memory(self.pc,4,fetch=True)
                self.execute(self.word)
            except Fault as f:
                self.trap(f.cause,f.value)
        self.steps+=1
        self.mtime=(self.mtime+1)&MASK

    def execute(self,w):
        op,rd,f3=w&127,(w>>7)&31,(w>>12)&7
        r1,r2,f7=(w>>15)&31,(w>>20)&31,w>>25
        a,b=self.regs[r1],self.regs[r2]
        imm=sx(w>>20,12)
        nxt=(self.pc+getattr(self,"instruction_length",4))&MASK
        val=0
        def bad():
            raise Fault(2,w)
        if op in (0x37,0x17):
            val=sx(w&0xFFFFF000,32)+(self.pc if op==0x17 else 0)
        elif op==0x6F:
            off=((w>>31)<<20)|(((w>>12)&255)<<12)|(((w>>20)&1)<<11)|(((w>>21)&1023)<<1)
            val,nxt=nxt,(self.pc+sx(off,21))&MASK
        elif op==0x67 and f3==0:
            val,nxt=nxt,(a+imm)&(MASK^1)
        elif op==0x63:
            cond={0:a==b,1:a!=b,4:sx(a,64)<sx(b,64),5:sx(a,64)>=sx(b,64),6:a<b,7:a>=b}
            if f3 not in cond:
                bad()
            if cond[f3]:
                off=((w>>31)<<12)|(((w>>7)&1)<<11)|(((w>>25)&63)<<5)|(((w>>8)&15)<<1)
                nxt=(self.pc+sx(off,13))&MASK
            rd=0
        elif op==3:
            if f3>6:
                bad()
            size=1<<(f3&3)
            val=self.memory((a+imm)&MASK,size)
            if f3<4:
                val=sx(val,size*8)
        elif op==0x23:
            if f3>3:
                bad()
            self.memory((a+sx((f7<<5)|rd,12))&MASK,1<<f3,write=b)
            rd=0
        elif op in (0x13,0x33,0x1B,0x3B):
            immediate=op in (0x13,0x1B)
            narrow=op in (0x1B,0x3B)
            width=32 if narrow else 64
            mask=(1<<width)-1
            a&=mask
            b&=mask
            rhs=(imm&mask) if immediate else b
            if not immediate and f7==1: # M arithmetic
                if narrow and f3 not in (0,4,5,6,7):
                    bad()
                sa,sb=sx(a,width),sx(b,width)
                if f3==0: val=a*b
                elif f3==1: val=(sa*sb)>>width
                elif f3==2: val=(sa*b)>>width
                elif f3==3: val=(a*b)>>width
                elif b==0: val=mask if f3 in (4,5) else a
                elif f3 in (5,7): val=a//b if f3==5 else a%b
                else:
                    q=abs(sa)//abs(sb)
                    if (sa<0)!=(sb<0): q=-q
                    val=q if f3==4 else sa-q*sb
            elif f3==0:
                if immediate or f7==0:
                    val=a+rhs
                elif f7==32:
                    val=a-b
                else: bad()
            elif f3 in (1,5):
                count=(w>>20)&(width-1) if immediate else b&(width-1)
                mode=(w>>(25 if narrow else 26)) if immediate else f7
                arithmetic=0x20 if narrow or not immediate else 0x10
                if f3==1 and mode==0: val=a<<count
                elif f3==5 and mode==0: val=a>>count
                elif f3==5 and mode==arithmetic: val=sx(a,width)>>count
                else: bad()
            else:
                if narrow or (not immediate and f7!=0):
                    bad()
                val={2:lambda:int(sx(a,width)<sx(rhs,width)),3:lambda:int(a<rhs),
                     4:lambda:a^rhs,6:lambda:a|rhs,7:lambda:a&rhs}[f3]()
            if narrow:
                val=sx(val&0xFFFFFFFF,32)
        elif op==0x0F and f3==0:
            rd=0  # sequential single hart
        elif w==0x00000073:
            raise Fault(8 if self.mode==0 else 11,0)
        elif w==0x00100073:
            raise Fault(3,self.pc)
        elif w==0x30200073:
            if self.mode!=3:
                bad()
            status=self.csrs[MSTATUS]
            nxt=self.csrs[MEPC]
            self.mode=(status>>11)&3
            self.csrs[MSTATUS]=128|(((status>>7)&1)<<3)
            rd=0
        elif op==0x73 and f3 in (1,2,3,5,6,7):
            csr=w>>20
            old=self.csr_read(csr)
            operand=r1 if f3>=5 else a
            kind=f3&3
            if kind==1 or r1!=0:
                self.csr_write(csr,operand if kind==1 else old|operand if kind==2 else old&~operand)
            val=old
        else:
            bad()
        if nxt&(getattr(self,"instruction_alignment",4)-1):
            raise Fault(0,nxt)
        if rd:
            self.regs[rd]=val&MASK
        self.pc=nxt

    def run(self,steps):
        if type(steps) is not int or not 0<=steps<=200000-self.steps:
            raise ValueError("RV64 run budget")
        for _ in range(steps):
            self.step()

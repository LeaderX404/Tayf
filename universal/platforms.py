"""Shared virtio-mmio Ethernet peripheral on RV64 and A64 reference boards."""
from .rv64_supervisor import Machine as RV,Fault,MSTATUS,MIE,MIP,STVEC,SEPC,SCAUSE,STVAL,SSTATUS,MASK
from .a64_system import Machine as ARM,Abort
from .virtio_net import Net,BASE
from .virtio_block import Block,BASE as BLOCK_BASE
from .rv32 import Trap
from .gicv2 import GIC,DIST,CPU
from .plic import PLIC,BASE as PLIC_BASE,SIZE as PLIC_SIZE
MIDELEG,SIE,SIP=0x303,0x104,0x144
SEIP=1<<9
class RiscV(RV):
    def __init__(self,*a,disk=None,**k):
        super().__init__(*a,**k);self.net=Net(self.ram);self.block=Block(self.ram,disk) if disk is not None else None
        self.plic=PLIC({1:lambda:bool(self.net.irq),2:lambda:bool(self.block and self.block.irq)})
        self.csrs[MIDELEG]=0
    def csr_read(self,c):
        if c in (SIE,SIP) and self.mode>=1:
            return self.csrs[MIE]&self.csrs[MIDELEG] if c==SIE else (SEIP if self.plic.candidate() else 0)&self.csrs[MIDELEG]
        if c==MIP and self.mode==3:return super().csr_read(c)|(SEIP if self.plic.candidate() else 0)
        return super().csr_read(c)
    def csr_write(self,c,v):
        if c==SIE and self.mode>=1:
            self.csrs[MIE]=(self.csrs[MIE]&~self.csrs[MIDELEG])|(v&self.csrs[MIDELEG]);return
        if c==MIE and self.mode==3:
            if v&~(SEIP|128):raise Fault(2,self.word)
            self.csrs[MIE]=v;return
        if c==MIDELEG and self.mode==3:
            if v&~SEIP:raise Fault(2,self.word)
            self.csrs[c]=v;return
        super().csr_write(c,v)
    def step(self):
        if self.steps>=200000:raise Trap("RV64 platform budget")
        s=self.csrs[MSTATUS]
        if self.mode!=3 and self.plic.candidate() and self.csrs[MIDELEG]&self.csrs[MIE]&SEIP and (self.mode==0 or s&2):
            if len(self.traps)>=4096:raise Trap("RV64 trap trace budget")
            self.csrs[MSTATUS]=(s&~((1<<8)|(1<<5)|(1<<1)))|(self.mode<<8)|((s&2)<<4)
            cause=(1<<63)|9
            self.csrs[SEPC],self.csrs[SCAUSE],self.csrs[STVAL]=self.pc,cause,0
            self.traps.append((self.mode,self.pc,cause,0))
            self.mode,self.pc=1,self.csrs[STVEC]
            self.steps+=1;self.mtime=(self.mtime+1)&MASK
            return
        super().step()
    def memory(self,addr,size,write=None,fetch=False):
        pa=self.translate(addr,write is not None,fetch)
        if not fetch and (BASE<=pa<BASE+0x100 or self.block and BLOCK_BASE<=pa<BLOCK_BASE+0x108):
            dev,base=(self.net,BASE) if pa<BLOCK_BASE else (self.block,BLOCK_BASE)
            if size!=4 or pa%4:raise Fault(6 if write is not None else 4,addr)
            try:return dev.reg(pa-base,write)
            except Trap as exc:raise Fault(7 if write is not None else 5,addr) from exc
        if not fetch and PLIC_BASE<=pa<PLIC_BASE+PLIC_SIZE:
            if self.mode==0 or size!=4 or pa%4:raise Fault(7 if write is not None else 5,addr)
            try:return self.plic.reg(pa-PLIC_BASE,write)
            except Trap as exc:raise Fault(7 if write is not None else 5,addr) from exc
        return super().memory(addr,size,write,fetch)
class Arm64(ARM):
    def __init__(self,*a,disk=None,**k):
        super().__init__(*a,**k);self.net=Net(self.ram);self.block=Block(self.ram,disk) if disk is not None else None;self.gic=GIC(lambda:bool(self.net.irq or self.block and self.block.irq));self.irq_mask=True;self.irq_trace=[]
    def access(self,addr,size,write=None,execute=False):
        pa=self.translate(addr,write is not None,execute)
        if not execute and (BASE<=pa<BASE+0x100 or self.block and BLOCK_BASE<=pa<BLOCK_BASE+0x108):
            dev,base=(self.net,BASE) if pa<BLOCK_BASE else (self.block,BLOCK_BASE)
            if size!=4 or pa%4:raise Abort(addr,0x21,False,write is not None)
            try:return dev.reg(pa-base,write)
            except Trap as exc:raise Abort(addr,0x10,False,write is not None) from exc
        if not execute and (DIST<=pa<DIST+0x1000 or CPU<=pa<CPU+0x1000):
            if self.el!=1 or size!=4 or pa%4:raise Abort(addr,0x10,False,write is not None)
            try:return self.gic.reg(pa,write)
            except Trap as exc:raise Abort(addr,0x10,False,write is not None) from exc
        return super().access(addr,size,write,execute)
    def exception(self,esr,return_pc,far=None):
        masked=self.irq_mask
        super().exception(esr,return_pc,far)
        self.sys["spsr"]|=128 if masked else 0
        self.irq_mask=True
    def step(self):
        if self.steps>=200000:raise Trap("A64 platform budget")
        if self.gic.pending() and not self.irq_mask:
            if len(self.irq_trace)>=4096:raise Trap("GIC IRQ trace budget")
            self.irq_trace.append((self.el,self.pc))
            self.exception(0,self.pc);self.pc+=0x80
            self.steps+=1
            return
        super().step()
    def system_instruction(self,w):
        if w in (0xd50342df,0xd50342ff): # DAIFSet/Clr #2
            if self.el!=1:raise Trap("DAIF access")
            self.irq_mask=w==0xd50342df;self.pc+=4;self.steps+=1;return
        if w==0xd69f03e0:
            state=self.sys["spsr"]
            if state&~133:raise Trap("unsupported SPSR")
            self.sys["spsr"]=state&~128
            try:super().system_instruction(w)
            finally:self.sys["spsr"]=state
            self.irq_mask=bool(state&128);return
        super().system_instruction(w)

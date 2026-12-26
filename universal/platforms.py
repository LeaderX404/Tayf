"""Shared virtio-mmio Ethernet peripheral on RV64 and A64 reference boards."""
from .rv64_supervisor import Machine as RV,Fault
from .a64_system import Machine as ARM,Abort
from .virtio_net import Net,BASE
from .rv32 import Trap
from .gicv2 import GIC,DIST,CPU
class RiscV(RV):
    def __init__(self,*a,**k):
        super().__init__(*a,**k);self.net=Net(self.ram)
    def memory(self,addr,size,write=None,fetch=False):
        pa=self.translate(addr,write is not None,fetch)
        if not fetch and BASE<=pa<BASE+0x100:
            if size!=4 or pa%4:raise Fault(6 if write is not None else 4,addr)
            try:return self.net.reg(pa-BASE,write)
            except Trap as exc:raise Fault(7 if write is not None else 5,addr) from exc
        return super().memory(addr,size,write,fetch)
class Arm64(ARM):
    def __init__(self,*a,**k):
        super().__init__(*a,**k);self.net=Net(self.ram);self.gic=GIC(lambda:bool(self.net.irq));self.irq_mask=True;self.irq_trace=[]
    def access(self,addr,size,write=None,execute=False):
        pa=self.translate(addr,write is not None,execute)
        if not execute and BASE<=pa<BASE+0x100:
            if size!=4 or pa%4:raise Abort(addr,0x21,False,write is not None)
            try:return self.net.reg(pa-BASE,write)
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

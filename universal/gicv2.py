"""Single CPU GICv2 witness: one level-triggered SPI (48), fixed priority.
Distributor and CPU interface MMIO; only group-0 uniprocessor behavior.
"""
from .rv32 import Trap
DIST=0x08000000
CPU=0x08010000
SPI=48
class GIC:
    def __init__(self,line):
        self.line=line;self.enabled=False;self.dist=False;self.cpu=False;self.pmr=0;self.active=False
    def pending(self):
        return self.dist and self.cpu and self.enabled and self.pmr>0x80 and self.line() and not self.active
    def reg(self,addr,value=None):
        base=DIST if addr<CPU else CPU;off=addr-base
        if off%4:raise Trap("GIC alignment")
        if base==DIST:
            if value is None:
                if off==0:return int(self.dist)
                if off==4:return 1 # 64 interrupts, 1 CPU
                if off in (0x104,0x184):return int(self.enabled)<<(SPI-32)
                raise Trap("GICD unsupported read")
            if off==0 and value in (0,1):self.dist=bool(value);return
            if off in (0x104,0x184) and not value&~(1<<(SPI-32)):
                if value:self.enabled=off==0x104
                return
            raise Trap("GICD unsupported write")
        if value is None:
            if off==0:return int(self.cpu)
            if off==4:return self.pmr
            if off==0xc:
                if not self.pending():return 1023
                self.active=True;return SPI
        elif off==0 and value in (0,1):self.cpu=bool(value);return
        elif off==4 and 0<=value<=255:self.pmr=value;return
        elif off==0x10 and value==SPI and self.active:self.active=False;return
        raise Trap("GICC unsupported access")

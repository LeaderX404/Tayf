"""Single-hart RISC-V PLIC, S-mode context 1, level sources 1 (net), 2 (block).
Standard priority, pending, enable, threshold, claim and completion offsets.
"""
from .rv32 import Trap
BASE=0x0c000000
SIZE=0x400000
class PLIC:
    def __init__(self,lines):
        self.lines=lines;self.priority={i:0 for i in lines};self.enable=0;self.threshold=0;self.active=set()
    def pending(self,i):return self.lines[i]() and i not in self.active
    def candidate(self):
        if not self.enable:return 0
        allowed=[i for i in self.lines if self.pending(i) and self.enable&(1<<i) and self.priority[i]>self.threshold]
        return min(allowed,key=lambda i:(-self.priority[i],i)) if allowed else 0
    def reg(self,off,value=None):
        if off%4:raise Trap("PLIC alignment")
        if off in (4,8):
            i=off//4
            if value is None:return self.priority[i]
            if not 0<=value<=7:raise Trap("PLIC priority")
            self.priority[i]=value;return
        if off==0x1000 and value is None:return sum(1<<i for i in self.lines if self.pending(i))
        if off==0x2080:
            if value is None:return self.enable
            if value&~6:raise Trap("PLIC enable mask")
            self.enable=value;return
        if off==0x201000:
            if value is None:return self.threshold
            if not 0<=value<=7:raise Trap("PLIC threshold")
            self.threshold=value;return
        if off==0x201004:
            if value is None:
                c=self.candidate()
                if c:self.active.add(c)
                return c
            if value not in self.active:raise Trap("PLIC completion")
            self.active.remove(value);return
        raise Trap("PLIC unsupported register")

"""Bounded physical RAM and minimal serial devices for native boot prototypes."""
from .rv32 import Trap

class TranslationCache:
    """Conservative page-walk memoization, not a timed architectural TLB.
    Invalidate on any CPU/DMA write to an observed page-table page.
    """
    def __init__(self):
        self.entries={};self.tables=set();self.enabled=True
    def clear(self):
        self.entries.clear();self.tables.clear()
    def get(self,key):
        return self.entries.get(key) if self.enabled else None
    def put(self,key,pa,pages):
        if not self.enabled:return
        if len(self.entries)>=32768:self.clear()
        self.tables.update(p>>12 for p in pages);self.entries[key]=pa&~4095
    def write(self,a,n):
        if self.tables and any(p in self.tables for p in range(a>>12,((a+n-1)>>12)+1)):
            self.clear()

class RAM:
    def __init__(self,base,size):
        if type(base) is not int or type(size) is not int or base%4096 or size%4096 or not 4096<=size<=512<<20 or not 0<=base<=2**64-size:
            raise ValueError("physical RAM configuration")
        self.base=base;self.data=bytearray(size);self.cache=TranslationCache()
    def contains(self,a,n):
        return n>0 and 0<=a-self.base<=len(self.data)-n
    def load(self,a,data):
        if not self.contains(a,len(data)):raise Trap("physical load outside RAM")
        i=a-self.base;self.cache.write(a,len(data));self.data[i:i+len(data)]=data
    def access(self,a,n,v=None):
        if not self.contains(a,n):raise Trap("physical access outside RAM")
        i=a-self.base
        if v is None:return int.from_bytes(self.data[i:i+n],"little")
        self.cache.write(a,n);self.data[i:i+n]=(v&((1<<(8*n))-1)).to_bytes(n,"little")

class UART:
    """Minimal TX-only polled NS16550 or PL011; no RX/IRQ/FIFO timing."""
    def __init__(self,kind):
        self.kind=kind;self.output=bytearray();self.regs={};self.limit=1<<20
    def emit(self,v):
        if len(self.output)>=self.limit:raise Trap("serial output budget")
        self.output.append(v&255)
    def access(self,off,n,v=None):
        if self.kind=="ns16550":
            if n!=1 or not 0<=off<8:raise Trap("NS16550 access")
            if v is None:
                if off==5:return 0x60
                if off==2:return 1
                return self.regs.get(off,0)
            if off==0 and not self.regs.get(3,0)&128:self.emit(v)
            else:self.regs[off]=v&255
        else:
            if n not in (1,2,4) or off%n or not 0<=off<0x1000:raise Trap("PL011 access")
            if v is None:
                if off==0x18:return 0x90
                if off in (0xfe0,0xfe4,0xfe8,0xfec,0xff0,0xff4,0xff8,0xffc):
                    return (0x11,0x10,0x14,0,0x0d,0xf0,0x05,0xb1)[(off-0xfe0)//4]
                return self.regs.get(off,0)
            if off==0:self.emit(v)
            else:self.regs[off]=v&0xffffffff

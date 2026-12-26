"""Bounded byte-addressed shared memory, capability windows, and logical DMA."""
from dataclasses import dataclass
from .rv32 import Trap

MAX_RAM=1<<20

@dataclass(frozen=True)
class Window:
    start: int
    size: int
    read: bool=True
    write: bool=False


class Fabric:
    def __init__(self,size,windows):
        if type(size) is not int or not 1<=size<=MAX_RAM:
            raise ValueError("fabric size")
        self._mem=bytearray(size)
        self._windows={}
        for actor,regions in windows.items():
            if type(actor) is not str or not actor or type(regions) is not tuple:
                raise ValueError("invalid actor/windows")
            for w in regions:
                if type(w) is not Window or type(w.start) is not int or type(w.size) is not int or not 0<=w.start<size or not 1<=w.size<=size-w.start:
                    raise ValueError("invalid memory window")
            self._windows[actor]=regions
        self.dma_bytes=0

    @property
    def size(self):
        return len(self._mem)

    def check(self,actor,addr,size,write=False):
        if type(addr) is not int or type(size) is not int or not 0<=addr<len(self._mem) or not 1<=size<=len(self._mem)-addr:
            raise Trap("fabric range")
        for w in self._windows.get(actor,()):
            if w.start<=addr and addr+size<=w.start+w.size and (w.write if write else w.read):
                return
        raise Trap("fabric permission")

    def read(self,actor,addr,size):
        self.check(actor,addr,size)
        return bytes(self._mem[addr:addr+size])

    def write(self,actor,addr,data):
        if type(data) is not bytes:
            raise Trap("fabric data must be bytes")
        self.check(actor,addr,len(data),True)
        self._mem[addr:addr+len(data)]=data

    def dma(self,actor,src,dst,size):
        # Validate both endpoints before any mutation; memmove semantics.
        self.check(actor,src,size)
        self.check(actor,dst,size,True)
        data=self.read(actor,src,size)
        self.write(actor,dst,data)
        self.dma_bytes+=size

    def snapshot(self):
        return bytes(self._mem)

@dataclass(frozen=True)
class Aperture:
    """Host-configured, non-executable guest physical address aperture."""
    fabric: Fabric
    actor: str
    base: int=0x10000000

    def __post_init__(self):
        if type(self.fabric) is not Fabric or type(self.actor) is not str or not self.actor or type(self.base) is not int or self.base<MAX_RAM or self.base%4096 or self.base+self.fabric.size>1<<32:
            raise ValueError("invalid fabric aperture")

    def contains(self,addr,size):
        return self.base<=addr and addr+size<=self.base+self.fabric.size

    def read(self,addr,size):
        if not self.contains(addr,size):
            raise Trap("aperture range")
        return self.fabric.read(self.actor,addr-self.base,size)

    def write(self,addr,size,value):
        if not self.contains(addr,size):
            raise Trap("aperture range")
        self.fabric.write(self.actor,addr-self.base,(value&((1<<(size*8))-1)).to_bytes(size,"little"))

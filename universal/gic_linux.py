"""Single-CPU GICv2 functional distributor/CPU interface for Linux prototype."""
from .rv32 import Trap
from .gicv2 import DIST,CPU

class GIC:
    def __init__(self,lines):
        self.lines=lines;self.enabled=0;self.software=0;self.active=set()
        self.dist=0;self.cpu=0;self.pmr=0;self.bpr=0;self.priorities=[0xa0]*64;self.config=[0]*4;self.group=[0]*2
    def bits(self):
        pending=self.software
        for n,line in self.lines.items():
            if line():pending|=1<<n
        for n in self.active:
            pending&=~(1<<n)
        return pending
    def candidate(self):
        if not self.dist&1 or not self.cpu&1:return 1023
        valid=self.bits()&self.enabled&0xffffffffffffffff
        if not valid:return 1023
        limit=self.pmr
        for n in self.active:
            limit=min(limit,self.priorities[n])
        best=1023
        while valid:
            bit=valid&-valid
            n=bit.bit_length()-1;valid^=bit
            priority=self.priorities[n]
            if priority<limit:
                best=n;limit=priority
        return best
    def pending(self):return self.candidate()!=1023
    def reg(self,addr,size,value=None):
        if size not in (1,4) or addr%size:raise Trap("GICv2 alignment")
        if DIST<=addr<DIST+0x1000:
            o=addr-DIST
            if 0x400<=o<0x440:
                start=o-0x400
                if value is None:return sum(self.priorities[start+j]<<(8*j) for j in range(size))
                for j in range(size):self.priorities[start+j]=(value>>(8*j))&255
                return
            if 0x800<=o<0x840:
                if value is None:return int.from_bytes(bytes([1])*size,"little")
                return # only CPU0 exists
            if size!=4:raise Trap("GICD word access")
            if o==0:
                if value is None:return self.dist
                self.dist=value&1;return
            if o in (4,8) and value is None:return 1 if o==4 else 0x0200043b
            v=value&0xffffffff if value is not None else None
            for start,kind in ((0x80,"group"),(0x100,"enable"),(0x180,"disable"),(0x200,"set-pending"),(0x280,"clear-pending"),(0x300,"set-active"),(0x380,"clear-active")):
                if start<=o<start+8:
                    idx=(o-start)//4;shift=idx*32
                    if kind=="group":
                        if v is None:return self.group[idx]
                        self.group[idx]=v;return
                    bits=self.enabled if kind in ("enable","disable") else self.bits() if kind.endswith("pending") else sum(1<<n for n in self.active)
                    if v is None:return bits>>shift&0xffffffff
                    if kind=="enable":self.enabled|=v<<shift
                    elif kind=="disable":self.enabled&=~(v<<shift)
                    elif kind=="set-pending":self.software|=v<<shift
                    elif kind=="clear-pending":self.software&=~(v<<shift)
                    else:
                        for n in range(32):
                            if v>>n&1:
                                if kind=="set-active":self.active.add(shift+n)
                                else:self.active.discard(shift+n)
                    return
            if 0xc00<=o<0xc10:
                i=(o-0xc00)//4
                if v is None:return self.config[i]
                self.config[i]=v;return
            if o==0xf00 and v is not None:
                if v>>24&3 in (0,2):self.software|=1<<(v&15)
                return
        elif CPU<=addr<CPU+0x2000 and size==4:
            o=addr-CPU
            if o in (0,4,8):
                k={0:"cpu",4:"pmr",8:"bpr"}[o]
                if value is None:return getattr(self,k)
                setattr(self,k,value&{0:1,4:255,8:7}[o]);return
            if 0xd0<=o<=0xdc:
                # Functional active-priority reset at CPU interface startup.
                # Active priority manipulation while interrupts are active is
                # deliberately unsupported rather than silently changing IAR/EOI.
                if self.active:raise Trap("GIC APR access with active interrupts")
                if value is None:return 0
                if value==0:return
                raise Trap("unsupported GIC APR nonzero write")
            if value is None:
                if o==0xfc:return 0x0202043b # GICC_IIDR: GICv2 functional interface
                if o==0xc:
                    n=self.candidate()
                    if n!=1023:self.active.add(n);self.software&=~(1<<n)
                    return n
                if o==0x14:return min((self.priorities[n] for n in self.active),default=255)
                if o==0x18:return self.candidate()
            elif o==0x10:
                n=value&1023
                if n not in self.active:raise Trap("GIC EOI without IAR")
                self.active.remove(n);return
        raise Trap("unsupported GICv2 register")

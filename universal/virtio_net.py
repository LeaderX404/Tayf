"""VirtIO 1.2 modern MMIO split-ring Ethernet loopback. No host network.
One device, two queues, VERSION_1, no offload/indirect/mergeable buffers.
"""
import struct
from .rv32 import Trap
BASE=0x10001000
MAXQ=16
HDR=12
class Net:
    def __init__(self,ram):
        if type(ram) is not bytearray:raise ValueError("guest RAM")
        self.ram=ram;self.reset()
    def reset(self):
        self.status=self.irq=self.sel=self.dsel=self.fsel=0
        self.features=0;self.queues=[dict(n=0,ready=0,desc=0,avail=0,used=0,last=0) for _ in range(2)]
        self.frames=[];self.tx_count=self.rx_count=0
    def range(self,a,n):
        if not 0<=a<=len(self.ram)-n or n<0:raise Trap("virtio DMA range")
    def read(self,a,n):
        self.range(a,n);return bytes(self.ram[a:a+n])
    def write(self,a,data):
        self.range(a,len(data));self.ram[a:a+len(data)]=data
    def get(self,a,n):return int.from_bytes(self.read(a,n),"little")
    def put(self,a,n,v):self.write(a,(v%(1<<(8*n))).to_bytes(n,"little"))
    def reg(self,off,write=None):
        if off%4 or not 0<=off<0x100:raise Trap("virtio MMIO register")
        q=self.queues[self.sel] if self.sel<2 else None
        if write is None:
            vals={0:0x74726976,4:2,8:1,12:0x54515946,0x10:int(self.fsel==1),0x34:MAXQ if q else 0,0x44:q["ready"] if q else 0,0x60:self.irq,0x70:self.status,0xfc:0}
            return vals.get(off,0)
        v=write&0xffffffff
        if off==0x70:
            if v==0:self.reset();return
            if v&~0x8f or self.status&~v or v&2 and not v&1 or v&8 and v&3!=3 or v&4 and not v&8:raise Trap("virtio status sequence")
            if v&8 and self.features!=1<<32:v&=~8;v&=~4
            self.status=v;return
        if off==0x14:self.fsel=v;return
        if off==0x24:self.dsel=v;return
        if off==0x20:
            if self.status&8 or self.dsel>1:raise Trap("virtio features locked")
            shift=self.dsel*32;self.features=(self.features&~(0xffffffff<<shift))|(v<<shift);return
        if off==0x30:self.sel=v;return
        if off==0x64:self.irq&=~v;return
        if off==0x50:
            if self.status&15!=15 or self.status&128 or v>=2 or not self.queues[v]["ready"]:raise Trap("virtio queue notify")
            self.process(v);return
        if not q or q["ready"]:raise Trap("virtio queue unavailable/locked")
        if off==0x38:
            if not 1<=v<=MAXQ or v&(v-1):raise Trap("virtio queue size")
            q["n"]=v
        elif off==0x44:
            if v!=1 or not q["n"] or self.status&8==0:raise Trap("virtio queue ready")
            n=q["n"];regions=[]
            for k,size,align in (("desc",16*n,16),("avail",6+2*n,2),("used",6+8*n,4)):
                a=q[k];self.range(a,size)
                if not a or a%align or any(a<b and a+size>c for c,b in regions):raise Trap("virtio ring layout")
                regions.append((a,a+size))
            # Ensure all queue control structures are disjoint.
            for other in self.queues:
                if other is q or not other["ready"]:continue
                for k,size in (("desc",16*other["n"]),("avail",6+2*other["n"]),("used",6+8*other["n"])):
                    if any(a<other[k]+size and b>other[k] for a,b in regions):raise Trap("overlapping queues")
            q["ready"]=1
        elif off in (0x80,0x84,0x90,0x94,0xa0,0xa4):
            k={0x80:"desc",0x90:"avail",0xa0:"used"}[off&~4];shift=32 if off&4 else 0
            q[k]=(q[k]&~(0xffffffff<<shift))|(v<<shift)
        else:raise Trap("unsupported virtio register")
    def chain(self,q,head,rx):
        seen=set();out=[];n=q["n"];total=0
        while True:
            if head>=n or head in seen:raise Trap("virtio descriptor cycle/index")
            seen.add(head);a,l,flags,nxt=struct.unpack("<QIHH",self.read(q["desc"]+16*head,16))
            if not l or flags&~3 or bool(flags&2)!=rx:raise Trap("virtio descriptor flags")
            self.range(a,l);total+=l
            if total>65536:raise Trap("virtio chain size")
            for other in self.queues:
                if not other["ready"]:continue
                for k,size in (("desc",16*other["n"]),("avail",6+2*other["n"]),("used",6+8*other["n"])):
                    if a<other[k]+size and a+l>other[k]:raise Trap("virtio data overlaps ring")
            if rx and any(a<b+m and a+l>b for b,m in out):raise Trap("virtio RX overlap")
            out.append((a,l))
            if not flags&1:return out
            head=nxt
    def process(self,index):
        q=self.queues[index];n=q["n"];rx=index==0
        count=(self.get(q["avail"]+2,2)-q["last"])&65535
        if count>n:raise Trap("virtio avail overrun")
        for _ in range(count):
            if rx and not self.frames:break
            head=self.get(q["avail"]+4+2*(q["last"]%n),2)
            chain=self.chain(q,head,rx);used=0
            if rx:
                data=bytes(HDR)+self.frames[0]
                if sum(l for _,l in chain)<len(data):raise Trap("virtio RX buffer too small")
                for a,l in chain:
                    part=data[used:used+l]
                    if part:self.write(a,part);used+=len(part)
                self.frames.pop(0);self.rx_count+=1
            else:
                data=b"".join(self.read(a,l) for a,l in chain)
                if not HDR+14<=len(data)<=HDR+1514 or any(data[:HDR]) or len(self.frames)>=MAXQ:raise Trap("virtio TX header/frame/budget")
                self.frames.append(data[HDR:]);self.tx_count+=1
            idx=self.get(q["used"]+2,2)
            self.write(q["used"]+4+8*(idx%n),struct.pack("<II",head,used))
            self.put(q["used"]+2,2,idx+1);q["last"]=(q["last"]+1)&65535
            if not self.get(q["avail"],2)&1:self.irq|=1
        if not rx and self.queues[0]["ready"]:self.process(0)

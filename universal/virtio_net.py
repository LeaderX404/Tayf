"""VirtIO 1.2 modern MMIO split-ring Ethernet loopback. No host network.
One device, two queues, VERSION_1, no offload/indirect/mergeable buffers.
"""
import struct
from .rv32 import Trap
BASE=0x10001000
MAXQ=16
HDR=12
class Net:
    device_id=1
    queue_count=2
    offered=1<<32
    def __init__(self,ram,*,ram_base=0,dma_write=None,mac=None):
        if type(ram) is not bytearray or type(ram_base) is not int or not 0<=ram_base<=2**64-len(ram):raise ValueError("guest RAM")
        if mac is not None:
            if type(mac) is not bytes or len(mac)!=6 or mac[0]&1 or self.device_id!=1:raise ValueError("virtio MAC")
            self.offered|=1<<5
        self.mac=mac
        self.total_tx=self.total_rx=0
        self.ram=ram;self.dma_write=dma_write;self.ram_base=ram_base;self.peer=None;self.reset()
    def reset(self):
        self.status=self.irq=self.sel=self.dsel=self.fsel=0
        self.features=0;self.queues=[dict(n=0,ready=0,desc=0,avail=0,used=0,last=0) for _ in range(self.queue_count)]
        self.frames=[];self.tx_count=self.rx_count=self.dropped_frames=0
    def range(self,a,n):
        if not 0<=a-self.ram_base<=len(self.ram)-n or n<0:raise Trap("virtio DMA range")
    def read(self,a,n):
        self.range(a,n);return bytes(self.ram[a-self.ram_base:a-self.ram_base+n])
    def write(self,a,data):
        self.range(a,len(data))
        if self.dma_write is not None:self.dma_write(a,len(data))
        self.ram[a-self.ram_base:a-self.ram_base+len(data)]=data
    def get(self,a,n):return int.from_bytes(self.read(a,n),"little")
    def put(self,a,n,v):self.write(a,(v%(1<<(8*n))).to_bytes(n,"little"))
    def config(self,off,n,write=None):
        if write is not None or n not in (1,2,4) or self.mac is None or not 0<=off-0x100<=6-n:raise Trap("virtio net config access")
        return int.from_bytes(self.mac[off-0x100:off-0x100+n],"little")
    def reg(self,off,write=None):
        if off%4 or not 0<=off<0x100:raise Trap("virtio MMIO register")
        q=self.queues[self.sel] if self.sel<len(self.queues) else None
        if write is None:
            vals={0:0x74726976,4:2,8:self.device_id,12:0x54515946,0x10:(self.offered>>(32*self.fsel)&0xffffffff) if self.fsel<2 else 0,0x34:MAXQ if q else 0,0x44:q["ready"] if q else 0,0x60:self.irq,0x70:self.status,0xfc:0}
            return vals.get(off,0)
        v=write&0xffffffff
        if off==0x70:
            if v==0:self.reset();return
            if v&~0xcf or self.status&~v or v&2 and not v&1 or v&8 and v&3!=3 or v&4 and not v&8:raise Trap("virtio status sequence")
            if v&8 and (not self.features&(1<<32) or self.features&~self.offered):v&=~8;v&=~4
            self.status=v;return
        if off==0x14:self.fsel=v;return
        if off==0x24:self.dsel=v;return
        if off==0x20:
            if self.status&8 or self.dsel>1:raise Trap("virtio features locked")
            shift=self.dsel*32;self.features=(self.features&~(0xffffffff<<shift))|(v<<shift);return
        if off==0x30:self.sel=v;return
        if off==0x64:self.irq&=~v;return
        if off==0x50:
            if self.status&15!=15 or self.status&192 or v>=len(self.queues) or not self.queues[v]["ready"]:raise Trap("virtio queue notify")
            self.process(v);return
        # MMIO QueueReady=0 is the transport's synchronized stop operation.
        # Stop all DMA first; this synchronous model has no in-flight requests.
        if off==0x44 and v==0 and q:
            q.update(n=0,ready=0,desc=0,avail=0,used=0,last=0);return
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
    def descriptors(self,q,head):
        seen=set();out=[];n=q["n"];total=0
        while True:
            if head>=n or head in seen:raise Trap("virtio descriptor cycle/index")
            seen.add(head);a,l,flags,nxt=struct.unpack("<QIHH",self.read(q["desc"]+16*head,16))
            if not l or flags&~3:raise Trap("virtio descriptor flags")
            self.range(a,l);total+=l
            if total>65536:raise Trap("virtio chain size")
            for other in self.queues:
                if not other["ready"]:continue
                for k,size in (("desc",16*other["n"]),("avail",6+2*other["n"]),("used",6+8*other["n"])):
                    if a<other[k]+size and a+l>other[k]:raise Trap("virtio data overlaps ring")
            if any(a<b+m and a+l>b and (flags&2 or f&2) for b,m,f in out):raise Trap("virtio writable overlap")
            out.append((a,l,flags))
            if not flags&1:return out
            head=nxt
    def chain(self,q,head,rx):
        desc=self.descriptors(q,head)
        if any(bool(flags&2)!=rx for _,_,flags in desc):raise Trap("virtio descriptor direction")
        return [(a,l) for a,l,_ in desc]
    def finish(self,q,head,used):
        idx=q["last"] # device owns used index, guest owns avail index
        self.write(q["used"]+4+8*(idx%q["n"]),struct.pack("<II",head,used))
        self.put(q["used"]+2,2,idx+1);q["last"]=(q["last"]+1)&65535
        if not self.get(q["avail"],2)&1:self.irq|=1
    def connect(self,peer):
        if type(peer) is not Net or peer is self or self.peer is not None or peer.peer is not None or self.ram is peer.ram:raise Trap("virtio peer topology")
        self.peer=peer;peer.peer=self
    def receive(self,frame):
        if type(frame) is not bytes or not 14<=len(frame)<=1514:raise Trap("virtio peer frame")
        if len(self.frames)>=MAXQ:
            self.dropped_frames+=1;return
        self.frames.append(frame)
    def process(self,index):
        q=self.queues[index];n=q["n"];rx=index==0
        if not q["ready"] or self.status&15!=15 or self.status&192:raise Trap("virtio processing inactive queue")
        count=(self.get(q["avail"]+2,2)-q["last"])&65535
        if count>n:raise Trap("virtio avail overrun")
        for _ in range(count):
            if rx and not self.frames:break
            head=self.get(q["avail"]+4+2*(q["last"]%n),2)
            chain=self.chain(q,head,rx);used=0
            if rx:
                # VERSION_1 uses a 12-byte header; without mergeable RX buffers
                # num_buffers is exactly one, per VirtIO 1.2 section 5.1.6.4.
                data=bytes(HDR-2)+b"\x01\x00"+self.frames[0]
                if sum(l for _,l in chain)<len(data):raise Trap("virtio RX buffer too small")
                for a,l in chain:
                    part=data[used:used+l]
                    if part:self.write(a,part);used+=len(part)
                self.frames.pop(0);self.rx_count+=1;self.total_rx+=1
            else:
                data=b"".join(self.read(a,l) for a,l in chain)
                if not HDR+14<=len(data)<=HDR+1514 or any(data[:HDR-2]):raise Trap("virtio TX header/frame/budget")
                # num_buffers is receive-only. Linux initializes the 10-byte
                # TX header even when VERSION_1 requires 12 bytes; ignore tail.
                target=self.peer if self.peer is not None else self
                target.receive(data[HDR:]);self.tx_count+=1;self.total_tx+=1
            self.finish(q,head,used)
        if not rx:
            target=self.peer if self.peer is not None else self
            if target.status&15==15 and not target.status&192 and target.queues[0]["ready"]:
                if target is self:target.process(0)
                else:
                    try:target.process(0)
                    except Trap:
                        # Receiving guest's malformed ring must not trap sender.
                        target.status|=64;target.irq|=2

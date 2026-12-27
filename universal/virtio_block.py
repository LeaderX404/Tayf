"""VirtIO 1.2 modern MMIO block, bounded in-memory disk, 512-byte sectors.
IN/OUT/FLUSH; no host filesystem, indirect rings, discard or writeback cache.
"""
import struct
from .virtio_net import Net,MAXQ
from .rv32 import Trap
BASE=0x10002000
SECTOR=512
MAX_DISK=16<<20
class Block(Net):
    device_id=2
    queue_count=1
    def __init__(self,ram,image,readonly=False,*,ram_base=0):
        if type(image) is not bytes or not 0<len(image)<=MAX_DISK or len(image)%SECTOR or type(readonly) is not bool:raise Trap("virtio block image")
        self.disk=bytearray(image);self.readonly=readonly
        self.offered=(1<<32)|(1<<9)|((1<<5) if readonly else 0)
        super().__init__(ram,ram_base=ram_base)
    def reset(self):
        super().reset();self.read_ops=self.write_ops=self.flush_ops=0
    def reg(self,off,write=None):
        if write is None and off in (0x100,0x104):
            return ((len(self.disk)//SECTOR)>>(32*((off-0x100)//4)))&0xffffffff
        return super().reg(off,write)
    def process(self,index):
        q=self.queues[index];n=q["n"]
        count=(self.get(q["avail"]+2,2)-q["last"])&65535
        if count>n:raise Trap("virtio block avail overrun")
        for _ in range(count):
            head=self.get(q["avail"]+4+2*(q["last"]%n),2)
            d=self.descriptors(q,head)
            if len(d)<2 or d[0][1]!=16 or d[0][2]&2 or d[-1][1]!=1 or not d[-1][2]&2:raise Trap("virtio block header/status")
            typ,res,sector=struct.unpack("<IIQ",self.read(d[0][0],16))
            body=d[1:-1];length=sum(l for _,l,_ in body);start=sector*SECTOR
            status=0;used=1
            if res:status=1
            elif typ in (0,1):
                if not length or length%SECTOR or start+length>len(self.disk):status=1
                elif any(bool(f&2)!=(typ==0) for _,_,f in body):raise Trap("virtio block data direction")
                elif typ==1 and self.readonly:status=1
                elif typ==0:
                    offset=start
                    for a,l,_ in body:self.write(a,bytes(self.disk[offset:offset+l]));offset+=l
                    used+=length;self.read_ops+=1
                else:
                    data=b"".join(self.read(a,l) for a,l,_ in body)
                    self.disk[start:start+length]=data;self.write_ops+=1
            elif typ==4:
                if body or sector or not self.features&(1<<9):status=2
                else:self.flush_ops+=1
            else:status=2
            self.write(d[-1][0],bytes([status]));self.finish(q,head,used)

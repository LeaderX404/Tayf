"""End-to-end native Tayf MMIO/accelerator workloads, independent of QEMU."""
import struct,hashlib
from universal.platforms import RiscV,Arm64
from universal.virtio_net import BASE as NET,HDR
from universal.virtio_block import BASE as BLK
from universal.fabric import Fabric,Window
from universal.ptx import run as ptx
from universal.ethos_u55 import run as ethos
from universal.rv32 import Trap

def check(condition,message):
    if not condition:raise AssertionError(message)

class Guest:
    def __init__(self,cls,disk=None):
        self.m=cls(disk=disk);self.rv=cls is RiscV
    def mmio(self,addr,v=None):
        m=self.m;cpu=m.regs if self.rv else m.x
        cpu[1]=addr;cpu[2]=v if v is not None else 0
        word=(0x0020a023 if v is not None else 0x0000a183) if self.rv else (0xb9000022 if v is not None else 0xb9400023)
        m.ram[m.pc:m.pc+4]=struct.pack("<I",word)
        prior=len(m.traps if self.rv else m.exceptions);m.step()
        check(len(m.traps if self.rv else m.exceptions)==prior,"guest MMIO fault")
        return cpu[3]
    def setup(self,base,device,queues,features=0):
        io=lambda off,v=None:self.mmio(base+off,v)
        check(io(0)==0x74726976 and io(8)==device,"virtio identity")
        for status in (1,3):io(0x70,status)
        io(0x14,1);check(io(0x10)==1,"VERSION_1")
        io(0x24,1);io(0x20,1)
        if features:io(0x24,0);io(0x20,features)
        io(0x70,11);check(io(0x70)==11,"feature negotiation")
        for index,addr in enumerate(queues):
            io(0x30,index);io(0x38,8)
            for off,delta in ((0x80,0),(0x90,0x100),(0xa0,0x200)):io(off,addr+delta)
            io(0x44,1)
        io(0x70,15)
    def desc(self,q,index,addr,length,flags,next=0):
        self.m.ram[q+16*index:q+16*(index+1)]=struct.pack("<QIHH",addr,length,flags,next)
    def post(self,q,head=0):
        pos=struct.unpack_from("<H",self.m.ram,q+0x102)[0]
        struct.pack_into("<H",self.m.ram,q+0x104+2*(pos%8),head)
        struct.pack_into("<H",self.m.ram,q+0x102,(pos+1)&65535)

def block_workload(cls):
    pattern=bytes((i*73+31)&255 for i in range(512))
    g=Guest(cls,bytes(2048));m=g.m;q=0x8000
    g.setup(BLK,2,[q],1<<9)
    check(g.mmio(BLK+0x100)==4,"capacity")
    def req(typ,sector,data):
        m.ram[0x6000:0x6010]=struct.pack("<IIQ",typ,0,sector)
        m.ram[0x6500]=255
        if data is not None:
            m.ram[0x6200:0x6400]=data;g.desc(q,0,0x6000,16,1,1);g.desc(q,1,0x6200,512,1|(2 if typ==0 else 0),2);g.desc(q,2,0x6500,1,2)
        else:g.desc(q,0,0x6000,16,1,2);g.desc(q,2,0x6500,1,2)
        g.post(q);g.mmio(BLK+0x50,0)
        check(g.mmio(BLK+0x60)==1,"block irq");g.mmio(BLK+0x64,1)
        return m.ram[0x6500]
    check(req(1,2,pattern)==0 and bytes(m.block.disk[1024:1536])==pattern,"block write")
    check(req(4,0,None)==0,"block flush")
    check(req(0,2,bytes(512))==0 and m.ram[0x6200:0x6400]==pattern,"block read")
    before=bytes(m.block.disk);check(req(1,4,pattern)==1 and bytes(m.block.disk)==before,"block out-of-bounds")
    check(struct.unpack_from("<H",m.ram,q+0x202)[0]==4,"used idx")
    check((m.block.read_ops,m.block.write_ops,m.block.flush_ops)==(1,1,1),"block ops")
    return {"read":1,"write":1,"flush":1,"range_rejected":True,"sha256":hashlib.sha256(pattern).hexdigest(),"guest_steps":m.steps}

def checksum(data):
    if len(data)&1:data+=b"\0"
    n=sum(struct.unpack(">"+"H"*(len(data)//2),data))
    while n>>16:n=(n&65535)+(n>>16)
    return (~n)&65535
def ip_frames():
    # Valid ICMP echo requests, constructed by the harness, not a guest IP stack.
    payload=bytes(range(18))
    icmp=struct.pack(">BBHHH",8,0,0,0x1234,1)+payload
    icmp=icmp[:2]+struct.pack(">H",checksum(icmp))+icmp[4:]
    ipv4=struct.pack(">BBHHHBBH4s4s",0x45,0,20+len(icmp),1,0,64,1,0,bytes([192,0,2,1]),bytes([192,0,2,2]))
    ipv4=ipv4[:10]+struct.pack(">H",checksum(ipv4))+ipv4[12:]
    src=bytes.fromhex("20010db8000000000000000000000002");dst=bytes.fromhex("20010db8000000000000000000000001")
    icmp6=struct.pack(">BBHHH",128,0,0,0x1234,2)+payload
    pseudo=src+dst+struct.pack(">I3xB",len(icmp6),58)
    icmp6=icmp6[:2]+struct.pack(">H",checksum(pseudo+icmp6))+icmp6[4:]
    ipv6=struct.pack(">IHBB16s16s",6<<28,len(icmp6),58,64,src,dst)
    return [bytes.fromhex("0200000000020200000000010800")+ipv4+icmp,
            bytes.fromhex("02000000000102000000000286dd")+ipv6+icmp6]
def network_workload():
    a,b=Guest(RiscV),Guest(Arm64)
    a.m.net.connect(b.m.net)
    for g in (a,b):g.setup(NET,1,[0x4000,0x5000])
    # Correct checksummed IPv4/IPv6 packets, opaque to the CPU link driver.
    frames=ip_frames()
    for tx,rx,frame in ((a,b,frames[0]),(b,a,frames[1])):
        rx.desc(0x4000,0,0x6000,1500,2);rx.post(0x4000);rx.mmio(NET+0x50,0)
        tx.m.ram[0x7000:0x7000+HDR+len(frame)]=bytes(HDR)+frame
        tx.desc(0x5000,0,0x7000,HDR+len(frame),0);tx.post(0x5000);tx.mmio(NET+0x50,1)
        check(bytes(rx.m.ram[0x6000+HDR:0x6000+HDR+len(frame)])==frame,"peer network frame")
        for g in (tx,rx):check(g.mmio(NET+0x60)==1,"peer irq");g.mmio(NET+0x64,1)
    check(a.m.net.tx_count==a.m.net.rx_count==b.m.net.tx_count==b.m.net.rx_count==1,"network counts")
    return {"packets":2,"bytes":sum(map(len,frames)),"isolated":True,"rv64_steps":a.m.steps,"a64_steps":b.m.steps,"sha256":[hashlib.sha256(f).hexdigest() for f in frames]}

PTX=""".version 6.0
.target sm_50
.address_size 64
.visible .entry divergent() {
.reg .u32 %r<4>;
.reg .u64 %rd<3>;
.reg .pred %p<1>;
.shared .align 4 .b8 scratch[32];
mov.u32 %r0, %tid.x;
setp.lt.u32 %p0, %r0, 4;
@%p0 bra lower;
add.u32 %r1, %r0, 100;
bra join;
lower: add.u32 %r1, %r0, 10;
join: mul.wide.u32 %rd0, %r0, 4;
mov.u64 %rd1, scratch;
add.u64 %rd2, %rd0, %rd1;
st.shared.u32 [%rd2], %r1;
bar.sync 0;
ld.shared.u32 %r2, [%rd1];
add.u32 %r3, %r1, %r2;
st.global.u32 [%rd0], %r3;
ret;
}"""
def gpu_workload():
    f=Fabric(128,{"host":(Window(0,128,True,True),),"gpu":(Window(0,32,False,True),)})
    r=ptx(PTX,f,8)
    expected=[i+(10 if i<4 else 100)+10 for i in range(8)]
    actual=list(struct.unpack("<8I",f.read("host",0,32)))
    check(actual==expected and r["barriers"]==1 and r["divergent_rounds"]>0,"PTX divergence/shared result")
    return {**r,"values":actual}
def pool_stream(h,w,c,kh,kw,source=0,dest=1):
    oh,ow=h-kh+1,w-kw+1
    params={0x100:0,0x101:0,0x102:0,0x103:0,0x104:c-1,0x105:0,0x107:0,0x109:128,0x10a:w-1,0x10b:h-1,0x10c:h-1,0x10f:source,
            0x111:ow-1,0x112:oh-1,0x113:c-1,0x114:0,0x118:128,0x11a:ow-1,0x11b:oh-1,0x11c:oh-1,0x11f:dest,0x120:kw-1,0x121:kh-1,0x122:0,0x125:0,0x126:0,0x127:255}
    stream=[(v<<16)|k for k,v in params.items()]
    for k,v in ((0x4000,0),(0x4004,c),(0x4005,w*c),(0x4006,1),(0x4010,0),(0x4014,c),(0x4015,ow*c),(0x4016,1)):stream.extend((k,v))
    stream.extend((5,0xffff0000))
    return struct.pack("<"+"I"*len(stream),*stream)
def npu_workload():
    # Repeat with five deterministic, varied NHWC tensors; reference uses
    # independent indexed window construction.
    total=0;ops=0;hashes=[]
    for h,w,c,kh,kw in ((4,4,1,2,2),(8,8,16,2,2),(3,7,3,1,3),(5,4,4,3,2),(2,2,2,2,2)):
        shape=h*w*c;out=(h-kh+1)*(w-kw+1)*c
        f=Fabric(16384,{"host":(Window(0,16384,True,True),),"npu":(Window(0,shape),Window(8192,out,False,True))})
        data=bytes((i*131+17+h*29)%256 for i in range(shape));f.write("host",0,data)
        r=ethos(pool_stream(h,w,c,kh,kw),f,{0:(0,shape),1:(8192,out)})
        tensor=[[list(data[(y*w+x)*c:(y*w+x+1)*c]) for x in range(w)] for y in range(h)]
        expected=bytes(max(pixel[k] for row in tensor[y:y+kh] for pixel in row[x:x+kw]) for y in range(h-kh+1) for x in range(w-kw+1) for k in range(c))
        check(f.read("host",8192,out)==expected and r["pool_outputs"]==out,"NPU maxpool")
        hashes.append(hashlib.sha256(expected).hexdigest());total+=out;ops+=r["pool_samples"]
    return {"cases":5,"outputs":total,"samples":ops,"sha256":hashes}

def run():
    return {"schema":"tayf.u6.workload.v1","block":{"riscv64":block_workload(RiscV),"aarch64":block_workload(Arm64)},
            "network":network_workload(),"gpu":gpu_workload(),"npu":npu_workload()}
if __name__=="__main__":
    import json
    print(json.dumps(run(),sort_keys=True))

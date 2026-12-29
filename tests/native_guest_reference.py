"""Tiny deterministic ELF64 assembler for the real Linux /init acceptance probes.

No guest syscall emulation is used here. The two instruction emitters generate
ordinary RV64/A64 Linux syscalls and bounded checks. Device I/O uses Linux drivers.
"""
import struct
from dataclasses import dataclass

@dataclass(frozen=True)
class Reg:
    n:int

class Assembler:
    def __init__(self,arch):
        if arch not in ("riscv64","aarch64"):raise ValueError("guest architecture")
        self.rv=arch=="riscv64";self.arch=arch;self.w=[];self.labels={};self.fixups=[]
        self.args=list(range(10,16)) if self.rv else list(range(6));self.ret=self.args[0]
        self.nr=17 if self.rv else 8;self.scratch=5 if self.rv else 9
        self.data=bytearray();self.base=0x20000
    def emit(self,w):self.w.append(w&0xffffffff)
    def label(self,name):
        if name in self.labels:raise ValueError("duplicate label")
        self.labels[name]=len(self.w)
    def obj(self,b,align=8):
        self.data+=bytes(-len(self.data)%align);a=self.base+len(self.data);self.data+=b;return a
    def imm(self,d,v):
        if self.rv:
            if not -(1<<31)<=v<1<<32:raise ValueError("RV immediate")
            if -2048<=v<2048:self.emit((v&4095)<<20|d<<7|0x13)
            else:
                self.emit(((v+2048)>>12&0xfffff)<<12|d<<7|0x37)
                self.emit((v&4095)<<20|d<<15|d<<7|0x13)
        else:
            v&=(1<<64)-1;self.emit(0xd2800000|(v&65535)<<5|d)
            for i in range(1,4):
                n=v>>(i*16)&65535
                if n:self.emit(0xf2800000|i<<21|n<<5|d)
    def mov(self,d,s):
        if d==s:return
        self.emit(s<<15|d<<7|0x13 if self.rv else 0xaa0003e0|s<<16|d)
    def add(self,d,s,n):
        if not -2048<=n<2048:raise ValueError("small add")
        self.emit((n&4095)<<20|s<<15|d<<7|0x13 if self.rv else (0xd1000000 if n<0 else 0x91000000)|abs(n)<<10|s<<5|d)
    def or1(self,d,s):
        self.emit(1<<20|s<<15|6<<12|d<<7|0x13 if self.rv else 0xb2400000|s<<5|d)
    def load(self,d,s,size,off=0):
        if self.rv:self.emit((off&4095)<<20|s<<15|{1:4,2:5,4:6,8:3}[size]<<12|d<<7|3)
        else:
            if off%size:raise ValueError("A64 load alignment")
            self.emit(0x39400000|(size.bit_length()-1)<<30|(off//size)<<10|s<<5|d)
    def store(self,d,s,size,off=0):
        if self.rv:self.emit((off>>5&127)<<25|d<<20|s<<15|(size.bit_length()-1)<<12|(off&31)<<7|0x23)
        else:
            if off%size:raise ValueError("A64 store alignment")
            self.emit(0x39000000|(size.bit_length()-1)<<30|(off//size)<<10|s<<5|d)
    def branch(self,cond,a,b,label):
        if self.rv:
            self.fixups.append((len(self.w),label,cond,a,b));self.emit(0)
        else:
            self.emit(0xeb00001f|b<<16|a<<5);self.fixups.append((len(self.w),label,cond,0,0));self.emit(0)
    def jump(self,label):
        if self.rv:self.branch("eq",0,0,label)
        else:self.branch("eq",31,31,label)
    def check(self,n,label="fail"):
        self.imm(self.scratch,n);self.branch("ne",self.ret,self.scratch,label)
    def nonnegative(self,label="fail"):
        self.imm(self.scratch,0);self.branch("lt",self.ret,self.scratch,label)
    def call(self,num,*args):
        # Source registers for calls are preserved program registers, not args.
        for d,v in zip(self.args,args):
            if isinstance(v,Reg):self.mov(d,v.n)
            else:self.imm(d,v)
        self.imm(self.nr,num);self.emit(0x73 if self.rv else 0xd4000001)
    def log(self,fd,msg,*,check=True):
        a=self.obj(msg);self.call(64,Reg(fd),a,len(msg))
        if check:self.check(len(msg))
    def equal(self,a,b,n,fail="fail"):
        # Both addresses are fixed guest virtual addresses in the RW segment.
        self.imm(23,a);self.imm(24,b);self.imm(25,n)
        tag="cmp_"+str(len(self.w));self.label(tag)
        self.load(26,23,1);self.load(27,24,1);self.branch("ne",26,27,fail)
        self.add(23,23,1);self.add(24,24,1);self.add(25,25,-1)
        self.imm(self.scratch,0);self.branch("ne",25,self.scratch,tag)
    def poweroff(self):self.call(142,0xfee1dead,672274793,0x4321fedc,0)
    def finish(self):
        for i,label,cond,a,b in self.fixups:
            off=(self.labels[label]-i)*4
            if self.rv:
                if not -4096<=off<4096:raise ValueError("RV branch displacement")
                self.w[i]=((off>>12)&1)<<31|((off>>5)&63)<<25|b<<20|a<<15|{"eq":0,"ne":1,"lt":4}[cond]<<12|((off>>1)&15)<<8|((off>>11)&1)<<7|0x63
            else:
                self.w[i]=0x54000000|((off//4)&0x7ffff)<<5|{"eq":0,"ne":1,"lt":11}[cond]
        code=struct.pack("<"+"I"*len(self.w),*self.w)
        if len(code)>4096:raise ValueError("guest code page overflow")
        head=struct.pack("<16sHHIQQQIHHHHHH",b"\x7fELF\x02\x01\x01"+bytes(9),2,243 if self.rv else 183,1,0x10000,64,0,0,64,56,2,0,0,0)
        def ph(flags,offset,va,n):return struct.pack("<IIQQQQQQ",1,flags,offset,va,va,n,n,4096)
        return (head+ph(5,4096,0x10000,len(code))+ph(6,8192,self.base,len(self.data))).ljust(4096,b"\0")+code.ljust(4096,b"\0")+self.data

LOCAL=b"\x52\x54\x00\x12\x34\x56"
PEER=b"\x02\x00\x00\x00\x00\x02"
def frame(nonce,reply=False):
    return (LOCAL+PEER if reply else PEER+LOCAL)+b"\x88\xb5"+nonce.encode()+bytes([2 if reply else 1])+bytes(13)
def direct_open_flags(arch):
    if arch=="aarch64":return 0x10002
    if arch=="riscv64":return 0x4002
    raise ValueError("native guest architecture")
def initial_disk():
    return bytes((i*73+31)&255 for i in range(512))+bytes((1<<20)-512)
def written_sector():return bytes((i*17+93)&255 for i in range(512))

def build(arch,nonce,devices=False):
    if len(nonce)!=32 or any(c not in "0123456789abcdef" for c in nonce):raise ValueError("native guest nonce")
    a=Assembler(arch);logfd=18;blk=19;net=20
    kmsg=a.obj(b"/dev/kmsg\0");a.call(56,-100,kmsg,1,0);a.nonnegative("halt");a.mov(logfd,a.ret)
    a.call(172);a.check(1)
    if devices:
        a.log(logfd,b"TAYF_DEVICE_STAGE mount\n")
        dev=a.obj(b"/dev\0");fs=a.obj(b"devtmpfs\0")
        a.call(40,fs,dev,fs,0,0);a.check(0)
        a.log(logfd,b"TAYF_DEVICE_STAGE block\n")
        disk=a.obj(b"/dev/vda\0")
        # arm64 defines O_DIRECT as 0200000 (0x10000); asm-generic RV64
        # defines 00040000 (0x4000). 0x4000 on ARM64 is O_DIRECTORY.
        a.call(56,-100,disk,direct_open_flags(arch),0);a.nonnegative();a.mov(blk,a.ret)
        buf=a.obj(bytes(512),4096);first=a.obj(initial_disk()[:512]);sector=a.obj(written_sector(),4096)
        a.call(67,Reg(blk),buf,512,0);a.check(512);a.equal(buf,first,512)
        a.call(68,Reg(blk),sector,512,512);a.check(512);a.call(82,Reg(blk));a.check(0)
        a.call(67,Reg(blk),buf,512,512);a.check(512);a.equal(buf,sector,512)
        a.call(57,Reg(blk));a.check(0)
        a.log(logfd,b"TAYF_DEVICE_STAGE block_verified\n")
        a.call(198,17,3,0xb588);a.nonnegative();a.mov(net,a.ret)
        req=a.obj(b"eth0\0"+bytes(35));sockaddr=a.obj(struct.pack("<HHiHBB8s",17,0xb588,0,0,0,6,PEER+bytes(2)))
        a.call(29,Reg(net),0x8933,req);a.check(0)
        a.imm(23,req);a.load(21,23,4,16);a.imm(24,sockaddr);a.store(21,24,4,4)
        a.call(29,Reg(net),0x8913,req);a.check(0)
        a.imm(23,req);a.load(22,23,2,16);a.or1(22,22);a.store(22,23,2,16)
        a.call(29,Reg(net),0x8914,req);a.check(0)
        a.call(200,Reg(net),sockaddr,20);a.check(0)
        a.log(logfd,b"TAYF_DEVICE_STAGE net_bound\n")
        tx=a.obj(frame(nonce));rx=a.obj(bytes(1600));expected=a.obj(frame(nonce,True))
        timeout=a.obj(struct.pack("<qq",2,0))
        a.call(208,Reg(net),1,20,timeout,16);a.check(0) # SO_RCVTIMEO, 2 seconds
        a.call(206,Reg(net),tx,60,0,sockaddr,20);a.check(60)
        a.imm(28,8);a.label("recv")
        a.call(207,Reg(net),rx,1600,0,0,0);a.nonnegative()
        a.imm(a.scratch,60);a.branch("ne",a.ret,a.scratch,"retry")
        a.equal(rx,expected,60,"retry");a.jump("received")
        a.label("retry");a.add(28,28,-1);a.imm(a.scratch,0);a.branch("ne",28,a.scratch,"recv");a.jump("fail")
        a.label("received");a.call(57,Reg(net));a.check(0)
        a.log(logfd,f"TAYF_NATIVE_U6_OK {arch} {nonce} block=pass net=pass\n".encode())
    else:a.log(logfd,f"TAYF_NATIVE_PID1 {arch} {nonce}\n".encode())
    a.poweroff();a.jump("halt")
    a.label("fail");a.log(logfd,b"TAYF_NATIVE_FAIL\n",check=False);a.poweroff()
    a.label("halt");a.jump("halt")
    return a.finish()

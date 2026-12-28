"""Independent single-hart RV64 boot prototype; no QEMU or host syscall bridge.

Integer IMAC/Zicsr/Zifencei, Sv39/Sv48 translation, minimal SEE/SBI, polled
serial, U6 VirtIO and PLIC. Missing floating point, vector, full platform
firmware, many CSRs, PMP, SMP and full Linux qualification.
"""
from .rv64 import Machine as Base, Fault, MASK, MSTATUS,MIE,MTVEC,MSCRATCH,MEPC,MCAUSE,MTVAL,MIP
from .rv64_supervisor import SSTATUS,STVEC,SSCRATCH,SEPC,SCAUSE,STVAL,SATP,MEDELEG
from .rv32 import sx,Trap
from .rvc import expand
from .linux_memory import RAM,UART
from .virtio_net import Net,BASE as NET
from .virtio_block import Block,BASE as BLK
from .plic import PLIC,BASE as PLIC_BASE,SIZE as PLIC_SIZE

MIDELEG,SIE,SIP=0x303,0x104,0x144
STIP,SEIP,SSIP=1<<5,1<<9,1<<1
UXL=2<<32;SXL=2<<34
SMASK=(1<<1)|(1<<5)|(1<<8)|(1<<18)|(1<<19)
MMASK=SMASK|(3<<11)|(1<<7)|(1<<3)
UART_BASE=0x10000000
SBI_BASE,SBI_TIME,SBI_SRST=0x10,0x54494d45,0x53525354

class Machine(Base):
    instruction_alignment=2
    instruction_length=4
    def __init__(self,*,ram_base=0x80000000,ram_size=64<<20,disk=None,budget=10_000_000):
        if not 1<=budget<=500_000_000:raise ValueError("RV64 budget")
        self.mem=RAM(ram_base,ram_size);self.ram=self.mem.data
        self.pc=ram_base;self.regs=[0]*32;self.mode=1;self.steps=0
        self.csrs={c:0 for c in (MSTATUS,MIE,MTVEC,MSCRATCH,MEPC,MCAUSE,MTVAL,STVEC,SSCRATCH,SEPC,SCAUSE,STVAL,SATP,MEDELEG,MIDELEG,0x306,0x106)}
        self.csrs[MEDELEG]=0xb1ff;self.csrs[MIDELEG]=STIP|SEIP|SSIP
        self.mtime=0;self.mtimecmp=MASK;self.soft_pending=0;self.word=0;self.traps=[];self.budget=budget
        self.reservation=None;self.stopped=False;self.stop_reason=None;self.device_faults=[]
        self.uart=UART("ns16550");self.net=Net(self.ram,ram_base=ram_base,dma_write=self.dma_write,mac=bytes.fromhex("525400123456"))
        self.block=Block(self.ram,disk,ram_base=ram_base,dma_write=self.dma_write) if disk is not None else None
        self.plic=PLIC({1:lambda:bool(self.net.irq),2:lambda:bool(self.block and self.block.irq)})
    def dma_write(self,a,n):
        self.mem.cache.write(a,n)
        r=self.reservation
        if r and a<r[0]+r[1] and a+n>r[0]:self.reservation=None
    def pending(self):
        return self.soft_pending|(STIP if self.mtime>=self.mtimecmp else 0)|(SEIP if self.plic.candidate() else 0)
    def csr_read(self,c):
        if self.mode<(c>>8&3):raise Fault(2,self.word)
        if c==SSTATUS:return self.csrs[MSTATUS]&SMASK|UXL
        if c==MSTATUS:return self.csrs[c]|UXL|SXL
        if c==SIE:return self.csrs[MIE]&self.csrs[MIDELEG]
        if c==SIP:return self.pending()&self.csrs[MIDELEG]
        if c==MIP:return self.pending()
        if c==0x301:return (2<<62)|sum(1<<(ord(ch)-65) for ch in "ACIMSU")
        if c in (0xf11,0xf12,0xf13,0xf14):return 0
        if c in (0xc00,0xc01,0xc02):
            if self.mode==0 and not self.csrs[0x106]&(1<<(c-0xc00)):raise Fault(2,self.word)
            return self.mtime if c==0xc01 else self.steps
        if c not in self.csrs:raise Fault(2,self.word)
        return self.csrs[c]
    def csr_write(self,c,v):
        self.csr_read(c);v&=MASK
        if c==SSTATUS:self.csrs[MSTATUS]=(self.csrs[MSTATUS]&~SMASK)|(v&SMASK);return
        if c==MSTATUS:self.csrs[c]=v&MMASK;return
        if c==SIE:self.csrs[MIE]=(self.csrs[MIE]&~self.csrs[MIDELEG])|(v&self.csrs[MIDELEG]);return
        if c in (SIP,MIP):self.soft_pending=v&SSIP;return
        if c in (MIE,MIDELEG):self.csrs[c]=v&(STIP|SEIP|SSIP);return
        if c==SATP:
            if v>>60 in (0,8,9):self.csrs[c]=v
            return
        if c in (STVEC,MTVEC):
            self.csrs[c]=(v&~3)|(v&1);return
        if c in (SEPC,MEPC):self.csrs[c]=v&~1;return
        if c in self.csrs:self.csrs[c]=v;return
        raise Fault(2,self.word)
    def translate(self,va,write=False,fetch=False):
        s=self.csrs[SATP];mode=s>>60
        if self.mode==3 or mode==0:return va
        key=(s,self.mode,self.csrs[MSTATUS]&((1<<18)|(1<<19)),va>>12,write,fetch)
        hit=self.mem.cache.get(key)
        if hit is not None:return hit|(va&4095)
        pages=[]
        levels={8:3,9:4}[mode];bits=12+9*levels;cause=12 if fetch else 15 if write else 13
        def bad():raise Fault(cause,va)
        if va!=sx(va&((1<<bits)-1),bits)&MASK:bad()
        table=(s&((1<<44)-1))<<12
        for level in range(levels-1,-1,-1):
            p=table+((va>>(12+9*level))&511)*8
            pages.append(p)
            try:d=self.mem.access(p,8)
            except Trap:bad()
            if not d&1 or d&4 and not d&2 or d>>54:bad()
            ppn=(d>>10)&((1<<44)-1)
            if d&10:
                status=self.csrs[MSTATUS];user=bool(d&16)
                if self.mode==0 and not user or self.mode==1 and user and (fetch or not status&(1<<18)):bad()
                if fetch and not d&8 or write and not d&4 or not fetch and not write and not (d&2 or status&(1<<19) and d&8):bad()
                shift=9*level
                if ppn&((1<<shift)-1):bad()
                upd=d|64|(128 if write else 0)
                if upd!=d:self.mem.access(p,8,upd)
                pa=(ppn<<12)|(va&((1<<(12+shift))-1));self.mem.cache.put(key,pa,pages);return pa
            if d&0xd0:bad()
            table=ppn<<12
        bad()
    def memory(self,a,n,write=None,fetch=False):
        cause=0 if fetch else 6 if write is not None else 4
        if a%n:
            if fetch:raise Fault(cause,a)
            # EEI supports unaligned scalar RAM access; never unaligned MMIO
            # or atomics. Validate both pages before any byte is changed.
            if (a&4095)+n>4096:
                pas=[self.translate((a+j)&MASK,write is not None) for j in range(n)]
                if not all(self.mem.contains(p,1) for p in pas):raise Fault(cause,a)
                if write is None:return sum(self.mem.access(p,1)<<(8*j) for j,p in enumerate(pas))
                for j,p in enumerate(pas):self.mem.access(p,1,write>>(8*j))
                self.reservation=None;return
            pa=self.translate(a,write is not None)
            if not self.mem.contains(pa,n):raise Fault(cause,a)
        else:pa=self.translate(a,write is not None,fetch)
        try:
            if self.mem.contains(pa,n):
                v=self.mem.access(pa,n,write)
                if write is not None and self.reservation and pa<self.reservation[0]+self.reservation[1] and pa+n>self.reservation[0]:self.reservation=None
                return v
            if fetch or self.mode==0:raise Trap("physical access")
            if UART_BASE<=pa<UART_BASE+8:return self.uart.access(pa-UART_BASE,n,write)
            if n==4 and NET<=pa<NET+0x100:return self.net.reg(pa-NET,write)
            if NET+0x100<=pa<NET+0x106:return self.net.config(pa-NET,n,write)
            if self.block and BLK+0x100<=pa<BLK+0x108:return self.block.config(pa-BLK,n,write)
            if n==4 and self.block and BLK<=pa<BLK+0x100:return self.block.reg(pa-BLK,write)
            if n==4 and PLIC_BASE<=pa<PLIC_BASE+PLIC_SIZE:return self.plic.reg(pa-PLIC_BASE,write)
        except Trap as e:
            if NET<=pa<BLK+0x1000 and len(self.device_faults)<64:self.device_faults.append([self.steps,hex(pa),n,write,str(e)])
            raise Fault(cause+1,a) from e
        raise Fault(cause+1,a)
    def trap(self,cause,value,interrupt=False):
        if len(self.traps)>=65536:raise Trap("RV64 trap trace budget")
        delegated=self.mode!=3 and self.csrs[MIDELEG if interrupt else MEDELEG]&(1<<cause)
        self.traps.append((self.mode,self.pc,cause|((1<<63) if interrupt else 0),value))
        s=self.csrs[MSTATUS];self.reservation=None
        if delegated:
            self.csrs[MSTATUS]=(s&~((1<<8)|(1<<5)|2))|(self.mode<<8)|((s&2)<<4)
            self.csrs[SEPC],self.csrs[SCAUSE],self.csrs[STVAL]=self.pc,cause|((1<<63) if interrupt else 0),value
            self.mode=1;vec=self.csrs[STVEC]
        else:
            self.csrs[MSTATUS]=(s&~((3<<11)|(1<<7)|8))|(self.mode<<11)|((s&8)<<4)
            self.csrs[MEPC],self.csrs[MCAUSE],self.csrs[MTVAL]=self.pc,cause|((1<<63) if interrupt else 0),value
            self.mode=3;vec=self.csrs[MTVEC]
        self.pc=(vec&~3)+(4*cause if interrupt and vec&1 else 0)
    def sbi(self):
        a=self.regs;eid,fid=a[17],a[16];err,val=0,0
        if eid==SBI_BASE:
            if fid==0:val=2 # spec 0.2
            elif fid==1:val=0 # Berkeley boot loader ID not claimed; experimental SEE
            elif fid in (2,4,5,6):val=0
            elif fid==3:val=int(a[10] in (0,1,2,8,SBI_BASE,SBI_TIME,SBI_SRST))
            else:err=-2
        elif eid==SBI_TIME and fid==0:self.mtimecmp=a[10]
        elif eid==SBI_SRST and fid==0:
            if a[10]==0 and a[11] in (0,1):self.stopped=True;self.stop_reason="sbi-shutdown"
            else:err=-2
        elif eid==0:self.mtimecmp=a[10] # legacy timer
        elif eid==1:self.uart.emit(a[10]) # legacy console putchar
        elif eid==2:err=-1 # no incoming console
        elif eid==8:self.stopped=True;self.stop_reason="sbi-legacy-shutdown"
        else:err=-2
        a[10]=err&MASK
        if eid not in (0,1,2,8):a[11]=val
        self.pc+=4
    def atomic(self,w):
        rd,r1,r2=(w>>7)&31,(w>>15)&31,(w>>20)&31;f=(w>>12)&7;op=w>>27
        if f not in (2,3):raise Fault(2,w)
        n=1<<f;a=self.regs[r1];v=self.regs[r2]&((1<<(8*n))-1);bits=n*8
        if a%n:raise Fault(4 if op==2 else 6,a)
        if op==2:
            if r2:raise Fault(2,w)
            old=self.memory(a,n);self.reservation=(self.translate(a),n);out=sx(old,bits)
        elif op==3:
            p=self.translate(a,True);ok=self.reservation==(p,n);self.reservation=None
            if ok:self.memory(a,n,v)
            out=int(not ok)
        else:
            if op not in (0,1,4,8,12,16,20,24,28):raise Fault(2,w)
            # AMOs require write permission before reading or altering RAM.
            p=self.translate(a,True)
            if not self.mem.contains(p,n):raise Fault(7,a)
            old=self.mem.access(p,n);value={0:old+v,1:v,4:old^v,8:old|v,12:old&v,16:min(sx(old,bits),sx(v,bits)),20:max(sx(old,bits),sx(v,bits)),24:min(old,v),28:max(old,v)}[op]
            self.memory(a,n,value);out=sx(old,bits)
        if rd:self.regs[rd]=out&MASK
        self.pc+=4
    def execute(self,w):
        if w&127==0x2f:self.atomic(w);return
        if w==0x73:
            if self.mode==1:self.sbi();return
            raise Fault(8 if self.mode==0 else 11,0)
        if w==0x10200073 and self.mode>=1:
            s=self.csrs[MSTATUS];self.mode=(s>>8)&1
            self.csrs[MSTATUS]=(s&~((1<<8)|(1<<5)|2))|32|((s>>4)&2);self.pc=self.csrs[SEPC];return
        if w==0x30200073 and self.mode==3:
            s=self.csrs[MSTATUS];self.mode=s>>11&3;self.csrs[MSTATUS]=(s&~((3<<11)|(1<<7)|8))|128|((s>>4)&8);self.pc=self.csrs[MEPC];return
        if (w&0xfe007fff==0x12000073 and self.mode>=1) or w in (0x10500073,0x0000100f):
            if w&0xfe007fff==0x12000073:self.mem.cache.clear()
            if w==0x10500073 and self.mode==0:raise Fault(2,w)
            self.pc+=4;return
        super().execute(w)
    def step(self):
        if self.stopped:raise Trap("RV64 already stopped")
        if self.steps>=self.budget:raise Trap("RV64 native step budget")
        pending=self.pending()&self.csrs[MIE]&self.csrs[MIDELEG]
        if self.mode!=3 and pending and (self.mode==0 or self.csrs[MSTATUS]&2):
            self.trap(next(i for i in (9,1,5) if pending&(1<<i)),0,True)
        else:
            self.instruction_length=2
            try:
                self.word=self.memory(self.pc,2,fetch=True)
                if self.word&3==3:
                    self.instruction_length=4;self.word|=self.memory((self.pc+2)&MASK,2,fetch=True)<<16
                    w=self.word
                else:
                    try:w=expand(self.word)
                    except ValueError:raise Fault(2,self.word)
                self.execute(w)
            except Fault as f:self.trap(f.cause,self.word if f.cause==2 else f.value)
        self.regs[0]=0;self.steps+=1;self.mtime=(self.mtime+1)&MASK

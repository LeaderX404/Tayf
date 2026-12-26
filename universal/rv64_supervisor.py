"""RV64 single-hart S-mode, synchronous delegation and Sv39 page tables."""
from .rv64 import Machine as Base, Fault, MSTATUS, MIE, MTVEC, MEPC, MCAUSE, MTVAL, MIP, MASK, RAM, MTIMER
from .rv32 import Trap

SSTATUS,STVEC,SSCRATCH,SEPC,SCAUSE,STVAL,SATP,MEDELEG=0x100,0x105,0x140,0x141,0x142,0x143,0x180,0x302
SMASK=(1<<1)|(1<<5)|(1<<8)|(1<<18)|(1<<19)
MMASK=SMASK|(3<<11)|(1<<7)|(1<<3)

class Machine(Base):
    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs)
        self.csrs.update({k:0 for k in (STVEC,SSCRATCH,SEPC,SCAUSE,STVAL,SATP,MEDELEG)})
    def csr_read(self,c):
        if self.mode<(c>>8&3) or c not in (*self.csrs,SSTATUS,MIP):
            raise Fault(2,self.word)
        if c==SSTATUS:return self.csrs[MSTATUS]&SMASK
        if c==MIP:return MTIMER if self.mtime>=self.mtimecmp else 0
        return self.csrs[c]
    def csr_write(self,c,v):
        self.csr_read(c)
        if c==MIP:raise Fault(2,self.word)
        if c==SSTATUS:
            self.csrs[MSTATUS]=(self.csrs[MSTATUS]&~SMASK)|(v&SMASK)
            return
        if c==MSTATUS and (v&~MMASK or (v>>11)&3==2):raise Fault(2,self.word)
        if c==MIE and v&~MTIMER:raise Fault(2,self.word)
        if c in (STVEC,SEPC,MTVEC,MEPC) and v&3:raise Fault(2,self.word)
        if c==SATP and (v>>60 not in (0,8) or (v>>44)&65535):raise Fault(2,self.word)
        if c==MEDELEG:v&=0xB3FF # supported synchronous exceptions, not M ECALL
        self.csrs[c]=v&MASK
    def translate(self,va,write,fetch):
        satp=self.csrs[SATP]
        if self.mode==3 or satp>>60==0:return va
        cause=12 if fetch else 15 if write else 13
        def bad():raise Fault(cause,va)
        if not 0<=va<=MASK or va>>39 not in (0,(1<<25)-1) or bool(va&(1<<38))!=bool(va>>39):bad()
        table=(satp&((1<<44)-1))<<12
        for level in (2,1,0):
            p=table+((va>>(12+9*level))&511)*8
            if not 0<=p<=RAM-8:bad()
            d=int.from_bytes(self.ram[p:p+8],"little")
            if not d&1 or d&4 and not d&2 or d>>54:bad()
            ppn=(d>>10)&((1<<44)-1)
            if d&10:
                status=self.csrs[MSTATUS]
                user=bool(d&16)
                if self.mode==0 and not user or self.mode==1 and user and (fetch or not status&(1<<18)):bad()
                if fetch and not d&8 or write and not d&4 or not fetch and not write and not (d&2 or status&(1<<19) and d&8):bad()
                bits=9*level
                if ppn&((1<<bits)-1):bad()
                pa=(ppn<<12)|(va&((1<<(12+bits))-1))
                # Hardware A/D update; no mutation for denied access.
                updated=d|64|(128 if write else 0)
                if updated!=d:self.ram[p:p+8]=updated.to_bytes(8,"little")
                return pa
            if d&0xD0:bad()
            table=ppn<<12
        bad()
    def memory(self,addr,size,write=None,fetch=False):
        if addr%size:raise Fault(0 if fetch else 6 if write is not None else 4,addr)
        pa=self.translate(addr,write is not None,fetch)
        try:return super().memory(pa,size,write,fetch)
        except Fault as e:raise Fault(e.cause,addr) from e
    def trap(self,cause,value,interrupt=False):
        if len(self.traps)>=4096:raise Trap("RV64 trap trace budget")
        s=self.csrs[MSTATUS]
        if self.mode!=3 and not interrupt and self.csrs[MEDELEG]&(1<<cause):
            self.csrs[MSTATUS]=(s&~((1<<8)|(1<<5)|(1<<1)))|(self.mode<<8)|((s&2)<<4)
            self.csrs[SEPC],self.csrs[SCAUSE],self.csrs[STVAL]=self.pc,cause,value&MASK
            self.traps.append((self.mode,self.pc,cause,value&MASK))
            self.mode,self.pc=1,self.csrs[STVEC]
        else:
            super().trap(cause,value,interrupt)
            self.csrs[MSTATUS]|=s&SMASK
    def execute(self,w):
        s=self.csrs[MSTATUS]
        if w==0x00000073:raise Fault(8+self.mode if self.mode!=3 else 11,0)
        if w==0x30200073 and self.mode==3:
            super().execute(w)
            self.csrs[MSTATUS]|=s&SMASK
        elif w==0x10200073 and self.mode!=0:
            self.mode=(s>>8)&1
            self.csrs[MSTATUS]=(s&~((1<<8)|(1<<5)|(1<<1)))|32|((s>>4)&2)
            self.pc=self.csrs[SEPC]
        elif w&0xfe007fff==0x12000073 and self.mode!=0:self.pc=(self.pc+4)&MASK
        else:super().execute(w)

"""Strict static ELF64 ET_EXEC runner: RV64/A64 integer subset, write/exit only.
No host syscalls, dynamic loader, Linux kernel, or arbitrary filesystem access.
"""
import struct
from universal.rv64_supervisor import Machine as RV, Fault
from universal.a64_system import Machine as ARM, Abort
from universal.rv32 import Trap
RAM=1<<20
STACK=0xf0000

def load(data):
    if type(data) is not bytes or not 64<=len(data)<=RAM:raise Trap("ELF size")
    ident,typ,arch,ver,entry,phoff,shoff,flags,eh,phsz,phnum,*_=struct.unpack_from("<16sHHIQQQIHHHHHH",data)
    if ident[:7]!=b"\x7fELF\x02\x01\x01" or typ!=2 or arch not in (183,243) or ver!=1 or eh!=64 or phsz!=56 or not 1<=phnum<=16 or not 64<=phoff<=len(data)-phsz*phnum or flags!=0:raise Trap("unsupported ELF header")
    mem=bytearray(RAM); regions=[]
    for i in range(phnum):
        t,pflags,off,va,pa,fs,ms,align=struct.unpack_from("<IIQQQQQQ",data,phoff+i*56)
        if t in (2,3,7):raise Trap("dynamic/interpreter/TLS unsupported")
        if t!=1:continue
        if pflags&~7 or pflags&3==3 or not 0<ms<=STACK or not 0x1000<=va<=STACK-ms or fs>ms or off>len(data)-fs or align>1 and (align&(align-1) or (va-off)%align):raise Trap("invalid PT_LOAD")
        if any(va<b and va+ms>a for a,b,_ in regions):raise Trap("overlap PT_LOAD")
        mem[va:va+fs]=data[off:off+fs];regions.append((va,va+ms,pflags))
    if entry%4 or not any(a<=entry<=b-4 and f&1 for a,b,f in regions):raise Trap("invalid ELF entry")
    regions.append((STACK,RAM,6))
    return arch,entry,mem,regions

class Process:
    def __init__(self,data):
        arch,entry,mem,regions=load(data)
        self.arch,self.regions=arch,regions
        outer=self
        class R(RV):
            def memory(s,addr,size,write=None,fetch=False):
                outer.check(addr,size,1 if fetch else 2 if write is not None else 4)
                return super().memory(addr,size,write,fetch)
            def execute(s,w):
                if w==0x73:outer.syscall(s.regs[17],s.regs[10:13]);s.pc+=4
                else:super().execute(w)
        class A(ARM):
            def access(s,addr,size,write=None,execute=False):
                outer.check(addr,size,1 if execute else 2 if write is not None else 4)
                return super().access(addr,size,write,execute)
            def system_instruction(s,w):
                if w==0xd4000001:outer.syscall(s.x[8],s.x[:3]);s.pc+=4;s.steps+=1
                else:super().system_instruction(w)
        self.cpu=R() if arch==243 else A();self.cpu.ram=mem;self.cpu.pc=entry
        if arch==243:self.cpu.mode=0;self.cpu.regs[2]=RAM-16
        else:self.cpu.el=0;self.cpu.sp=RAM-16
        self.stdout=bytearray();self.exit_code=None
    def check(self,a,n,f):
        if not any(x<=a and 0<n<=y-a and flags&f for x,y,flags in self.regions):raise Trap("ELF permissions")
    def syscall(self,n,args):
        if n==93:self.exit_code=args[0]&255;return
        if n!=64 or args[0]!=1 or args[2]>65536-len(self.stdout):raise Trap("unsupported guest syscall")
        if args[2]:
            self.check(args[1],args[2],4)
            self.stdout.extend(self.cpu.ram[args[1]:args[1]+args[2]])
        if self.arch==243:self.cpu.regs[10]=args[2]
        else:self.cpu.x[0]=args[2]
    def run(self,budget=10000):
        if not 1<=budget<=200000:raise ValueError("ELF budget")
        for _ in range(budget):
            self.cpu.step()
            if getattr(self.cpu,"traps",[]) or getattr(self.cpu,"exceptions",[]):raise Trap("ELF guest exception")
            if self.exit_code is not None:return self.exit_code,bytes(self.stdout)
        raise Trap("ELF step budget")

"""Bounded IA-32 protected-mode/paging witness for real Rukn K1 images.

Legacy BIOS EDD is a synthetic firmware service, not a ROM. Decode and execute
guest bytes; never recognize guest strings or kernel-specific code addresses.
Only the non-PAE, flat-segment, 32-bit interrupt-gate subset is implemented.
"""
from dataclasses import dataclass
import argparse
import json
from pathlib import Path
from .x86_boot import Machine as BootMachine, Segment, MAX_IMAGE, RAM_SIZE
from .rv32 import Trap, sx
from .legacy_timer import Timer

MASK = 0xFFFFFFFF
PG, WP, PE = 1 << 31, 1 << 16, 1
MAX_STEPS = 200_000
MAX_VIRTUAL_STEPS = 50_000_000


@dataclass(frozen=True)
class PageFault(Exception):
    address: int
    error: int


class Machine(BootMachine):
    def __init__(self, image):
        super().__init__(image)
        self.image = image
        self.regs[2] = 0x80  # legacy first hard disk boot handoff
        self.cpl = self.cr2 = self.cr3 = 0
        self.idtr = (0, 0)
        self.tr = None
        self.carry = False
        self.rep_elements = 0
        self.disk_reads = []
        self.cr3_history = []
        self.ring3_entries = []
        self.page_faults = []
        self.user_writes = []
        self.software_interrupts = 0
        self.timer = Timer()
        self.timer_trace = []
        self.batched_iterations = 0

    def phys_write(self, address, size, value):
        if not 0 <= address <= RAM_SIZE - size:
            raise Trap("x86 physical memory fault")
        self.ram[address:address+size] = (value & ((1 << (size*8))-1)).to_bytes(size,"little")

    def translate(self, address, write=False, supervisor=False):
        if not 0 <= address <= MASK:
            raise Trap("x86 linear range")
        if not self.cr0 & PG:
            return address
        user = self.cpl == 3 and not supervisor
        error = (2 if write else 0) | (4 if user else 0)
        pde_addr = self.cr3 + (address >> 22) * 4
        pde = self.read(pde_addr,4)
        if not pde & 1:
            raise PageFault(address,error)
        if pde & 128:
            raise Trap("large IA-32 pages unsupported")
        pte_addr = (pde & 0xFFFFF000) + ((address >> 12) & 1023) * 4
        pte = self.read(pte_addr,4)
        if not pte & 1:
            raise PageFault(address,error)
        if (user and not (pde & pte & 4)) or (write and (user or self.cr0 & WP) and not (pde & pte & 2)):
            raise PageFault(address,error | 1)
        # Architectural accessed/dirty bits, without a TLB cache.
        self.phys_write(pde_addr,4,pde | 32)
        self.phys_write(pte_addr,4,pte | 32 | (64 if write else 0))
        return (pte & 0xFFFFF000) + (address & 4095)

    def mem_read(self, address, size, supervisor=False):
        return sum(self.read(self.translate(address+i,supervisor=supervisor),1) << (8*i)
                   for i in range(size))

    def mem_write(self,address,size,value):
        mapped = [self.translate(address+i,write=True) for i in range(size)]
        if any(not 0 <= addr < RAM_SIZE for addr in mapped):
            raise Trap("x86 physical memory fault")
        for i,addr in enumerate(mapped):
            self.phys_write(addr,1,value >> (8*i))
        if self.cpl == 3:
            if len(self.user_writes) >= 256:
                raise Trap("user write trace budget")
            self.user_writes.append((self.cr3,address,mapped[0],size,value & ((1 << (8*size))-1)))

    def fetch(self,size=1):
        value = self.mem_read(self.linear(1,self.ip,size),size)
        self.ip += size
        return value

    def table_descriptor(self, selector):
        base,limit=self.gdtr
        index=selector & ~7
        if selector & 4 or index == 0 or index+7 > limit:
            raise Trap("unsupported selector")
        d=self.mem_read(base+index,8,supervisor=True)
        access=(d>>40)&255
        if not access & 128:
            raise Trap("nonpresent descriptor")
        segbase=((d>>16)&0xFFFFFF)|((d>>32)&0xFF000000)
        seglimit=(d&0xFFFF)|((d>>32)&0xF0000)
        if d & (1<<55):
            seglimit=(seglimit<<12)|4095
        if d & (1<<53):
            raise Trap("long mode unsupported")
        return Segment(segbase,seglimit,bool(d&(1<<54)),bool(access&8)),access

    def checked_segment(self,selector,code=False,cpl=None,stack=False):
        seg,access=self.table_descriptor(selector)
        level=self.cpl if cpl is None else cpl
        dpl=(access>>5)&3
        rpl=selector&3
        if not access & 16 or seg.code != code or access & 4:
            raise Trap("unsupported segment type")
        if code:
            if rpl != level or dpl != level or not seg.wide:
                raise Trap("invalid code privilege/default size")
        elif stack:
            if rpl != level or dpl != level or not access & 2 or not seg.wide:
                raise Trap("invalid stack privilege")
        elif max(level,rpl) > dpl or not access & 2:
            raise Trap("invalid data privilege")
        return seg

    def load_segment(self,reg,selector):
        if reg not in (0,2,3,4,5):
            raise Trap("unsupported segment load")
        seg=(self.checked_segment(selector,stack=reg==2) if self.cr0&PE
             else Segment(selector<<4,0xFFFF))
        self.selectors[reg],self.segments[reg]=selector,seg

    def set_cs(self,selector,ip,level):
        seg=self.checked_segment(selector,code=True,cpl=level)
        if ip>seg.limit:
            raise Trap("code segment limit")
        self.selectors[1],self.segments[1],self.cpl,self.ip=selector,seg,level,ip

    def push(self,value):
        sp=(self.regs[4]-4)&MASK
        self.mem_write(self.linear(2,sp,4),4,value)
        self.regs[4]=sp

    def pop(self):
        sp=self.regs[4]
        result=self.mem_read(self.linear(2,sp,4),4)
        self.regs[4]=(sp+4)&MASK
        return result

    def flags(self):
        return 2 | int(self.carry) | (int(self.zero)<<6) | (int(self.interrupts)<<9) | (int(self.direction)<<10)

    def set_flags(self,flags):
        # IOPL=0 and no VM86, NT or TF in this witness.
        if flags & ((3<<12)|(1<<14)|(1<<17)|(1<<8)):
            raise Trap("unsupported EFLAGS")
        self.carry,self.zero,self.interrupts,self.direction=(bool(flags&bit) for bit in (1,64,512,1024))

    def irq(self,vector,return_ip,software=False,error=None):
        if not self.cr0 & PE:
            raise Trap("real-mode interrupt unsupported")
        base,limit=self.idtr
        if vector*8+7>limit:
            raise Trap("IDT limit")
        gate=self.mem_read(base+vector*8,8,supervisor=True)
        access=(gate>>40)&255
        if access&0x9F!=0x8E or (software and self.cpl>((access>>5)&3)):
            raise Trap("invalid gate or interrupt privilege")
        selector=(gate>>16)&0xFFFF
        target=(gate&0xFFFF)|((gate>>32)&0xFFFF0000)
        target_level=selector&3
        self.checked_segment(selector,code=True,cpl=target_level)
        if target_level>self.cpl:
            raise Trap("invalid interrupt target")
        old_flags,old_cs,old_ss,old_sp=self.flags(),self.selectors[1],self.selectors[2],self.regs[4]
        if self.cpl!=target_level:
            if target_level!=0 or self.tr is None:
                raise Trap("unsupported privilege stack switch")
            tss=self.tr
            sp=self.mem_read(tss.base+4,4,supervisor=True)
            ss=self.mem_read(tss.base+8,2,supervisor=True)
            self.cpl=0
            self.load_segment(2,ss)
            self.regs[4]=sp
            self.push(old_ss)
            self.push(old_sp)
        self.push(old_flags)
        self.push(old_cs)
        self.push(return_ip)
        if error is not None:
            self.push(error)
        self.set_cs(selector,target,target_level)
        self.interrupts=False

    def iret(self):
        ip,cs,flags=self.pop(),self.pop(),self.pop()
        level=cs&3
        if level<self.cpl or level not in (0,3):
            raise Trap("unsupported IRET privilege")
        if level!=self.cpl:
            sp,ss=self.pop(),self.pop()
            self.checked_segment(ss,cpl=level,stack=True)
            self.set_cs(cs,ip,level)
            self.load_segment(2,ss)
            self.regs[4]=sp
            if level==3:
                if len(self.ring3_entries)>=256:
                    raise Trap("ring transition trace budget")
                self.ring3_entries.append((self.cr3,ip,sp))
        else:
            self.set_cs(cs,ip,level)
        self.set_flags(flags)

    def bios_edd(self):
        # Firmware handoff service INT 13h AH=42, read-only disk.
        if self.get(4,8)!=0x42 or self.get(2,8)!=0x80:
            raise Trap("unsupported EDD operation")
        dap=self.linear(3,self.get(6,16),16)
        if self.mem_read(dap,2)!=16:
            raise Trap("unsupported EDD packet")
        count=self.mem_read(dap+2,2)
        off=self.mem_read(dap+4,2)
        seg=self.mem_read(dap+6,2)
        lba=self.mem_read(dap+8,8)
        target=(seg<<4)+off
        if not 1<=count<=127 or off+count*512>65536 or target+count*512>RAM_SIZE or (lba+count)*512>len(self.image):
            self.carry=True
            self.put(4,8,1)
            return
        self.ram[target:target+count*512]=self.image[lba*512:(lba+count)*512]
        self.disk_reads.append((lba,count,target))
        self.carry=False
        self.put(4,8,0)

    def rm(self,m):
        """32-bit ModR/M and SIB. Return (register?, index or linear address)."""
        mod,reg=m>>6,m&7
        if mod==3:
            return True,reg
        if not self.segments[1].wide:
            raise Trap("16-bit addressing unsupported here")
        use_ss=False
        if reg==4:
            sib=self.fetch()
            scale,index,base=sib>>6,(sib>>3)&7,sib&7
            off=0 if index==4 else self.regs[index]<<scale
            if mod==0 and base==5:
                off+=self.fetch(4)
            else:
                off+=self.regs[base]
                use_ss=base in (4,5)
        elif mod==0 and reg==5:
            off=self.fetch(4)
        else:
            off=self.regs[reg]
            use_ss=reg in (4,5)
        if mod==1:
            off+=sx(self.fetch(),8)
        elif mod==2:
            off+=sx(self.fetch(4),32)
        # Segment limit checked with actual operand width in accessors.
        return False,(2 if use_ss else 3,off&MASK)

    def operand(self,d,bits):
        return self.get(d[1],bits) if d[0] else self.mem_read(self.linear(*d[1],bits//8),bits//8)

    def assign(self,d,bits,value):
        if d[0]:
            self.put(d[1],bits,value)
        else:
            self.mem_write(self.linear(*d[1],bits//8),bits//8,value)

    def alu(self,op,a,b,bits):
        mask=(1<<bits)-1
        b&=mask
        if op=="cmp" or op=="sub":
            result=a-b
            self.carry=a<b
        elif op=="add":
            result=a+b
            self.carry=result>mask
        elif op=="or":
            result=a|b
            self.carry=False
        elif op=="xor":
            result=a^b
            self.carry=False
        elif op=="test":
            result=a&b
            self.carry=False
        else:
            raise Trap("unsupported ALU")
        self.zero=(result&mask)==0
        return result&mask

    def branch(self,cond):
        if cond not in (2,3,4,5,6,7):
            raise Trap("unsupported condition")
        return {2:self.carry,3:not self.carry,4:self.zero,5:not self.zero,
                6:self.zero or self.carry,7:not self.zero and not self.carry}[cond]

    def step(self):
        if self.halted:
            return
        self.timer.update(self.steps)
        if self.interrupts and self.timer.ready():
            if len(self.timer_trace)>=4096:
                raise Trap("IRQ trace budget")
            self.timer_trace.append((self.cpl,self.cr3,self.ip))
            self.irq(self.timer.accept(),self.ip)
            self.steps+=1
            return
        start=self.ip
        try:
            self.execute()
        except PageFault as fault:
            self.cr2=fault.address
            self.page_faults.append((self.cr3,fault.address,fault.error,self.cpl,start))
            try:
                self.irq(14,start,error=fault.error)
            except PageFault as nested:
                raise Trap("nested page fault unsupported") from nested
        self.steps+=1

    def execute(self):
        wide=self.segments[1].wide
        bits=32 if wide else 16
        opcode=self.fetch()
        rep=False
        if opcode==0x66:
            bits=48-bits
            opcode=self.fetch()
        if opcode==0xF3:
            rep=True
            opcode=self.fetch()
            if opcode not in (0xA4,0xAB):
                raise Trap("unsupported REP")
        if opcode in (0xFA,0xFB):
            if self.cpl:
                raise Trap("privileged interrupt flag")
            self.interrupts=opcode==0xFB
        elif opcode==0xFC:
            self.direction=False
        elif opcode in (0x31,0x29,0x39,0x84,0x85,0x88,0x89,0x8B):
            m=self.fetch()
            d=self.rm(m)
            r=(True,(m>>3)&7)
            width=8 if opcode in (0x84,0x88) else bits
            if opcode in (0x88,0x89,0x8B):
                if opcode==0x8B:
                    r,d=d,r
                self.assign(d,width,self.operand(r,width))
            else:
                op={0x31:"xor",0x29:"sub",0x39:"cmp",0x84:"test",0x85:"test"}[opcode]
                result=self.alu(op,self.operand(d,width),self.operand(r,width),width)
                if op not in ("cmp","test"):
                    self.assign(d,width,result)
        elif opcode==0x8E:
            m=self.fetch()
            if m>>6!=3:
                raise Trap("memory segment load unsupported")
            self.load_segment((m>>3)&7,self.get(m&7,16))
        elif 0xB8<=opcode<=0xBF:
            self.put(opcode-0xB8,bits,self.fetch(bits//8))
        elif 0xB0<=opcode<=0xB7:
            self.put(opcode-0xB0,8,self.fetch())
        elif opcode in (0xC6,0xC7,0x80,0x81,0x83,0xF6,0xC1):
            m=self.fetch()
            kind=(m>>3)&7
            d=self.rm(m)
            width=8 if opcode in (0xC6,0x80,0xF6) else bits
            if opcode in (0xC6,0xC7):
                if kind!=0:
                    raise Trap("unsupported MOV group")
                self.assign(d,width,self.fetch(width//8))
            elif opcode==0xC1:
                if kind not in (4,5):
                    raise Trap("unsupported shift")
                count=self.fetch()&31
                val=self.operand(d,width)
                if count:
                    if kind==4:
                        self.carry=bool((val>>(width-count))&1) if count<=width else False
                        val=(val<<count)&((1<<width)-1)
                    else:
                        self.carry=bool((val>>(count-1))&1)
                        val>>=count
                    self.zero=val==0
                    self.assign(d,width,val)
            else:
                op=({0:"add",1:"or",6:"xor",7:"cmp"}.get(kind) if opcode!=0xF6
                    else "test" if kind==0 else None)
                val=sx(self.fetch(),8) if opcode==0x83 else self.fetch(width//8)
                result=self.alu(op,self.operand(d,width),val,width)
                if op not in ("cmp","test"):
                    self.assign(d,width,result)
        elif opcode in (0x05,0x0D,0x3D,0xA8):
            width=8 if opcode==0xA8 else bits
            op={5:"add",13:"or",61:"cmp",168:"test"}[opcode]
            val=self.alu(op,self.get(0,width),self.fetch(width//8),width)
            if op not in ("cmp","test"):
                self.put(0,width,val)
        elif opcode in (0xA1,0xA3):
            offset=self.fetch(4 if wide else 2)
            address=self.linear(3,offset,bits//8)
            if opcode==0xA1:
                self.put(0,bits,self.mem_read(address,bits//8))
            else:
                self.mem_write(address,bits//8,self.get(0,bits))
        elif opcode==0x0F:
            op=self.fetch()
            if 0x80<=op<=0x8F:
                rel=sx(self.fetch(bits//8),bits)
                if self.branch(op&15):
                    self.ip=(self.ip+rel)&(MASK if wide else 0xFFFF)
            elif op==0x01:
                if self.cpl:
                    raise Trap("privileged descriptor table")
                m=self.fetch()
                if not wide and m==0x16:
                    d=self.linear(3,self.fetch(2),6)
                else:
                    dest=self.rm(m)
                    if dest[0]:
                        raise Trap("table register operand")
                    d=self.linear(*dest[1],6)
                limit=self.mem_read(d,2)
                base=self.mem_read(d+2,4)&(0xFFFFFF if bits==16 else MASK)
                if (m>>3)&7==2:
                    self.gdtr=(base,limit)
                elif (m>>3)&7==3:
                    self.idtr=(base,limit)
                else:
                    raise Trap("unsupported descriptor table")
            elif op==0x00:
                m=self.fetch()
                if self.cpl or m!=0xD8:
                    raise Trap("unsupported LTR")
                seg,access=self.table_descriptor(self.get(0,16))
                if access!=0x89 or seg.limit<103:
                    raise Trap("unsupported TSS")
                self.tr=seg
            elif op in (0x20,0x22):
                m=self.fetch()
                if self.cpl or m>>6!=3:
                    raise Trap("privileged control register")
                cr=(m>>3)&7
                if op==0x20 and cr in (0,2,3):
                    self.put(m&7,32,{0:self.cr0,2:self.cr2,3:self.cr3}[cr])
                elif op==0x22 and cr==0:
                    value=self.get(m&7,32)
                    if value&~(PE|PG|WP|0x10) or not value&PE or not value&0x10:
                        raise Trap("unsupported CR0")
                    self.cr0=value
                elif op==0x22 and cr==3:
                    value=self.get(m&7,32)
                    if value&4095 or value>=RAM_SIZE:
                        raise Trap("invalid CR3")
                    self.cr3=value
                    self.cr3_history.append(value)
                else:
                    raise Trap("unsupported CR")
            else:
                raise Trap(f"unsupported x86 0F opcode {op:#x}")
        elif opcode==0xEA:
            offset,selector=self.fetch(bits//8),self.fetch(2)
            if self.cr0&PE:
                self.set_cs(selector,offset,self.cpl)
            else:
                self.segments[1]=Segment(selector<<4,0xFFFF)
                self.selectors[1],self.ip=selector,offset
        elif opcode in (0xE8,0xE9,0xEB,0xE2) or 0x70<=opcode<=0x7F:
            n=1 if opcode in (0xEB,0xE2) or 0x70<=opcode<=0x7F else bits//8
            rel=sx(self.fetch(n),8*n)
            take=True
            if opcode==0xE8:
                if not wide or bits!=32:
                    raise Trap("16-bit CALL unsupported")
                self.push(self.ip)
            elif opcode==0xE2:
                width=32 if wide else 16
                self.put(1,width,self.get(1,width)-1)
                take=self.get(1,width)!=0
            elif 0x70<=opcode<=0x7F:
                take=self.branch(opcode&15)
            if take:
                self.ip=(self.ip+rel)&(MASK if wide else 0xFFFF)
        elif opcode==0xCD:
            vector=self.fetch()
            if not self.cr0&PE:
                if vector!=0x13:
                    raise Trap("unsupported BIOS service")
                self.bios_edd()
            else:
                self.irq(vector,self.ip,software=True)
                self.software_interrupts+=1
        elif opcode==0xCF:
            if bits!=32:
                raise Trap("IRET16 unsupported")
            self.iret()
        elif opcode in (0xA4,0xAB,0xAC):
            addr_bits=32 if wide else 16
            count=self.get(1,addr_bits) if rep else 1
            if count>65536 or self.rep_elements+count>200000:
                raise Trap("REP element budget")
            size=bits//8 if opcode==0xAB else 1
            for _ in range(count):
                if opcode==0xAB:
                    value=self.get(0,bits)
                else:
                    value=self.mem_read(self.linear(3,self.get(6,addr_bits),size),size)
                delta=-size if self.direction else size
                if opcode==0xAC:
                    self.put(0,8,value)
                else:
                    self.mem_write(self.linear(0,self.get(7,addr_bits),size),size,value)
                    self.put(7,addr_bits,self.get(7,addr_bits)+delta)
                if opcode!=0xAB:
                    self.put(6,addr_bits,self.get(6,addr_bits)+delta)
                if rep:
                    self.put(1,addr_bits,self.get(1,addr_bits)-1)
            self.rep_elements+=count
        elif opcode in (0xE6,0xEC,0xEE):
            if self.cpl:
                raise Trap("user I/O unsupported")
            port=self.fetch() if opcode==0xE6 else self.get(2,16)
            if opcode==0xEC:
                self.put(0,8,self.uart.read(port))
            elif port in (0x20,0x21,0xA0,0xA1,0x40,0x43):
                self.timer.write(port,self.get(0,8),self.steps)
            else:
                self.uart.write(port,self.get(0,8))
        elif 0x48<=opcode<=0x4F:
            reg=opcode-0x48
            self.put(reg,bits,self.get(reg,bits)-1)
            self.zero=self.get(reg,bits)==0
        elif 0x50<=opcode<=0x5F or opcode in (0x60,0x61,0x68,0x6A,0xC3):
            if bits!=32:
                raise Trap("16-bit stack operation unsupported")
            if 0x50<=opcode<=0x57:
                self.push(self.regs[opcode-0x50])
            elif 0x58<=opcode<=0x5F:
                self.regs[opcode-0x58]=self.pop()
            elif opcode==0x60:
                for val in tuple(self.regs):
                    self.push(val)
            elif opcode==0x61:
                for reg in reversed(range(8)):
                    val=self.pop()
                    if reg!=4:
                        self.regs[reg]=val
            elif opcode in (0x68,0x6A):
                self.push(self.fetch(4) if opcode==0x68 else sx(self.fetch(),8))
            else:
                self.ip=self.pop()
        elif opcode==0x90:
            pass
        elif opcode==0xF4:
            if self.cpl or self.interrupts:
                raise Trap("privileged/nonquiescent HLT")
            self.halted=True
        else:
            raise Trap(f"unsupported x86 opcode {opcode:#x}")

    def batch_dec_jnz(self,remaining):
        """Exact shortcut for DEC ECX; JNZ back to DEC (32-bit near form).

        No external effects except flags/ECX/EIP. Do not cross an IRQ boundary,
        a page boundary, or an instruction budget. Live step() never batches.
        """
        if self.cpl!=3 or not self.segments[1].wide or not 2<=self.regs[1]<=MASK or remaining<2:
            return False
        if self.ip&4095>4089 or self.ip+6>self.segments[1].limit:
            return False
        try:
            address=self.linear(1,self.ip,7)
            if address&4095>4089:
                return False
            if self.mem_read(address,7)!=int.from_bytes(b"\x49\x0f\x85\xf9\xff\xff\xff","little"):
                return False
        except (PageFault,Trap):
            return False
        self.timer.update(self.steps)
        if self.interrupts and self.timer.ready():
            return False
        limit=remaining
        if self.timer.next_tick is not None:
            limit=min(limit,self.timer.next_tick-self.steps)
        n=min(self.regs[1],limit//2)
        if n<2:
            return False
        self.regs[1]-=n
        self.zero=self.regs[1]==0
        if self.zero:
            self.ip+=7
        self.steps+=2*n
        self.batched_iterations+=n
        return True

    def run(self,budget=MAX_STEPS):
        if type(budget) is not int or not 1<=budget<=MAX_VIRTUAL_STEPS:
            raise ValueError("invalid IA-32 budget")
        deadline=self.steps+budget
        dispatches=0
        while not self.halted and self.steps<deadline:
            if dispatches>=MAX_STEPS:
                raise Trap("IA-32 host dispatch budget")
            if not self.batch_dec_jnz(deadline-self.steps):
                self.step()
            dispatches+=1
        if not self.halted:
            raise Trap("IA-32 instruction budget")
        return bytes(self.uart.output)

    def report(self):
        return {**super().report(),"schema":"tayf.x86.pm.v1","cpl":self.cpl,
                "paging":bool(self.cr0&PG),"cr3_history":self.cr3_history,
                "disk_reads":self.disk_reads,"ring3_entries":self.ring3_entries,
                "page_faults":self.page_faults,"user_writes":self.user_writes,
                "software_interrupts":self.software_interrupts,"rep_elements":self.rep_elements}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image",type=Path)
    parser.add_argument("--budget",type=int,default=MAX_STEPS)
    args=parser.parse_args()
    with args.image.open("rb") as f:
        machine=Machine(f.read(MAX_IMAGE+1))
    machine.run(args.budget)
    print(json.dumps({**machine.report(),"timer_trace":machine.timer_trace,"batched_iterations":machine.batched_iterations},sort_keys=True))


if __name__=="__main__":
    main()

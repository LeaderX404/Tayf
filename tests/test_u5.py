import unittest,struct
from universal.rv64_supervisor import Machine, MSTATUS,MEPC,SATP,STVEC,SEPC,MEDELEG,SCAUSE,STVAL,Fault
from elf64_reference import Process
from universal.platforms import RiscV,Arm64
from universal.virtio_net import BASE,HDR
from universal.fabric import Fabric,Window
from universal.ptx import run as ptx
from universal.ethos_u55 import run as ethos
from universal.rv32 import Trap
from universal.legacy_timer import Timer

def words(*w):return struct.pack("<"+"I"*len(w),*w)
def addi(rd,rs,i):return ((i&4095)<<20)|(rs<<15)|(rd<<7)|0x13
def sw(offset):return ((offset>>5)<<25)|(2<<20)|(1<<15)|(2<<12)|((offset&31)<<7)|0x23
def lw(offset):return (offset<<20)|(1<<15)|(2<<12)|(3<<7)|3
def movz(rd,v):return 0xd2800000|(v<<5)|rd
def elf(arch,code):
    # Static executable with separate RX code and R data, and zero-initialized BSS.
    h=struct.pack("<16sHHIQQQIHHHHHH",b"\x7fELF\x02\x01\x01"+b"\0"*9,2,arch,1,0x1000,64,0,0,64,56,2,0,0,0)
    ph=lambda f,o,v,n,m:struct.pack("<IIQQQQQQ",1,f,o,v,v,n,m,1)
    return h+ph(5,176,0x1000,len(code),len(code))+ph(4,176+len(code),0x2000,3,16)+code+b"U5\n"
class U5(unittest.TestCase):
    def test_sv39(self):
        m=Machine(words(0x30200073))
        def pte(a,v):m.ram[a:a+8]=v.to_bytes(8,"little")
        pte(0x3000,4<<10|1);pte(0x4000,5<<10|1)
        pte(0x5000+8*1,1<<10|0xb);pte(0x5000+8*2,2<<10|0x1b);pte(0x5000+8*6,6<<10|0x17)
        m.ram[0x1100:0x1104]=words(0x10200073)
        m.ram[0x2000:0x2008]=words(addi(7,0,42),0x73)
        m.csrs.update({MSTATUS:1<<11,MEPC:0x1100,SATP:(8<<60)|3,SEPC:0x2000,STVEC:0x1180,MEDELEG:1<<8})
        m.step();self.assertEqual(m.mode,1);m.step();self.assertEqual(m.mode,0);m.step();self.assertEqual(m.regs[7],42)
        m.memory(0x6000,4,55);self.assertEqual(m.memory(0x6000,4),55)
        self.assertEqual(int.from_bytes(m.ram[0x5030:0x5038],"little")&0xc0,0xc0)
        with self.assertRaises(Fault):m.memory(0x2000,4,1)
        with self.assertRaises(Fault):m.memory(0x1000,4,fetch=True)
        m.step();self.assertEqual((m.mode,m.pc,m.csrs[SCAUSE],m.csrs[SEPC]),(1,0x1180,8,0x2004))
        with self.assertRaises(Fault):m.memory(0x6000,4)
    def test_elf(self):
        rv=words(addi(10,0,1),0x000025b7,addi(12,0,3),addi(17,0,64),0x73,addi(10,0,7),addi(17,0,93),0x73)
        arm=words(movz(0,1),movz(1,0x2000),movz(2,3),movz(8,64),0xd4000001,movz(0,7),movz(8,93),0xd4000001)
        for arch,code in ((243,rv),(183,arm)):
            p=Process(elf(arch,code));self.assertEqual(p.run(),(7,b"U5\n"));self.assertEqual(p.cpu.ram[0x2003:0x2010],bytes(13))
            bad=bytearray(elf(arch,code));bad[68]=7
            with self.assertRaises(Trap):Process(bytes(bad))
    def net(self,cls):
        m=cls();rv=cls==RiscV; cpu=m.regs if rv else m.x;cpu[1]=BASE
        def reg(off,v=None):
            cpu[2]=v or 0
            w=(sw(off) if v is not None else lw(off)) if rv else ((0xb9000000 if v is not None else 0xb9400000)|(off//4<<10)|(1<<5)|(2 if v is not None else 3))
            m.ram[m.pc:m.pc+4]=words(w);m.step()
            self.assertFalse(m.traps if rv else m.exceptions)
            return cpu[3]
        self.assertEqual(reg(0),0x74726976)
        reg(0x70,1);reg(0x70,3);reg(0x14,1);self.assertEqual(reg(0x10),1);reg(0x24,1);reg(0x20,1);reg(0x70,11)
        for q in (0,1):
            reg(0x30,q);reg(0x38,8)
            for off,addr in ((0x80,0x4000+q*0x1000),(0x90,0x4100+q*0x1000),(0xa0,0x4200+q*0x1000)):reg(off,addr)
            reg(0x44,1)
        reg(0x70,15)
        frame=bytes.fromhex("ffffffffffff0200000000010806")+bytes(46)
        m.ram[0x7000:0x7000+HDR+len(frame)]=bytes(HDR)+frame
        m.ram[0x4000:0x4010]=struct.pack("<QIHH",0x6000,1500,2,0)
        m.ram[0x5000:0x5010]=struct.pack("<QIHH",0x7000,HDR+len(frame),0,0)
        for a in (0x4100,0x5100):m.ram[a+2:a+4]=b"\1\0"
        reg(0x50,0);reg(0x50,1)
        self.assertEqual(m.ram[0x6000+HDR:0x6000+HDR+len(frame)],frame)
        self.assertEqual((m.net.tx_count,m.net.rx_count,reg(0x60)),(1,1,1));reg(0x64,1);self.assertEqual(reg(0x60),0)
        m.ram[0x5000:0x5010]=struct.pack("<QIHH",0x7000,HDR+len(frame),1,0)
        m.ram[0x5102:0x5104]=b"\2\0"
        with self.assertRaises(Trap):m.net.reg(0x50,1)
    def test_net_rv(self):self.net(RiscV)
    def test_net_arm(self):self.net(Arm64)
    def test_accelerators(self):
        f=Fabric(4096,{"host":(Window(0,4096,True,True),),"gpu":(Window(0,128,True,True),),"npu":(Window(64,64),Window(128,64,False,True))})
        f.write("host",0,words(1,2,3,4))
        source=""".version 6.0
.target sm_50
.address_size 64
.visible .entry twice() {
.reg .u32 %r<3>;
.reg .u64 %rd<2>;
mov.u32 %r0, %tid.x;
mul.wide.u32 %rd0, %r0, 4;
ld.global.u32 %r1, [%rd0];
mul.lo.u32 %r2, %r1, 2;
add.u64 %rd1, %rd0, 64;
st.global.u32 [%rd1], %r2;
ret;
}"""
        self.assertEqual(ptx(source,f,4)["stores"],4)
        self.assertEqual(f.read("host",64,16),words(2,4,6,8))
        command=words(0x0130,0x00010131,0x4030,0,0x4031,0,0x4032,16,0x0010,0x0011,0xffff0000)
        self.assertEqual(ethos(command,f,{0:(64,64),1:(128,64)})["dma_commands"],1)
        self.assertEqual(f.read("host",128,16),words(2,4,6,8))
        with self.assertRaises(Trap):ethos(command,f,{0:(64,8),1:(128,64)})
        with self.assertRaises(Trap):ptx(source.replace("64;","1024;"),f,4)
    def test_arm_irq(self):
        from universal.gicv2 import DIST,CPU,SPI
        m=Arm64();m.sys["vbar"]=0x8000
        def store(addr,val):
            m.x[1]=addr;m.x[2]=val;m.ram[m.pc:m.pc+4]=words(0xb9000022);m.step()
            self.assertFalse(m.exceptions)
        store(DIST,1);store(DIST+0x104,1<<16);store(CPU,1);store(CPU+4,255)
        m.net.irq=1
        m.ram[m.pc:m.pc+4]=words(0xd50342ff);m.step();resume=m.pc
        m.step();self.assertEqual(m.pc,0x8280);self.assertEqual(m.irq_trace,[(1,resume)])
        m.x[1]=CPU;m.ram[m.pc:m.pc+4]=words(0xb9400c23);m.step();self.assertEqual(m.x[3],SPI)
        m.x[1]=BASE;m.x[2]=1;m.ram[m.pc:m.pc+4]=words(0xb9000000|(0x64//4<<10)|(1<<5)|2);m.step()
        m.x[1]=CPU;m.x[2]=SPI;m.ram[m.pc:m.pc+4]=words(0xb9001022);m.step()
        m.ram[m.pc:m.pc+4]=words(0xd69f03e0);m.step()
        self.assertEqual(m.pc,resume);self.assertFalse(m.gic.pending());self.assertFalse(m.irq_mask)
    def test_batch_equivalence(self):
        from x86_pm_reference import Machine as X
        from x86_boot_reference import Segment
        image=bytes(510)+b"\x55\xaa"
        def make():
            m=X(image);m.cpl=3;m.segments[1]=Segment(0,0xffffffff,True,True);m.ip=0x1000;m.regs[1]=10;m.carry=True;m.ram[0x1000:0x1007]=bytes.fromhex("490f85f9ffffff");return m
        a,b=make(),make()
        self.assertTrue(a.batch_dec_jnz(20))
        for _ in range(20):b.step()
        self.assertEqual((a.regs,a.ip,a.steps,a.zero,a.carry),(b.regs,b.ip,b.steps,b.zero,b.carry))
    def test_timer(self):
        t=Timer()
        for port,val in ((0x20,0x11),(0x21,32),(0x21,4),(0x21,1),(0x21,254),(0x43,0x34),(0x40,2),(0x40,0)):t.write(port,val,0)
        t.update(127);self.assertFalse(t.ready());t.update(128);self.assertTrue(t.ready());self.assertEqual(t.accept(),32);t.update(256);self.assertFalse(t.ready());t.write(0x20,32,256);self.assertTrue(t.ready())
if __name__=="__main__":unittest.main()

"""Small independent-engine regression tests, never presented as Linux boots."""
import struct,unittest
from pathlib import Path
from universal.native_boot import prepare,run,image_info,serial_marker_count
from universal.rv64_linux import Machine as RV,SBI_TIME,SATP
from universal.a64_linux import Machine as ARM
from universal.linux_memory import RAM
from universal.rv32 import Trap
from tools.native_pid1 import build
from tools.make_initramfs import build as archive

class Native(unittest.TestCase):
    def test_cache_cpu_and_dma_invalidation(self):
        m=RV(ram_base=0,ram_size=0x8000)
        m.csrs[SATP]=8<<60|1
        # L2->L1->L0, mapping VA 0x4000 to physical 0x5000.
        m.mem.access(0x1000,8,2<<10|1)
        m.mem.access(0x2000,8,3<<10|1)
        pte=0x3000+4*8
        m.mem.access(pte,8,5<<10|0xc7)
        m.mem.access(0x5000,8,11);m.mem.access(0x6000,8,22)
        self.assertEqual(m.memory(0x4000,8),11)
        self.assertTrue(m.mem.cache.entries)
        m.mem.access(pte,8,6<<10|0xc7)
        self.assertEqual(m.memory(0x4000,8),22)
        m.reservation=(pte,8)
        m.net.write(pte,(5<<10|0xc7).to_bytes(8,"little"))
        self.assertIsNone(m.reservation)
        self.assertEqual(m.memory(0x4000,8),11)
        m.mem.cache.enabled=False
        self.assertEqual(m.memory(0x4000,8),11)
    def test_rv_unaligned_scalar_and_atomic(self):
        from universal.rv64 import Fault
        m=RV(ram_base=0,ram_size=8192)
        for a in (1,4093):
            m.memory(a,8,0x123456789abcdef0)
            self.assertEqual(m.memory(a,8),0x123456789abcdef0)
        with self.assertRaises(Fault):m.memory(0x10001001,4)
        m.regs[5]=3
        with self.assertRaises(Fault):m.atomic(2<<27|5<<15|3<<12|6<<7|0x2f)
    def test_arm_debug_registers_explicitly_disabled(self):
        m=ARM(ram_base=0,ram_size=4096)
        m.syswrite("dbgbvr0",0x100)
        self.assertEqual(m.sysread("dbgbvr0"),0x100)
        m.syswrite("dbgbcr0",0)
        with self.assertRaises(Trap):m.syswrite("dbgbcr0",1)
    def test_virtio_config(self):
        m=RV(ram_base=0,ram_size=8192,disk=bytes(1024))
        self.assertEqual(m.memory(0x10001100,4),0x12005452)
        self.assertEqual(m.memory(0x10001104,2),0x5634)
        self.assertEqual(m.memory(0x10002100,4),2)
        self.assertEqual(m.memory(0x10002104,4),0)
    def test_marker_duplicate_console_not_multiple_events(self):
        mark=b"PID1 nonce"
        self.assertEqual(serial_marker_count(b"[    1.123456] PID1 nonce\r\n[    1.123456] PID1 nonce\r\n",mark),1)
        self.assertEqual(serial_marker_count(b"PID1 nonce\nPID1 nonce\n",mark),2)
        self.assertEqual(serial_marker_count(b"[ 1.123] PID1 nonce\n[ 1.124] PID1 nonce\n",mark),2)
    def test_ram_bounds(self):
        r=RAM(0x80000000,4096)
        r.access(0x80000000,8,0x1234);self.assertEqual(r.access(0x80000000,8),0x1234)
        for a in (0,0x80001000,0x7fffffff):
            with self.assertRaises(Trap):r.access(a,1)
    def test_image_headers_entry_and_fdt(self):
        for arch,magic,machine in (("riscv64",b"RSC\x05",243),("aarch64",b"ARM\x64",183)):
            with self.subTest(arch=arch):
                kernel=bytearray(64);struct.pack_into("<QQQ",kernel,8,0,4096,0);kernel[56:60]=magic
                elf=build(arch,"a"*32)
                self.assertEqual(struct.unpack_from("<H",elf,18)[0],machine)
                cpio=archive(elf,machine)
                m,layout,dtb=prepare(arch,bytes(kernel),cpio,ram_size=8<<20,budget=1)
                self.assertEqual(m.pc,layout["entry"])
                self.assertEqual(struct.unpack_from(">II",dtb),(0xd00dfeed,len(dtb)))
                self.assertIn(b"earlycon=",dtb);self.assertIn(b"Tayf native prototype",dtb)
                self.assertEqual(m.mem.access(layout["dtb_address"],4),0xedfe0dd0)
                with self.assertRaises(ValueError):image_info(arch,b"\0"*64)
    def test_rv_cross_word_compressed(self):
        m=RV(ram_base=0,ram_size=8192,budget=3);m.pc=4094
        # C.ADDI x5,1 then regular ADDI x6,x5,4.
        m.mem.load(4094,struct.pack("<HI",0x0285,0x00428313));m.step();m.step()
        self.assertEqual((m.pc,m.regs[5],m.regs[6]),(4100,1,5))
    def test_rv_sbi_timer(self):
        m=RV(ram_base=0,ram_size=4096,budget=3);m.mem.load(0,struct.pack("<I",0x73))
        m.regs[10]=17;m.regs[17]=SBI_TIME;m.step()
        self.assertEqual((m.mtimecmp,m.regs[10],m.regs[11]),(17,0,0))
    def test_rv_legacy_sbi_console(self):
        m=RV(ram_base=0,ram_size=4096,budget=3);m.mem.load(0,struct.pack("<I",0x73))
        m.regs[10]=ord("T");m.regs[11]=0xaabb;m.regs[17]=1;m.step()
        self.assertEqual(bytes(m.uart.output),b"T");self.assertEqual(m.regs[11],0xaabb)
    def test_high_dma(self):
        from universal.virtio_block import Block
        from universal.virtio_net import Net
        base=0x80000000
        for d in (Net(bytearray(8192),ram_base=base),Block(bytearray(8192),bytes(512),ram_base=base)):
            d.write(base+4096,b"hello")
            self.assertEqual(d.read(base+4096,5),b"hello")
            self.assertEqual(d.ram[4096:4101],b"hello")
            with self.assertRaises(Trap):d.read(4096,5)
    def test_arm_gic_claim(self):
        from universal.gic_linux import GIC
        from universal.gicv2 import DIST,CPU
        g=GIC({48:lambda:True})
        g.reg(DIST,4,1);g.reg(DIST+0x104,4,1<<16)
        self.assertEqual(g.reg(CPU+0xfc,4),0x0202043b)
        for o in range(0xd0,0xe0,4):
            g.reg(CPU+o,4,0);self.assertEqual(g.reg(CPU+o,4),0)
        g.reg(CPU,4,1);g.reg(CPU+4,4,255)
        self.assertTrue(g.pending());self.assertEqual(g.reg(CPU+0xc,4),48)
        self.assertFalse(g.pending());g.reg(CPU+0x10,4,48);self.assertTrue(g.pending())
    def test_rv_sv39_accessed_dirty(self):
        m=RV(ram_base=0,ram_size=0x4000,budget=3)
        # 1 GiB identity mapping, supervisor read/write/execute.
        m.mem.access(0x1000,8,0xf);m.csrs[SATP]=8<<60|1
        m.memory(0x2000,4,77)
        self.assertEqual(m.memory(0x2000,4),77);self.assertEqual(m.mem.access(0x1000,8),0xcf)
    def test_arm_exclusive_and_flags(self):
        m=ARM(ram_base=0,ram_size=8192,budget=8);m.pc=0x1000;m.x[5]=0x1800;m.x[8]=42
        m.mem.load(0x1000,struct.pack("<III",0xc85f7ca7,0xc8097ca8,0xf100051f))
        m.mem.access(0x1800,8,9)
        for _ in range(3):m.step()
        self.assertEqual((m.x[7],m.x[9],m.mem.access(0x1800,8)),(9,0,42))
        self.assertEqual(m.nzcv,0b0010)
    def test_arm_paired_exclusive(self):
        m=ARM(ram_base=0,ram_size=8192,budget=5);m.pc=0x1000;m.x[4]=0x1800;m.x[1]=22;m.x[2]=11
        m.mem.load(0x1000,struct.pack("<II",0xc87f1487,0xc8298482))
        m.mem.access(0x1800,8,7);m.mem.access(0x1808,8,5)
        m.step();m.step()
        self.assertEqual((m.x[7],m.x[5],m.x[9],m.mem.access(0x1800,8),m.mem.access(0x1808,8)),(7,5,0,11,22))
    def test_arm_high_ttbr1(self):
        m=ARM(ram_base=0,ram_size=0x5000,budget=1)
        m.sys.update(tcr=(16<<16)|(2<<30)|16,ttbr1=0x1000,sctlr=1)
        va=0xffff800000002000
        m.mem.access(0x1000+((va>>39)&511)*8,8,0x2003)
        m.mem.access(0x2000,8,0x401) # valid AF 1GiB block
        self.assertEqual(m.translate(va),0x2000)
    def test_panic_not_counted_as_progress(self):
        m=ARM(ram_base=0,ram_size=4096,budget=5000)
        m.mem.load(0,struct.pack("<I",0x14000000));m.steps=4095
        m.uart.output.extend(b"Kernel panic - not syncing: regression fixture")
        r=run(m,"aarch64",require_marker=b"marker")
        self.assertEqual((r["status"],r["reason"],r["steps"]),("failed","Linux kernel panic observed",4096))
    def test_native_dual_marker_acceptance_through_runner(self):
        # Synthetic stopped machine, not a Linux boot. PID1 remains an
        # independent observation even when the final device gate fails.
        from unittest.mock import patch
        m=ARM(ram_base=0,ram_size=4096,budget=1)
        m.stopped=True;m.stop_reason="psci-system-off"
        m.uart.output.extend(b"Linux version witness\nRun /init as init process\nPID1\nDEVICE\nreboot: Power down\n")
        resume={"recent_pc":[],"user_steps":1,"last_serial_size":0}
        args={"require_marker":b"DEVICE","pid1_marker":b"PID1","resume":resume}
        r=run(m,"aarch64",**args)
        self.assertEqual((r["status"],r["pid1_status"],r["marker_count"],r["pid1_marker_count"]),("pass","pass",1,1))
        m.uart.output.extend(b"TAYF_NATIVE_FAIL\n")
        r=run(m,"aarch64",**args)
        self.assertEqual((r["status"],r["pid1_status"]),("failed","pass"))
        with patch("tools.linux_burhan.ROOT",Path("/nonexistent-tayf-test-root")):
            with self.assertRaises(ValueError):run(m,"aarch64",**args)

    def test_serial_spoof_not_boot(self):
        m=ARM(ram_base=0,ram_size=4096,budget=1)
        m.uart.output.extend(b"Linux version fake\nRun /init as init process\nmarker\n")
        m.stopped=True;m.stop_reason="psci-system-off"
        self.assertEqual(run(m,"aarch64",require_marker=b"marker")["status"],"failed")

if __name__=="__main__":unittest.main()

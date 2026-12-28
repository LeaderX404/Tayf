"""Reference formulas for the A64 hot paths, including edge cases."""
import random
import unittest

from universal.a64_linux import Machine
from universal.gic_linux import GIC
from universal.rv32 import Trap, sx


class HotPaths(unittest.TestCase):
    def test_shifts_all_widths_amounts_and_signs(self):
        m = Machine(ram_size=4096)
        rng = random.Random(0x54415946)
        for width in (32, 64):
            mask = (1 << width) - 1
            for value in (0, 1, -1, 1 << (width-1), mask, *[rng.getrandbits(64) for _ in range(20)]):
                v = value & mask
                for n in range(width):
                    expected = ((v << n) & mask, v >> n,
                                (sx(v, width) >> n) & mask,
                                ((v >> n) | (v << (width-n))) & mask)
                    for k in range(4):
                        self.assertEqual(m.shift(value, k, n, width), expected[k])
            for n in (-1, width):
                with self.assertRaises(Trap):
                    m.shift(1, 0, n, width)

    def test_gic_priority_mask_ties_and_active_randomized(self):
        rng = random.Random(0x474943)
        for _ in range(2000):
            asserted = {n for n in range(64) if rng.randrange(4) == 0}
            g = GIC({n: lambda n=n: n in asserted for n in range(64)})
            g.enabled = rng.getrandbits(64)
            g.software = rng.getrandbits(64)
            g.active = {n for n in range(64) if rng.randrange(8) == 0}
            g.priorities = [rng.randrange(16) * 16 for _ in range(64)]
            g.dist, g.cpu = rng.randrange(2), rng.randrange(2)
            g.pmr = rng.randrange(256)
            pending = (g.software | sum(1 << n for n in asserted)) & ~sum(1 << n for n in g.active)
            self.assertEqual(g.bits(), pending)
            ceiling = min(g.pmr, min((g.priorities[n] for n in g.active), default=256))
            candidates = [n for n in range(64) if (pending & g.enabled) >> n & 1 and g.priorities[n] < ceiling]
            expected = min(candidates, key=lambda n: (g.priorities[n], n), default=1023) if g.dist and g.cpu else 1023
            self.assertEqual(g.candidate(), expected)
            self.assertEqual(g.pending(), expected != 1023)

    def test_a64_pauth_absent_hints_and_single_cpu_events(self):
        # The advertised ID_AA64ISAR registers do not include PAuth.
        m = Machine(ram_size=4096)
        words = (0xd503211f,0xd503215f,0xd503219f,0xd50321df,0xd503231f,
                 0xd503233f,0xd503235f,0xd503237f,0xd503239f,0xd50323bf,
                 0xd50323df,0xd50323ff,0xd50320ff,0xd503209f,0xd50320bf,0xd503229f)
        import struct
        m.mem.load(m.mem.base,struct.pack("<16I",*words))
        m.x=list(range(31));m.sp=0x4200;m.nzcv=10
        regs=m.x.copy()
        for _ in words:m.step()
        self.assertEqual((m.x,m.sp,m.nzcv,m.steps,m.pc),(regs,0x4200,10,len(words),m.mem.base+4*len(words)))
        m.pc=m.mem.base;m.sys["id_aa64isar1"]=1<<4
        with self.assertRaises(Trap):m.step()

    def test_checkpoint_debug_preserves_64bit_pc_and_relative_budget(self):
        from integrations.live import CheckpointSession
        import struct
        start=0xffff800080000000
        m=Machine(ram_base=start,ram_size=4096,budget=70_000_064)
        m.mem.load(start,struct.pack("<I",0xd503201f)*65)
        m.pc=start;m.steps=70_000_000;m.uart.output.extend(b"a"*300)
        s=CheckpointSession(m,"aarch64")
        self.assertEqual(s.state()["pc"],hex(start))
        self.assertEqual(len(s.state()["serial_hex"]),512)
        for _ in range(64):s.step()
        self.assertEqual(s.state()["steps"],70_000_064)
        self.assertEqual(s.state()["pc"],hex(start+256))
        self.assertEqual(len(s.data["events"]),65)
        with self.assertRaises(ValueError):s.step()
        with self.assertRaises(ValueError):s.finish()

    def test_native_guest_direct_open_flags_are_linux_arch_specific(self):
        from tools.native_guest import direct_open_flags
        self.assertEqual(direct_open_flags("aarch64"),0x10002)
        self.assertEqual(direct_open_flags("riscv64"),0x4002)
        with self.assertRaises(ValueError):direct_open_flags("unknown")

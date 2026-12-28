import unittest
from universal.rv32 import Trap, decode
from rv32_reference import Machine as RV
from universal.a64 import Machine as ARM
from rv32_fixtures import elf, r, li, EXIT, i

def words(*values):
    return b"".join(x.to_bytes(4, "little") for x in values)


class MExtension(unittest.TestCase):
    def test_eight_instructions_and_edges(self):
        # Spec v2.0 vectors; eight columns ordered by funct3.
        vectors = [
            (0, 0, (0, 0, 0, 0, -1, -1, 0, 0)),
            (-7, 3, (-21, -1, -1, 2, -2, 1431655763, -1, 0)),
            (-2147483648, -1, (-2147483648, 0, -2147483648, 2147483647, -2147483648, 0, 0, -2147483648)),
            (-1, 0, (0, 0, 0, 0, -1, -1, -1, -1)),
            (-1, -1, (1, 0, -1, -2, 1, 1, 0, 0)),
            (7, -3, (-21, -1, 6, 6, -2, 0, 1, 7)),
        ]
        mask = 0xFFFFFFFF
        for a, b, values in vectors:
            for f3, result in enumerate(values):
                regs = [0]*32
                regs[5], regs[6] = a & mask, b & mask
                with self.subTest(a=a,b=b,f3=f3):
                    effect = decode(r(7,5,6,f3,1),0,regs,None,enable_m=True)
                    self.assertEqual(effect.value,result & mask)

    def test_actual_elf_profile(self):
        blob = elf((*li(5, 7), *li(6, 9), r(7,5,6,0,1), i(10,7,0), i(17,0,93), 0x73))
        self.assertEqual(RV(blob,enable_m=True).run(),(63,b"",b""))
        with self.assertRaises(Trap):
            RV(blob).run()


class A64Extension(unittest.TestCase):
    def test_bl_ret(self):
        m=ARM(words(0x94000003,0xD2800081,0x14000003,0xD28000E0,0xD65F03C0,0x14000000))
        for _ in range(5):
            m.step()
        self.assertEqual((m.x[0],m.x[1],m.x[30],m.pc),(7,4,m.base+4,m.base+20))

    def test_cbz_cbnz_width(self):
        # x0=1<<32, CBZ W0 taken, then CBNZ X0 taken.
        m=ARM(words(0xD2C00020,0x34000040,0,0xB5000040,0,0x14000000))
        for _ in range(3):
            m.step()
        self.assertEqual(m.pc,m.base+20)

    def test_shifted_add_sub(self):
        # x0=7, x1=3, add x2,x0,x1,lsl #2; sub x3,x2,x1,lsr #1.
        m=ARM(words(0xD28000E0,0xD2800061,0x8B010802,0xCB410443))
        for _ in range(4):
            m.step()
        self.assertEqual(m.x[2:4],[19,18])

    def test_invalid_shift_and_alignment(self):
        with self.assertRaises(Trap):
            ARM(words(0x0B018000)).step()
        m=ARM(words(0xD61F0000))
        m.x[0]=3
        with self.assertRaises(Trap):
            m.step()

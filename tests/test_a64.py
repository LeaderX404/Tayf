import re
from pathlib import Path
import unittest

from universal.a64 import Machine, ByteStore, smoke, Trap


def code(*words):
    return b"".join(w.to_bytes(4, "little") for w in words)


class A64Tests(unittest.TestCase):
    def test_existing_native_kvm_guest_bytes(self):
        # Consume the existing fixture, not a separately authored copy.
        src = (Path(__file__).resolve().parents[1] / "src/guest.h").read_text()
        body = re.search(r"tayf_guest\[\]\s*=\s*\{([^}]+)\}", src)[1]
        fixture = bytes(int(x,16) for x in re.findall(r"0x([0-9a-f]{2})",body))
        self.assertEqual(smoke(fixture), ByteStore(0x10000000,0x54))
        m=Machine(fixture)
        self.assertEqual(m.until_store(),ByteStore(0x10000000,0x54))
        self.assertEqual(m.steps,3)

    def test_move_wide_and_zero_register(self):
        m=Machine(code(0xD2800020,0xF2A00040,0x52800060,0xD280009F,0x92800001))
        m.step()
        m.step()
        self.assertEqual(m.x[0],0x20001)
        for _ in range(3):
            m.step()
        self.assertEqual(m.x[0],3)
        self.assertEqual(m.x[1],(1<<64)-1)
        self.assertEqual(m.reg(31),0)

    def test_add_sub_and_stack_pointer(self):
        # movz x0,#4; add x1,x0,#3; sub x2,x1,#1; add sp,x2,#8
        m=Machine(code(0xD2800080,0x91000C01,0xD1000422,0x9100205F))
        for _ in range(4):
            m.step()
        self.assertEqual(m.x[:3],[4,7,6])
        self.assertEqual(m.sp,14)

    def test_branch_and_budget(self):
        m=Machine(code(0x14000002,0,0x14000000))
        m.step()
        self.assertEqual(m.pc,m.base+8)
        with self.assertRaisesRegex(Trap,"budget"):
            m.until_store(4)

    def test_store_uses_offset_and_low_byte(self):
        m=Machine(code(0xD2800080,0xD2802461,0x39000401))
        self.assertEqual(m.until_store(),ByteStore(5,0x23))

    def test_unknown_and_invalid_wide_shift_do_not_advance(self):
        for word in (0,0x52C00000):
            m=Machine(code(word))
            with self.assertRaises(Trap):
                m.step()
            self.assertEqual((m.pc,m.steps),(m.base,0))

    def test_wrong_marker_rejected(self):
        with self.assertRaisesRegex(Trap,"marker"):
            smoke(code(0x39000000))


if __name__=="__main__":
    unittest.main()

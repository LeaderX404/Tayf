import unittest
from x86_boot_reference import Machine, BOOT, UART, Trap


def image(code):
    return code + bytes(510 - len(code)) + b"\x55\xaa"


class BootTests(unittest.TestCase):
    def test_executed_serial_and_halt(self):
        # CLI; MOV DX,3f8; MOV AL,'A'; OUT DX,AL; HLT.
        for c in (65, 90):
            m = Machine(image(bytes((0xFA,0xBA,0xF8,0x03,0xB0,c,0xEE,0xF4))))
            self.assertEqual(m.run(), bytes((c,)))
            self.assertEqual(m.steps, 5)
            self.assertFalse(m.report()["protected_mode"])

    def test_bad_signature_and_unknown_opcode(self):
        with self.assertRaises(Trap):
            Machine(bytes(512))
        with self.assertRaises(Trap):
            Machine(image(b"\xff")).run()

    def test_budget_and_halt(self):
        with self.assertRaisesRegex(Trap,"budget"):
            Machine(image(b"\xeb\xfe")).run(10)
        with self.assertRaisesRegex(Trap,"interruptible"):
            Machine(image(b"\xf4")).run()

    def test_gdt_bounds_and_access(self):
        m = Machine(image(b"\xfa\xf4"))
        m.gdtr = (BOOT,7)
        with self.assertRaises(Trap):
            m.descriptor(8,True)
        m.gdtr = (BOOT,15)
        with self.assertRaises(Trap):
            m.descriptor(8,True)

    def test_uart_dlab(self):
        u = UART()
        u.write(0x3FB,128)
        u.write(0x3F8,42)
        u.write(0x3F9,7)
        self.assertEqual(u.divisor,b"\x2a\x07")
        self.assertEqual(u.output,b"")
        u.write(0x3FB,3)
        u.write(0x3F8,65)
        self.assertEqual(u.output,b"A")
        self.assertEqual(u.read(0x3FD),0x60)
        with self.assertRaises(Trap):
            u.write(0x80,0)

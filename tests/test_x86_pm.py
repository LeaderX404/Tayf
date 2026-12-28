import unittest
from universal.x86_pm import Machine, PageFault, PG, PE, WP, Trap
from universal.x86_boot import BOOT

def image(code):
    return code+bytes(510-len(code))+b"\x55\xaa"

class PagingTests(unittest.TestCase):
    def setUp(self):
        self.m=Machine(image(b"\xfa\xf4"))
        self.m.cr0=PG|WP|PE|0x10
        self.m.cr3=0x10000
        self.m.phys_write(0x10004,4,0x11007)
        self.m.phys_write(0x11000,4,0x12005)  # user RO
        self.m.phys_write(0x11004,4,0x13007)  # user RW
        self.m.phys_write(0x11008,4,0x14003)  # supervisor RW
        self.m.cpl=3

    def fault(self,addr,write,error):
        with self.assertRaises(PageFault) as ctx:
            self.m.translate(addr,write=write)
        self.assertEqual((ctx.exception.address,ctx.exception.error),(addr,error))

    def test_user_access_permissions(self):
        self.assertEqual(self.m.translate(0x40000a),0x1200a)
        self.fault(0x400000,True,7)
        self.fault(0x402000,False,5)
        self.fault(0x403000,False,4)
        self.fault(0x403000,True,6)

    def test_ad_bits_and_write(self):
        self.m.mem_write(0x401000,4,123)
        self.assertEqual(self.m.read(0x13000,4),123)
        self.assertEqual(self.m.read(0x10004,4)&32,32)
        self.assertEqual(self.m.read(0x11004,4)&96,96)
        self.assertEqual(self.m.user_writes[0],(0x10000,0x401000,0x13000,4,123))

    def test_wp(self):
        self.m.cpl=0
        self.fault(0x400000,True,3)
        self.m.cr0 &= ~WP
        self.assertEqual(self.m.translate(0x400000,write=True),0x12000)

    def test_cross_page_write_does_not_partially_store(self):
        self.m.phys_write(0x11004,4,0x13007)
        with self.assertRaises(PageFault):
            self.m.mem_write(0x401FFF,2,0xABCD)
        self.assertEqual(self.m.read(0x13FFF,1),0)

    def test_real_boot_k0_stub(self):
        m=Machine(image(b"\xfa\xba\xf8\x03\xb0\x41\xee\xf4"))
        self.assertEqual(m.run(),b"A")

    def test_no_user_port_or_cr(self):
        for code in (b"\xee",b"\x0f\x22\xd8"):
            m=Machine(image(code))
            m.cpl=3
            with self.assertRaises(Trap):
                m.step()

    def test_edd_reads_guest_requested_sector(self):
        raw=bytearray(image(b"\xfa\xf4")+bytes(range(256))*2)
        m=Machine(bytes(raw))
        m.regs[0]=0x4200
        m.regs[6]=0x700
        m.ram[0x700:0x710]=bytes.fromhex("10000100008000000100000000000000")
        m.bios_edd()
        self.assertFalse(m.carry)
        self.assertEqual(m.ram[0x8000:0x8200],raw[512:])
        self.assertEqual(m.disk_reads,[(1,1,0x8000)])

    def test_bad_edd(self):
        m=Machine(image(b"\xfa\xf4"))
        m.regs[0]=0x4200
        m.regs[6]=0x700
        m.ram[0x700:0x710]=bytes.fromhex("10001000008000000100000000000000")
        m.bios_edd()
        self.assertTrue(m.carry)
        self.assertFalse(m.disk_reads)

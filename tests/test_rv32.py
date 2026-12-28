import struct
import unittest

from universal.rv32 import Trap, decode, MASK, MAX_MAPPED
from rv32_reference import Machine
from universal.rv32_demo import world
from universal.rv32_model import node
from universal.core import World
from rv32_fixtures import CODE, DATA, EXIT, b, elf, i, j, li, r, s, u, alu_vectors


class RV32Tests(unittest.TestCase):
    def test_real_instruction_stream_and_x0(self):
        m = Machine(elf((i(0, 0, 7), i(5, 0, -1), i(5, 5, 1), *EXIT)))
        self.assertEqual(m.run(), (0, b"", b""))
        self.assertEqual((m.regs[0], m.regs[5]), (0, 0))

    def test_alu_register_families(self):
        regs = [0] * 32
        regs[5], regs[6] = 0x80000001, 1
        for f3, high, expected in ((0,0,0x80000002), (0,32,0x80000000),
                (1,0,2),(2,0,1),(3,0,0),(4,0,0x80000000),
                (5,0,0x40000000),(5,32,0xC0000000),(6,0,0x80000001),(7,0,1)):
            with self.subTest(f3=f3, high=high):
                self.assertEqual(decode(r(7,5,6,f3,high),0,regs,None).value,expected)

    def test_alu_immediates(self):
        regs = [0] * 32
        regs[5] = 0x80000001
        cases = [(0, -1, 0x80000000), (1, 1, 2), (2, 0, 1),
                 (3, -1, 1), (4, -1, 0x7FFFFFFE), (5, 1, 0x40000000),
                 (5, 0x401, 0xC0000000), (6, 2, 0x80000003), (7, 1, 1)]
        for f3, imm, expected in cases:
            self.assertEqual(decode(i(7,5,imm,f3),0,regs,None).value,expected)

    def test_branch_conditions_taken_and_not(self):
        for f3, a, b_, taken in ((0,7,7,True),(1,7,8,True),(4,MASK,0,True),
                                  (5,0,MASK,True),(6,0,MASK,True),(7,MASK,0,True),
                                  (0,7,8,False),(1,7,7,False),(4,0,MASK,False),
                                  (5,MASK,0,False),(6,MASK,0,False),(7,0,MASK,False)):
            regs = [0] * 32
            regs[5], regs[6] = a,b_
            self.assertEqual(decode(b(5,6,-8,f3),16,regs,None).pc,8 if taken else 20)

    def test_control_flow_and_upper_immediates(self):
        # JAL skips one instruction, JALR uses old rs1 even when rd=rs1.
        words = (u(6,0x12345000),u(7,0x1000,0x17), j(1,8), i(5,0,99),
                 i(5,0,7), *li(9,CODE+36), i(9,9,1,0,0x67), i(5,0,99), *EXIT)
        m = Machine(elf(words))
        m.run()
        self.assertEqual((m.regs[5],m.regs[6],m.regs[7],m.regs[1],m.regs[9]),
                         (7,0x12345000,CODE+4+0x1000,CODE+12,CODE+32))

    def test_load_store_signed_unsigned_and_bss(self):
        words=(u(5,DATA),i(6,5,0,0,3),i(7,5,0,4,3),i(8,5,0,1,3),
               i(9,5,0,5,3),i(14,5,4,2,3),i(15,5,0,2,3),
               s(5,7,4,0),s(5,8,6,1),s(5,9,8,2),*EXIT)
        m=Machine(elf(words,b"\xff\x80\x00\x01"))
        m.run()
        self.assertEqual([m.regs[n] for n in (6,7,8,9,14,15)],
                         [MASK,255,0xFFFF80FF,0x80FF,0,0x010080FF])
        self.assertEqual(m.memory.read(DATA+4,8),b"\xff\0\xff\x80\xff\x80\0\0")

    def test_ecall_read_write_and_exit(self):
        words=(i(10,0,0),u(11,DATA),i(12,0,3),i(17,0,63),0x73,
               i(10,0,1),i(12,0,2),i(17,0,64),0x73,i(10,0,5),i(17,0,94),0x73)
        m=Machine(elf(words),b"AB")
        self.assertEqual(m.run(),(5,b"AB",b""))

    def test_traps_and_atomicity(self):
        for word in (0x00100073, 0, r(3,0,0,0,1), 0x0000100F, j(1,2), b(0,0,2,0),
                     i(3,0,1,2,3),s(0,0,1,2), i(3,0,0,2,3), 0x73):
            m=Machine(elf((word,*EXIT)))
            with self.assertRaises(Trap):
                m.step()
            self.assertEqual((m.pc,m.steps,m.regs[1]),(CODE,0,0))
        m=Machine(elf((b(0,0,2,1),0x0FF0000F,*EXIT)))
        m.run()  # untaken misaligned branch and FENCE

    def test_elf_loader_rejects_bad_headers_and_memory(self):
        original=elf(EXIT)
        for off, data in ((18,b"\x3e\0"),(36,b"\x01"),(24,struct.pack("<I",DATA)),
                          (52,struct.pack("<I",3)),(52+32+20,struct.pack("<I",MAX_MAPPED))):
            broken=bytearray(original)
            broken[off:off+len(data)]=data
            with self.assertRaises(Trap):
                Machine(bytes(broken))
        with self.assertRaises(Trap):
            Machine(original[:70])

    def test_budget_and_write_permissions(self):
        m=Machine(elf((j(0,0),)))
        with self.assertRaisesRegex(Trap,"budget"):
            m.run(10)
        self.assertEqual(m.steps,10)
        m=Machine(elf((u(5,CODE),s(5,0,0),*EXIT)))
        m.step()
        with self.assertRaises(Trap):
            m.step()
        self.assertEqual(m.pc,CODE+4)

    def test_rv32_events_drive_npu(self):
        w=world()
        before=w.digest()
        fork=w.fork()
        fork.schedule(0,"rv32","step",())
        fork.run()
        self.assertEqual((fork.state("rv32")[11:13],fork.state("sink"),fork.tick,fork.processed),
                         ((4,7),(29,),3,4))
        self.assertEqual(w.digest(),before)

    def test_identical_program_models_can_coexist(self):
        program=(0x00400513,0x00350593)
        w=World((node("a",program),node("b",program)),())
        self.assertEqual(w.state("a"),w.state("b"))

    def test_generated_programs_run(self):
        for blob in alu_vectors():
            m=Machine(blob)
            status,out,err=m.run()
            self.assertEqual((status,len(out),err),(0,4,b""))


if __name__=="__main__":
    unittest.main()

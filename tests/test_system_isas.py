import unittest
from universal.rv64 import Machine as RV, MSTATUS, MIE, MTVEC, MEPC, MCAUSE, MTIMER
from universal.a64_system import Machine as ARM, Abort, TCR
from rv32_fixtures import i,r,u,s

def code(*words):
    return b"".join(w.to_bytes(4,"little") for w in words)

def csr(c,rs=0,rd=0,f=1):
    return c<<20|rs<<15|f<<12|rd<<7|0x73

class RV64Tests(unittest.TestCase):
    def test_xlen_w_load_store(self):
        m=RV(code(u(5,0x80000000),i(6,0,1),i(7,6,40,1),r(8,5,6,0,0),
                  i(9,5,-1,op=0x1B),i(10,0,0x100),s(10,7,0,3),i(11,10,0,3,op=3)))
        m.run(8)
        self.assertEqual(m.regs[5],0xFFFFFFFF80000000)
        self.assertEqual(m.regs[7],1<<40)
        self.assertEqual(m.regs[8],0xFFFFFFFF80000001)
        self.assertEqual(m.regs[9],0x7FFFFFFF)
        self.assertEqual(m.regs[11],1<<40)
        self.assertEqual(m.traps,[])

    def test_real_csr_trap_mret_words(self):
        m=RV(code(u(5,0x1000),i(5,5,0x100),csr(MTVEC,5),i(5,5,0x100),csr(MEPC,5),0x30200073))
        m.ram[0x1100:0x1114]=code(csr(MCAUSE,rd=6,f=2),csr(MEPC,rd=7,f=2),i(7,7,4),csr(MEPC,7),0x30200073)
        m.ram[0x1200:0x1208]=code(0x73,i(8,0,42))
        m.run(13)
        self.assertEqual((m.mode,m.regs[6],m.regs[8]),(0,8,42))
        self.assertEqual(m.traps,[(0,0x1200,8,0)])

    def test_timer_and_illegal_u_csr(self):
        m=RV(code(csr(MSTATUS,rd=5,f=2)))
        m.csrs[MTVEC]=0x1100
        m.mode=0
        m.step()
        self.assertEqual(m.csrs[MCAUSE],2)
        m.csrs[MIE]=MTIMER
        m.csrs[MSTATUS]=8
        m.mtimecmp=m.mtime
        m.step()
        self.assertEqual(m.csrs[MCAUSE],(1<<63)|7)

    def test_rv64_m_word_and_divzero(self):
        m=RV(code(r(3,1,2,0,1),r(4,1,2,4,1),r(5,1,2,6,1),r(6,1,2,5,1)))
        m.regs[1]=0xFFFFFFFFFFFFFFFF
        m.regs[2]=0
        m.run(4)
        self.assertEqual(m.regs[3:7],[0,0xFFFFFFFFFFFFFFFF,0xFFFFFFFFFFFFFFFF,0xFFFFFFFFFFFFFFFF])

class ARMTests(unittest.TestCase):
    @staticmethod
    def board():
        m=ARM()
        m.sys.update(ttbr0=0x3000,tcr=TCR,sctlr=1,vbar=0x2000)
        # L0,L1,L2, two L3 tables. Low identity (EL1), user code/data at 4MiB.
        for addr,val in ((0x3000,0x4003),(0x4000,0x5003),(0x5000,0x6003),(0x5010,0x7003),
                         (0x6008,0x1003|1024),(0x6010,0x2003|1024),
                         (0x7000,0x8003|1024|64|128),(0x7008,0x9003|1024|64|(1<<54)),
                         (0x7010,0xA003|1024)):
            m.physical(addr,8,val)
        return m

    def test_msr_mrs_and_eret_svc(self):
        m=self.board()
        m.sys["sctlr"]=0
        # MSR TCR_EL1,x0; MSR TTBR0_EL1,x1; MSR VBAR_EL1,x2;
        # MSR ELR_EL1,x3; MSR SCTLR_EL1,x4; ERET.
        main=code(0xD5182040,0xD5182001,0xD518C002,0xD5184023,0xD5181004,0xD69F03E0)
        m.ram[0x1000:0x1000+len(main)]=main
        m.ram[0x8000:0x8008]=code(0xD4000001,0xD2800548)
        m.ram[0x2400:0x2408]=code(0xD5385205,0xD69F03E0)
        m.x[:5]=[TCR,0x3000,0x2000,0x400000,1]
        m.run(10)
        self.assertEqual((m.el,m.x[8],m.x[5]>>26),(0,42,0x15))
        self.assertEqual(m.exceptions[0][:2],(0,0x400004))

    def test_user_readonly_xn_and_supervisor(self):
        m=self.board()
        m.el=0
        self.assertEqual(m.translate(0x400000,execute=True),0x8000)
        for va,kwargs in ((0x400000,{"write":True}),(0x401000,{"execute":True}),(0x402000,{})):
            with self.assertRaises(Abort) as ctx:
                m.translate(va,**kwargs)
            self.assertEqual(ctx.exception.status,15)

    def test_real_load_fault_to_el1(self):
        m=self.board()
        m.el=0
        m.pc=0x400000
        m.x[1]=0x402000
        m.ram[0x8000:0x8004]=code(0xF9400020)  # ldr x0,[x1]
        m.step()
        self.assertEqual((m.el,m.pc,m.sys["far"]),(1,0x2400,0x402000))
        self.assertEqual(m.sys["esr"]&0x3F,15)
        self.assertEqual(m.x[0],0)

    def test_access_flag(self):
        m=self.board()
        m.physical(0x7000,8,0x8003|64)
        with self.assertRaises(Abort) as ctx:
            m.translate(0x400000)
        self.assertEqual(ctx.exception.status,11)

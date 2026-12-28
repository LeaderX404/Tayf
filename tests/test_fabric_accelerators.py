import unittest
import struct
from universal.fabric import Fabric,Window,Trap
from universal.gpu_kernel import dispatch
from universal.npu_q1 import q1,iksir_fixture,dma_q1

class FabricTests(unittest.TestCase):
    def test_dma_permissions_and_atomic_rejection(self):
        f=Fabric(64,{"cpu":(Window(0,64,True,True),),"dma":(Window(0,8),Window(16,8,False,True))})
        f.write("cpu",0,b"abcdefgh")
        f.dma("dma",0,16,8)
        self.assertEqual(f.read("cpu",16,8),b"abcdefgh")
        before=f.snapshot()
        with self.assertRaises(Trap): f.dma("dma",0,20,8)
        self.assertEqual(f.snapshot(),before)

    def test_parallel_kernel_with_divergence_and_dedicated_output(self):
        f=Fabric(256,{"cpu":(Window(0,256,True,True),),"gpu":(Window(0,32),Window(64,32,False,True))})
        f.write("cpu",0,struct.pack("<8i",*range(8)))
        # First 4 work-items double their input; remaining ones copy.
        p=(("gid",0),("imm",1,4),("mul",2,0,1),("ld",3,2),("lt",4,0,1),
           ("jz",4,8),("imm",5,2),("mul",3,3,5),("imm",6,64),("add",2,2,6),
           ("st",2,3),("halt",))
        r=dispatch(f,"gpu",p,8,lanes=8)
        self.assertEqual(struct.unpack("<8i",f.read("cpu",64,32)),(0,2,4,6,4,5,6,7))
        self.assertGreater(r["divergent_issues"],0)
        with self.assertRaises(Trap): dispatch(f,"gpu",(("imm",0,0),("st",0,0),("halt",)),1)
        with self.assertRaises(Trap): dispatch(f,"gpu",(("jmp",0),),1,budget=3)

    def test_npu_q1_original_iksir_unit_fixture(self):
        r=q1(bytes([0b10100000]),(1.,-2.,3.,-4.,-1.,-2.,-3.,-4.),(.5,),1,8,8)
        self.assertEqual(r["output"],(10.0,))
        self.assertEqual(r["dots"],((8,),))

    def test_npu_dma_q1(self):
        w,x,s=iksir_fixture(3,64)
        f=Fabric(1024,{"cpu":(Window(0,1024,True,True),),"npu":(Window(0,512),Window(512,12,False,True))})
        f.write("cpu",0,w)
        f.write("cpu",64,struct.pack("<64f",*x))
        f.write("cpu",320,struct.pack("<6f",*s))
        out=dma_q1(f,"npu",0,64,320,512,3,64)
        want=tuple(tuple(sum(1 if ((row*19+col*7)%11>=5)==(x[col]>=0) else -1
                             for col in range(g*32,(g+1)*32)) for g in range(2)) for row in range(3))
        self.assertEqual(out["dots"],want)
        self.assertEqual(struct.unpack("<3f",f.read("cpu",512,12)),out["output"])
        with self.assertRaises(Trap): dma_q1(f,"npu",0,64,320,516,3,64)

    def test_q1_reject_malformed(self):
        for args in ((b"\xff",(1.,)*8,(-1.,),1,8,8),(b"\xff",(float("nan"),)*8,(1.,),1,8,8),
                     (b"\xff",(1.,)*9,(1.,),1,9,8)):
            with self.assertRaises(Trap): q1(*args)

    def test_real_rv64_gpu_arm64_shared_memory(self):
        from universal.fabric import Aperture
        from universal.rv64 import Machine as RV
        from universal.a64_system import Machine as ARM
        from rv32_fixtures import i,s,u
        def code(*words):
            return b"".join(w.to_bytes(4,"little") for w in words)
        f=Fabric(256,{"rv":(Window(0,16,True,True),Window(64,16)),
                      "gpu":(Window(0,16),Window(64,16,False,True)),
                      "arm":(Window(64,16),Window(128,16,False,True))})
        # Genuine RV64 LUI/ADDI/SW populate the GPU input aperture.
        rv=RV(code(u(5,0x10000000),i(6,0,7),s(5,6,0),i(6,0,9),s(5,6,4)),
              aperture=Aperture(f,"rv"))
        rv.run(5)
        self.assertFalse(rv.traps)
        p=(("gid",0),("imm",1,4),("mul",2,0,1),("ld",3,2),
           ("imm",4,2),("mul",3,3,4),("imm",5,64),("add",2,2,5),("st",2,3),("halt",))
        dispatch(f,"gpu",p,2,lanes=2)
        # Genuine A64 MOVZ/MOVK/LDR W/STR W read GPU results and store copies.
        arm=ARM(code(0xD2A20001,0xB9404020,0xB9008020,0xB9404422,0xB9008422),
                aperture=Aperture(f,"arm"))
        arm.run(5)
        self.assertEqual((arm.x[0],arm.x[2]),(14,18))
        self.assertEqual(f.read("rv",64,8),struct.pack("<2i",14,18))
        self.assertEqual(f.snapshot()[128:136],struct.pack("<2i",14,18))
        # CPU cannot overwrite GPU output via RV64 stores.
        rv.ram[rv.pc:rv.pc+4]=code(s(5,6,64))
        rv.step()
        self.assertEqual(rv.traps[-1][2],7)
        self.assertEqual(f.read("rv",64,8),struct.pack("<2i",14,18))

import unittest
from universal.accelerators import GPU, NPU, iksir_q8_fixture, node, Trap
from universal.core import World, Model, Node


class AcceleratorTests(unittest.TestCase):
    def test_tail_and_extremes(self):
        for rows,cols in ((1,1),(3,5),(33,65),(64,1)):
            w,x=iksir_q8_fixture(rows,cols)
            expected=tuple(sum(w[r*cols+c]*x[c] for c in range(cols)) for r in range(rows))
            for backend in (GPU(4),GPU(32),NPU(4),NPU(16)):
                with self.subTest(rows=rows,cols=cols,backend=type(backend)):
                    v=backend.gemv(w,x,rows,cols)
                    self.assertEqual(v.values,expected)
                    self.assertEqual(v.macs,rows*cols)
        for backend in GPU(),NPU():
            v=backend.gemv((-128,127),(-128,127),1,2)
            self.assertEqual(v.values,(32513,))

    def test_schedule_counts(self):
        w,x=iksir_q8_fixture(3,5)
        for backend,expected in ((GPU(2),(40,20)),(NPU(2),(11,7))):
            v=backend.gemv(w,x,3,5)
            self.assertEqual((v.issue_steps,v.idle_slots),expected)

    def test_bad_operand_and_dimensions(self):
        for backend in GPU(),NPU():
            for w,x,r,c in (((128,), (1,), 1, 1), ((1,), (True,), 1, 1),
                            ((1,), (1,), 0, 1), ((1,), (1,), 1, 2)):
                with self.assertRaises(Trap):
                    backend.gemv(w,x,r,c)

    def test_coordinator_composes_and_replays(self):
        w,x=iksir_q8_fixture(4,3)
        sink=Model("result-sink.v1",4,(("in",4),),(),lambda state,port,value:(value,()))
        world=World((node("gpu",GPU(2),w,4,3),node("npu",NPU(2),w,4,3),
                     Node("gs",sink,(0,)*4),Node("ns",sink,(0,)*4)),
                    (("gpu","result","gs","in"),("npu","result","ns","in")))
        for target in ("gpu","npu"):
            world.schedule(0,target,"activation",x)
        replica=world.fork()
        world.run()
        replica.run()
        self.assertEqual(world.state("gs"),world.state("ns"))
        self.assertEqual(world.state("gs"),world.state("gpu"))
        self.assertEqual(world.digest(),replica.digest())

    def test_rv32_drives_both_accelerators(self):
        from universal.rv32_model import node as rv_node
        cpu=rv_node("rv", (0x00400513,0x00350593))  # a0=4; a1=7
        w=(2,3,-1,5)
        sink=Model("sink2.v1",2,(("in",2),),(),lambda state,port,value:(value,()))
        world=World((cpu,node("gpu",GPU(2),w,2,2),node("npu",NPU(2),w,2,2),
                     Node("gs",sink,(0,0)),Node("ns",sink,(0,0))),
                    (("rv","next","rv","step"),("rv","operands","gpu","activation"),
                     ("rv","operands","npu","activation"),
                     ("gpu","result","gs","in"),("npu","result","ns","in")))
        world.schedule(0,"rv","step",())
        world.run()
        self.assertEqual(world.state("gs"),(29,31))
        self.assertEqual(world.state("gs"),world.state("ns"))

    def test_identical_models_can_coexist(self):
        w=(1,2)
        n1=node("first",GPU(2),w,1,2)
        n2=node("second",GPU(2),w,1,2)
        self.assertEqual(n1.model,n2.model)
        World((n1,n2),())

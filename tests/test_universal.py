import unittest

from universal.core import MAX_QUEUE, MAX_TICK, MAX_VALUE, Model, Node, World
from universal.models import CPU, NPU, SINK, world


class UniversalTests(unittest.TestCase):
    def test_mixed_world_and_logical_time(self):
        w = world()
        w.schedule(4, "cpu", "request", (4, 7))
        w.run()
        self.assertEqual(w.state("sink"), (29,))
        self.assertEqual(w.state("npu"), (2, 3, 29))
        self.assertEqual((w.tick, w.processed), (6, 3))

    def test_same_time_events_stable_and_repeatable(self):
        results = []
        for _ in range(2):
            w = world()
            for pair in ((1, 2), (3, 4), (-1, 2)):
                w.schedule(0, "cpu", "request", pair)
            w.run()
            self.assertEqual(w.state("sink"), (4,))
            self.assertEqual(w.processed, 9)
            results.append(w.snapshot())
        self.assertEqual(*results)

    def test_earlier_tick_even_if_enqueued_later(self):
        w = world()
        w.schedule(10, "cpu", "request", (1, 1))
        w.schedule(2, "cpu", "request", (3, 3))
        w.step()
        self.assertEqual((w.tick, w.state("cpu")), (2, (3, 3)))
        w.run()
        self.assertEqual(w.state("sink"), (5,))

    def test_fork_preserves_queued_events_and_parent(self):
        parent = world()
        parent.schedule(0, "cpu", "request", (4, 7))
        parent.step()
        before = parent.digest()
        a, b = parent.fork(), parent.fork()
        a.run()
        b.run()
        self.assertEqual(a.snapshot(), b.snapshot())
        b.schedule(5, "cpu", "request", (4, 8))
        b.run()
        self.assertEqual(a.state("sink"), (29,))
        self.assertEqual(b.state("sink"), (32,))
        self.assertNotEqual(a.digest(), b.digest())
        self.assertEqual(parent.digest(), before)
        parent.run()
        self.assertEqual(parent.snapshot(), a.snapshot())

    def test_new_model_no_kernel_change(self):
        # A model unknown to the generic World: a toy DSP scalar transform.
        dsp = Model("test.dsp.v1", 1, (("i", 1),), (("o", 1),),
                    lambda s, p, v: ((2 * v[0],), (("o", 1, (2 * v[0],)),)))
        w = World((Node("dsp", dsp, (0,)), Node("sink", SINK, (0,))),
                  (("dsp", "o", "sink", "result"),))
        w.schedule(7, "dsp", "i", (9,))
        w.run()
        self.assertEqual((w.state("sink"), w.tick), ((18,), 8))

    def test_bad_event_never_mutates(self):
        w = world()
        before = w.snapshot()
        for args in ((-1, "cpu", "request", (1, 2)),
                     (0, "none", "request", (1, 2)),
                     (0, "cpu", "bad", (1, 2)),
                     (0, "cpu", "request", (1,)),
                     (0, "cpu", "request", (True, 2)),
                     (MAX_TICK + 1, "cpu", "request", (1, 2)),
                     (0, "cpu", "request", (MAX_VALUE + 1, 1))):
            with self.subTest(args=args), self.assertRaises(ValueError):
                w.schedule(*args)
            self.assertEqual(w.snapshot(), before)

    def test_overflow_rejected_before_step_commit(self):
        w = world()
        w.schedule(0, "npu", "operands", (MAX_VALUE, MAX_VALUE))
        before = w.snapshot()
        with self.assertRaises(ValueError):
            w.step()
        self.assertEqual(w.snapshot(), before)

    def test_unwired_output_rejected_before_step_commit(self):
        w = World((Node("cpu", CPU, (0, 0)),), ())
        w.schedule(0, "cpu", "request", (1, 2))
        before = w.snapshot()
        with self.assertRaises(ValueError):
            w.step()
        self.assertEqual(w.snapshot(), before)

    def test_bad_link_or_duplicate_node_rejected(self):
        for nodes, links in (
            ((Node("cpu", CPU, (0, 0)), Node("sink", SINK, (0,))),
             (("cpu", "operands", "sink", "result"),)),
            ((Node("cpu", CPU, (0, 0)), Node("cpu", CPU, (0, 0))), ()),
            ((Node("cpu", CPU, (0, 0)),), (("cpu", "operands", "none", "request"),)),
        ):
            with self.assertRaises(ValueError):
                World(nodes, links)

    def test_queue_capacity_and_run_budget(self):
        w = world()
        for _ in range(MAX_QUEUE):
            w.schedule(0, "sink", "result", (1,))
        before = w.digest()
        with self.assertRaises(ValueError):
            w.schedule(0, "sink", "result", (2,))
        self.assertEqual(w.digest(), before)
        with self.assertRaises(RuntimeError):
            w.run(3)
        self.assertEqual(w.processed, 3)
        w.run()
        self.assertEqual(w.processed, MAX_QUEUE)

    def test_model_identity_conflict(self):
        conflicting = Model(CPU.name, 1, (("i", 1),), (), lambda s, p, v: (v, ()))
        with self.assertRaises(ValueError):
            World((Node("cpu", CPU, (0, 0)), Node("other", conflicting, (0,))), ())

    def test_fanout_canonical_regardless_of_link_order(self):
        nodes = (Node("cpu", CPU, (0, 0)), Node("a", Model(
            "test.sink-pair.v1", 2, (("i", 2),), (), lambda s, p, v: (v, ())), (0, 0)))
        second = Node("b", nodes[1].model, (0, 0))
        links = (("cpu", "operands", "a", "i"), ("cpu", "operands", "b", "i"))
        a, b = (World(nodes + (second,), order) for order in (links, links[::-1]))
        for w in (a, b):
            w.schedule(0, "cpu", "request", (2, 3))
            w.run()
            self.assertEqual(w.state("a"), (2, 3))
            self.assertEqual(w.state("b"), (2, 3))
        self.assertEqual(a.snapshot(), b.snapshot())

    def test_timestamp_overflow_rejected(self):
        w = world()
        w.schedule(MAX_TICK, "cpu", "request", (1, 2))
        before = w.snapshot()
        with self.assertRaises(ValueError):
            w.step()
        self.assertEqual(w.snapshot(), before)

    def test_fanout_capacity_failure_atomic(self):
        w = World((Node("cpu", CPU, (0, 0)), Node("a", NPU, (2, 3, 0)),
                   Node("b", NPU, (2, 3, 0)), Node("sink", SINK, (0,))),
                  (("cpu", "operands", "a", "operands"),
                   ("cpu", "operands", "b", "operands")))
        w.schedule(0, "cpu", "request", (1, 2))
        for _ in range(MAX_QUEUE - 1):
            w.schedule(1, "sink", "result", (1,))
        before = w.snapshot()
        with self.assertRaises(ValueError):
            w.step()
        self.assertEqual(w.snapshot(), before)


if __name__ == "__main__":
    unittest.main()

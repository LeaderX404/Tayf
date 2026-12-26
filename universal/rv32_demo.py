"""Real RV32I instruction stream driving the U0 educational NPU."""
import json
from .core import Node, World
from .models import NPU, SINK
from .rv32_model import node


def world():
    # addi a0,x0,4; addi a1,a0,3 (actual RV32I machine words).
    cpu = node("rv32", (0x00400513, 0x00350593))
    return World((cpu, Node("npu", NPU, (2, 3, 0)), Node("sink", SINK, (0,))),
                 (("rv32", "next", "rv32", "step"), ("rv32", "operands", "npu", "operands"),
                  ("npu", "result", "sink", "result")))


def main():
    w = world()
    w.schedule(0, "rv32", "step", ())
    w.run()
    print(json.dumps({"schema": "tayf.rv32.u0.demo.v1", "registers_a0_a1": w.state("rv32")[11:13],
                      "result": w.state("sink")[0], "tick": w.tick,
                      "events": w.processed, "digest": w.digest()}))


if __name__ == "__main__":
    main()

"""Toy functional models: not actual CPU/NPU ISA or timing specifications."""
from .core import Model, Node, World


def source(state, port, value):
    return value, (("operands", 1, value),)


def dot(state, port, value):
    w0, w1, _ = state
    result = w0 * value[0] + w1 * value[1]
    return (w0, w1, result), (("result", 1, (result,)),)


def sink(state, port, value):
    return value, ()


CPU = Model("toy.cpu-source.v1", 2, (("request", 2),), (("operands", 2),), source)
NPU = Model("toy.npu-dot2.v1", 3, (("operands", 2),), (("result", 1),), dot)
SINK = Model("toy.collector.v1", 1, (("result", 1),), (), sink)


def world():
    return World((Node("cpu", CPU, (0, 0)), Node("npu", NPU, (2, 3, 0)),
                  Node("sink", SINK, (0,))),
                 (("cpu", "operands", "npu", "operands"), ("npu", "result", "sink", "result")))

"""Functional, vendor-neutral GPU warp and NPU processing-element models.

Models integer GEMV only; no CUDA/PTX, Vulkan, GPU firmware, or real chip timing.
The same signed-int8 operands are evaluated by different dataflows.
"""
from dataclasses import dataclass
from itertools import chain
from universal.rv32 import Trap

MAX_DIM = 512


@dataclass(frozen=True)
class Result:
    values: tuple[int, ...]
    macs: int
    issue_steps: int
    idle_slots: int


def validate(weights, vector, rows, cols):
    if (type(rows) is not int or type(cols) is not int or
            not 1 <= rows <= MAX_DIM or not 1 <= cols <= MAX_DIM):
        raise Trap("accelerator dimensions outside budget")
    if type(weights) is not tuple or len(weights) != rows * cols:
        raise Trap("invalid weight shape")
    if type(vector) is not tuple or len(vector) != cols:
        raise Trap("invalid activation shape")
    if any(type(v) is not int or not -128 <= v <= 127 for v in chain(weights, vector)):
        raise Trap("invalid signed int8 operand")


class GPU:
    """One warp issues LD_W/LD_X/MUL/ADD for all active rows in lockstep."""
    def __init__(self, lanes=32):
        if type(lanes) is not int or not 1 <= lanes <= 64:
            raise ValueError("invalid warp width")
        self.lanes = lanes

    def gemv(self, weights, vector, rows, cols):
        validate(weights, vector, rows, cols)
        output, issues, idle = [], 0, 0
        for base in range(0, rows, self.lanes):
            mask = [base + lane < rows for lane in range(self.lanes)]
            active = sum(mask)
            a, b, product, acc = ([0] * self.lanes for _ in range(4))
            for col in range(cols):
                # Four independently issued vector micro-operations.
                for lane in range(self.lanes):
                    if mask[lane]:
                        a[lane] = weights[(base + lane) * cols + col]
                        b[lane] = vector[col]
                for lane in range(self.lanes):
                    if mask[lane]:
                        product[lane] = a[lane] * b[lane]
                for lane in range(self.lanes):
                    if mask[lane]:
                        acc[lane] += product[lane]
                issues += 4
                idle += 4 * (self.lanes - active)
            output.extend(acc[:active])
        return Result(tuple(output), rows * cols, issues, idle)


class NPU:
    """One-dimensional output-stationary systolic GEMV array.

    Activation tokens move one PE per logical tick, with each PE owning a
    different matrix row. No timing calibration or hardware latency claim.
    """
    def __init__(self, pes=16):
        if type(pes) is not int or not 1 <= pes <= 64:
            raise ValueError("invalid PE count")
        self.pes = pes

    def gemv(self, weights, vector, rows, cols):
        validate(weights, vector, rows, cols)
        output, ticks, idle = [], 0, 0
        for base in range(0, rows, self.pes):
            active = min(self.pes, rows - base)
            accumulators = [0] * active
            pipeline = [None] * active
            for tick in range(cols + active - 1):
                pipeline = [(tick, vector[tick]) if tick < cols else None] + pipeline[:-1]
                occupied = 0
                for pe, token in enumerate(pipeline):
                    if token is not None:
                        col, val = token
                        accumulators[pe] += weights[(base + pe) * cols + col] * val
                        occupied += 1
                ticks += 1
                idle += self.pes - occupied
            output.extend(accumulators)
        return Result(tuple(output), rows * cols, ticks, idle)


def iksir_q8_fixture(rows, cols):
    """Input formulas from Iksir's pinned gemv_bench.rs; no weights downloaded."""
    if type(rows) is not int or type(cols) is not int or not 1 <= rows <= MAX_DIM or not 1 <= cols <= MAX_DIM:
        raise Trap("fixture dimensions outside budget")
    return (tuple((i * 131 + 17) % 255 - 127 for i in range(rows * cols)),
            tuple((i * 29 + 3) % 255 - 127 for i in range(cols)))


@dataclass(frozen=True)
class GemvTransition:
    config: tuple[str, int]
    weights: tuple[int, ...]
    rows: int
    cols: int

    def __call__(self, state, port, activation):
        engine = GPU(self.config[1]) if self.config[0] == "GPU" else NPU(self.config[1])
        result = engine.gemv(self.weights, activation, self.rows, self.cols).values
        return result, (("result", 1, result),)


def node(name, backend, weights, rows, cols):
    """Frozen, <=64-wide accelerator adapter for the existing U0 coordinator."""
    from universal.core import Model, Node
    if type(backend) not in (GPU, NPU):
        raise ValueError("unsupported accelerator backend")
    validate(weights, (0,) * cols if type(cols) is int and 1 <= cols <= 64 else (),
             rows, cols)
    if rows > 64 or cols > 64:
        raise ValueError("U0 port width exceeded")
    # Snapshot identity includes immutable weight contents and configuration.
    import hashlib
    import json
    config = (type(backend).__name__, backend.lanes if type(backend) is GPU else backend.pes)
    identity = hashlib.sha256(json.dumps((config, rows, cols, weights)).encode()).hexdigest()
    transition = GemvTransition(config, weights, rows, cols)
    return Node(name, Model("gemv.i8.v1." + identity, rows,
                            (("activation", cols),), (("result", rows),), transition),
                (0,) * rows)

"""Functional, vendor-neutral GPU warp and NPU processing-element models.

Models integer GEMV only; no CUDA/PTX, Vulkan, GPU firmware, or real chip timing.
The same signed-int8 operands are evaluated by different dataflows.
"""
from dataclasses import dataclass
from itertools import chain
from .rv32 import Trap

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


def _gemv(kind, width, weights, vector, rows, cols):
    """Host transport only; all arithmetic/scheduling lives in Burhan."""
    import subprocess
    from pathlib import Path
    validate(weights, vector, rows, cols)
    worker = Path(__file__).resolve().parents[1] / "build/tayf-gemv"
    if not worker.is_file():
        raise Trap("native GEMV worker missing: make build/tayf-gemv BURHAN_SEED=...")
    data = "\n".join([f"{kind},{width},{rows},{cols}", ",".join(map(str, vector)),
                      *(",".join(map(str, weights[i:i+cols])) for i in range(0,len(weights),cols))])+"\n"
    try:
        result = subprocess.run([worker], input=data, text=True, capture_output=True,
                                check=True, timeout=60)
        counts, values = result.stdout.splitlines()
        macs, issues, idle = map(int, counts.split(","))
        output = tuple(map(int, values.split(",")))
        if len(output) != rows or macs != rows*cols or issues < 1 or idle < 0:
            raise ValueError("invalid native output")
    except (OSError, subprocess.SubprocessError, ValueError) as e:
        raise Trap("native GEMV execution failed") from e
    return Result(output, macs, issues, idle)


class GPU:
    """Native lockstep integer GEMV worker."""
    def __init__(self, lanes=32):
        if type(lanes) is not int or not 1 <= lanes <= 64:
            raise ValueError("invalid warp width")
        self.lanes = lanes

    def gemv(self, weights, vector, rows, cols):
        return _gemv(0, self.lanes, weights, vector, rows, cols)


class NPU:
    """Native output-stationary integer GEMV worker."""
    def __init__(self, pes=16):
        if type(pes) is not int or not 1 <= pes <= 64:
            raise ValueError("invalid PE count")
        self.pes = pes

    def gemv(self, weights, vector, rows, cols):
        return _gemv(1, self.pes, weights, vector, rows, cols)


def iksir_q8_fixture(rows, cols):
    """Native Iksir Q8 fixture; no weights downloaded."""
    if type(rows) is not int or type(cols) is not int or not 1 <= rows <= MAX_DIM or not 1 <= cols <= MAX_DIM:
        raise Trap("fixture dimensions outside budget")
    import subprocess
    from pathlib import Path
    worker = Path(__file__).resolve().parents[1] / "build/tayf-gemv"
    try:
        p = subprocess.run([worker], input=f"3,0,{rows},{cols}\n", text=True,
                           capture_output=True, check=True, timeout=60)
        values = [tuple(map(int, line.split(","))) for line in p.stdout.splitlines()]
        if len(values) != rows + 1 or p.stderr or any(len(row) != cols for row in values):
            raise ValueError("native fixture shape")
        vector, *weights = values
        weights = tuple(chain.from_iterable(weights))
        validate(weights, vector, rows, cols)
        return weights, vector
    except (OSError, subprocess.SubprocessError, ValueError) as e:
        raise Trap("native Q8 fixture execution failed") from e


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
    from .core import Model, Node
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

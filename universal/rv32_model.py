"""Event adapter for bounded, immutable RV32I register-only programs."""
from dataclasses import dataclass
import hashlib
from .core import Model, Node
from .rv32 import MASK, Trap, decode


def no_load(addr, width):
    raise Trap("data memory absent in RV32I event adapter")


@dataclass(frozen=True)
class ProgramTransition:
    program: tuple[int, ...]

    def __call__(self, state, port, value):
        pc, *regs = state
        if (not 0 <= pc < len(self.program) * 4 or pc % 4 or regs[0] != 0 or
                any(not 0 <= reg <= MASK for reg in regs)):
            raise Trap("invalid RV32I event-model PC/register state")
        effect = decode(self.program[pc // 4], pc, regs, no_load)
        if effect.store or effect.syscall:
            raise Trap("data store/ECALL absent in RV32I event adapter")
        if effect.rd:
            regs[effect.rd] = effect.value
        state = (effect.pc, *regs)
        if effect.pc == len(self.program) * 4:
            return state, (("operands", 1, (regs[10], regs[11])),)
        return state, (("next", 1, ()),)


def node(name, program):
    """One real RV32I instruction per logical event; no data memory or ECALL."""
    if type(program) is not tuple or not 1 <= len(program) <= 256 or any(
            type(w) is not int or not 0 <= w <= MASK for w in program):
        raise ValueError("invalid immutable RV32I program")
    identity = hashlib.sha256(b"".join(w.to_bytes(4, "little") for w in program)).hexdigest()
    model = Model("rv32i.register-program.v1:" + identity, 33, (("step", 0),),
                  (("next", 0), ("operands", 2)), ProgramTransition(program))
    return Node(name, model, (0,) * 33)

"""AArch64 instruction-subset witness for Tayf's existing KVM smoke guest.

No privileged state, RAM, MMU, interrupts, or host-memory writes. The only
memory-effecting instruction reports a byte-store event to the harness.
"""
from dataclasses import dataclass
from .rv32 import Trap, sx

MASK64 = (1 << 64) - 1


@dataclass(frozen=True)
class ByteStore:
    address: int
    value: int


class Machine:
    def __init__(self, code, base=0x40000000):
        if type(code) is not bytes or not 4 <= len(code) <= 4096 or len(code) % 4:
            raise ValueError("invalid A64 code bytes")
        if type(base) is not int or not 0 <= base <= MASK64 - len(code) or base % 4:
            raise ValueError("invalid A64 base")
        self.code, self.base, self.pc = code, base, base
        self.x = [0] * 31
        self.sp = self.steps = 0

    def reg(self, n, sp=False):
        return self.x[n] if n != 31 else self.sp if sp else 0

    def step(self):
        off = self.pc - self.base
        if off % 4 or not 0 <= off <= len(self.code) - 4:
            raise Trap("A64 instruction fetch outside code")
        w = int.from_bytes(self.code[off:off+4], "little")
        return self.execute(w)

    def execute(self, w):
        kind = w & 0x7F800000
        sf, rd = w >> 31, w & 31
        mask = MASK64 if sf else 0xFFFFFFFF
        nxt = (self.pc + 4) & MASK64
        store = None
        if kind in (0x12800000, 0x52800000, 0x72800000):  # MOVN/Z/K
            shift = ((w >> 21) & 3) * 16
            if not sf and shift >= 32:
                raise Trap("A64 invalid W move-wide shift")
            imm = ((w >> 5) & 0xFFFF) << shift
            if kind == 0x12800000:
                imm = ~imm
            elif kind == 0x72800000:
                imm |= self.reg(rd) & ~(0xFFFF << shift)
            if rd != 31:
                self.x[rd] = imm & mask
        elif kind in (0x11000000, 0x51000000):  # ADD/SUB immediate, no flags
            rn = (w >> 5) & 31
            imm = ((w >> 10) & 0xFFF) << (12 if w & (1 << 22) else 0)
            val = (self.reg(rn, sp=True) + (imm if kind == 0x11000000 else -imm)) & mask
            if rd == 31:
                self.sp = val
            else:
                self.x[rd] = val
        elif w & 0x7C000000 == 0x14000000:  # B / BL
            if sf:
                self.x[30] = nxt
            nxt = (self.pc + sx(w & 0x03FFFFFF, 26) * 4) & MASK64
        elif w & 0x7E000000 == 0x34000000:  # CBZ / CBNZ
            nonzero = bool(self.reg(rd) & mask)
            if nonzero == bool(w & (1 << 24)):
                nxt = (self.pc + sx((w >> 5) & 0x7FFFF, 19) * 4) & MASK64
        elif w & 0xFFFFFC1F in (0xD61F0000, 0xD63F0000, 0xD65F0000):  # BR/BLR/RET
            rn = (w >> 5) & 31
            nxt = self.reg(rn)
            if nxt & 3:
                raise Trap("A64 misaligned branch target")
            if w & 0xFFFFFC1F == 0xD63F0000:
                self.x[30] = (self.pc + 4) & MASK64
        elif w & 0x3F200000 == 0x0B000000:  # ADD/SUB shifted register, no flags
            rn, rm = (w >> 5) & 31, (w >> 16) & 31
            shift, amount = (w >> 22) & 3, (w >> 10) & 63
            width = 64 if sf else 32
            if shift == 3 or amount >= width:
                raise Trap("A64 invalid register shift")
            rhs = self.reg(rm) & mask
            if shift == 0:
                rhs <<= amount
            elif shift == 1:
                rhs >>= amount
            else:
                rhs = sx(rhs, width) >> amount
            lhs = self.reg(rn) & mask
            if rd != 31:
                self.x[rd] = (lhs - rhs if w & (1 << 30) else lhs + rhs) & mask
        elif w & 0xFFC00000 == 0x39000000:  # STRB unsigned offset
            rn = (w >> 5) & 31
            addr = (self.reg(rn, sp=True) + ((w >> 10) & 0xFFF)) & MASK64
            store = ByteStore(addr, self.reg(rd) & 255)
        else:
            raise Trap(f"unsupported A64 instruction {w:#010x}")
        self.pc, self.steps = nxt, self.steps + 1
        return store

    def until_store(self, budget=256):
        if type(budget) is not int or not 1 <= budget <= 4096:
            raise ValueError("invalid A64 budget")
        for _ in range(budget):
            event = self.step()
            if event is not None:
                return event
        raise Trap("A64 instruction budget")


def smoke(code):
    event = Machine(code).until_store()
    if event != ByteStore(0x10000000, 0x54):
        raise Trap("A64 smoke marker mismatch")
    return event

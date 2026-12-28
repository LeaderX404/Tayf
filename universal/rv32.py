"""Legacy RV32 instruction decoder shared by the event adapter; CLI delegates to Burhan."""
from dataclasses import dataclass

MASK = 0xFFFFFFFF
MAX_ELF = 2 * 1024 * 1024
MAX_MAPPED = 32 * 1024 * 1024
MAX_IO = 512 * 1024
MAX_STEPS = 2_000_000
STACK_BASE = 0x7F700000
STACK_SIZE = 8 * 1024 * 1024
STACK_TOP = STACK_BASE + STACK_SIZE - 16
R, W, X = 4, 2, 1


class Trap(Exception):
    """A rejected guest operation, not an exception delivered to a guest OS."""


def sx(value, bits):
    return (value ^ (1 << (bits - 1))) - (1 << (bits - 1))


@dataclass(frozen=True)
class Effect:
    pc: int
    rd: int = 0
    value: int = 0
    store: tuple[int, int, int] | None = None
    syscall: bool = False


def muldiv(f3, a, b):
    """RV32M v2.0: integer-only arithmetic, including all corner cases."""
    sa, sb = sx(a, 32), sx(b, 32)
    if f3 == 0:
        return a * b
    if f3 == 1:
        return (sa * sb) >> 32
    if f3 == 2:
        return (sa * b) >> 32
    if f3 == 3:
        return (a * b) >> 32
    if b == 0:
        return MASK if f3 in (4, 5) else a
    if f3 in (5, 7):
        return a // b if f3 == 5 else a % b
    q = abs(sa) // abs(sb)
    if (sa < 0) != (sb < 0):
        q = -q
    return q if f3 == 4 else sa - q * sb


def decode(word, pc, regs, load, *, enable_m=False):
    """Decode and calculate one architectural transition; writes are deferred."""
    op, rd, f3 = word & 127, (word >> 7) & 31, (word >> 12) & 7
    r1, r2, f7 = (word >> 15) & 31, (word >> 20) & 31, word >> 25
    a, b = regs[r1], regs[r2]
    imm = sx(word >> 20, 12)
    nxt = (pc + 4) & MASK
    value, store, syscall = 0, None, False

    def illegal():
        raise Trap(f"illegal/unsupported instruction {word:#010x} at {pc:#010x}")

    if pc & 3:
        raise Trap("misaligned instruction address")
    if op == 0x37:  # LUI
        value = word & 0xFFFFF000
    elif op == 0x17:  # AUIPC
        value = pc + (word & 0xFFFFF000)
    elif op == 0x6F:  # JAL
        off = ((word >> 31) << 20) | (((word >> 12) & 255) << 12) | (((word >> 20) & 1) << 11) | (((word >> 21) & 1023) << 1)
        value, nxt = nxt, (pc + sx(off, 21)) & MASK
    elif op == 0x67 and f3 == 0:  # JALR
        value, nxt = nxt, (a + imm) & (MASK ^ 1)
    elif op == 0x63:  # branches
        conditions = {0: a == b, 1: a != b, 4: sx(a, 32) < sx(b, 32),
                      5: sx(a, 32) >= sx(b, 32), 6: a < b, 7: a >= b}
        if f3 not in conditions:
            illegal()
        if conditions[f3]:
            off = ((word >> 31) << 12) | (((word >> 7) & 1) << 11) | (((word >> 25) & 63) << 5) | (((word >> 8) & 15) << 1)
            nxt = (pc + sx(off, 13)) & MASK
        rd = 0
    elif op == 0x03:  # LB, LH, LW, LBU, LHU
        widths = {0: 1, 1: 2, 2: 4, 4: 1, 5: 2}
        if f3 not in widths:
            illegal()
        width = widths[f3]
        address = (a + imm) & MASK
        if address % width:
            raise Trap("misaligned load")
        value = load(address, width)
        if f3 in (0, 1):
            value = sx(value, 8 * width)
    elif op == 0x23:  # SB, SH, SW
        if f3 > 2:
            illegal()
        width = 1 << f3
        address = (a + sx((f7 << 5) | rd, 12)) & MASK
        if address % width:
            raise Trap("misaligned store")
        store = (address, width, b & ((1 << (8 * width)) - 1))
        rd = 0
    elif op == 0x33 and f7 == 1:
        if not enable_m:
            illegal()
        value = muldiv(f3, a, b)
    elif op == 0x13 or op == 0x33:
        immediate = op == 0x13
        rhs = imm & MASK if immediate else b
        if f3 == 0:
            if immediate or f7 == 0:
                value = a + rhs
            elif f7 == 0x20:
                value = a - rhs
            else:
                illegal()
        elif f3 in (1, 5):
            count = r2 if immediate else b & 31
            if f3 == 1 and f7 == 0:
                value = a << count
            elif f3 == 5 and f7 == 0:
                value = a >> count
            elif f3 == 5 and f7 == 0x20:
                value = sx(a, 32) >> count
            else:
                illegal()
        else:
            if not immediate and f7 != 0:
                illegal()
            value = {2: lambda: int(sx(a, 32) < sx(rhs, 32)),
                     3: lambda: int(a < rhs), 4: lambda: a ^ rhs,
                     6: lambda: a | rhs, 7: lambda: a & rhs}[f3]()
    elif op == 0x0F and f3 == 0:
        # All FENCE encodings conservatively order memory in this single-hart
        # sequential interpreter. No Zifencei or cache/timing model.
        rd = 0
    elif word == 0x00000073:
        syscall, rd = True, 0
    elif word == 0x00100073:
        raise Trap("EBREAK")
    else:
        illegal()
    if nxt & 3:
        raise Trap("misaligned branch/jump target")
    return Effect(nxt, rd, value & MASK, store, syscall)


def main():
    """Compatibility entry: execute the native Burhan CLI, never the oracle."""
    import os
    import sys
    from pathlib import Path
    binary = Path(__file__).resolve().parents[1] / "build/tayf-rv32"
    try:
        os.execv(binary, [str(binary), *sys.argv[1:]])
    except OSError as exc:
        print(f"tayf-rv32: build the native binary (make build/tayf-rv32 BURHAN_ROOT=...): {exc}", file=sys.stderr)
        return 125


if __name__ == "__main__":
    import sys
    sys.exit(main())

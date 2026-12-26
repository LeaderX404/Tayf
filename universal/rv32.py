"""Bounded functional RV32I v2.1 / optional M v2.0 user-mode interpreter (not a Linux kernel VM)."""
from dataclasses import dataclass
import argparse
import struct
import sys
from pathlib import Path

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


@dataclass
class Segment:
    base: int
    flags: int
    data: bytearray

    @property
    def end(self):
        return self.base + len(self.data)


class Memory:
    def __init__(self, segments):
        self.segments = sorted(segments, key=lambda s: s.base)
        if sum(len(s.data) for s in self.segments) > MAX_MAPPED:
            raise Trap("mapped-memory budget")
        if any(a.end > b.base for a, b in zip(self.segments, self.segments[1:])):
            raise Trap("overlapping load/stack segments")

    def find(self, addr, size, flag):
        if not (0 <= addr <= MASK and 0 <= size <= (1 << 32) - addr):
            raise Trap("memory range overflow")
        for seg in self.segments:
            if seg.base <= addr and addr + size <= seg.end and seg.flags & flag:
                return seg, addr - seg.base
        raise Trap(f"memory access/permission fault at {addr:#x}")

    def read(self, addr, size, flag=R):
        if not size:
            return b""
        seg, off = self.find(addr, size, flag)
        return bytes(seg.data[off:off + size])

    def write(self, addr, data):
        if data:
            seg, off = self.find(addr, len(data), W)
            seg.data[off:off + len(data)] = data

    def load(self, addr, width):
        return int.from_bytes(self.read(addr, width), "little")


def load_elf(blob):
    if not 52 <= len(blob) <= MAX_ELF or blob[:7] != b"\x7fELF\x01\x01\x01":
        raise Trap("expected bounded ELF32 little-endian")
    typ, machine, version, entry, phoff, _, flags, eh, phsize, phnum, _, _, _ = struct.unpack_from("<HHIIIIIHHHHHH", blob, 16)
    if (typ, machine, version, flags, eh, phsize) != (2, 243, 1, 0, 52, 32):
        raise Trap("expected static RV32I ELF")
    if entry & 3 or phoff < 52 or not 1 <= phnum <= 16 or phoff + phsize * phnum > len(blob):
        raise Trap("invalid entry/program-header table")
    segments, valid_entry, mapped = [], False, STACK_SIZE
    for i in range(phnum):
        kind, off, addr, _, filesz, memsz, perm, align = struct.unpack_from("<8I", blob, phoff + 32 * i)
        if kind in (2, 3):
            raise Trap("dynamic ELF unsupported")
        if kind != 1:
            continue
        if (filesz > memsz or off + filesz > len(blob) or addr + memsz > 1 << 32
                or perm not in (4, 5, 6, 7) or len(segments) >= 4
                or (align > 1 and (align & (align - 1) or off % align != addr % align))):
            raise Trap("invalid PT_LOAD")
        if not memsz:
            continue
        mapped += memsz
        if mapped > MAX_MAPPED:
            raise Trap("mapped-memory budget")
        data = bytearray(memsz)
        data[:filesz] = blob[off:off + filesz]
        segments.append(Segment(addr, perm, data))
        valid_entry |= bool(perm & X and addr <= entry and entry + 4 <= addr + filesz)
    if not valid_entry:
        raise Trap("entry not backed by executable file bytes")
    segments.append(Segment(STACK_BASE, R | W, bytearray(STACK_SIZE)))
    return entry, Memory(segments)


class Machine:
    def __init__(self, blob, stdin=b"", *, enable_m=False):
        if len(stdin) > MAX_IO:
            raise Trap("stdin budget")
        self.pc, self.memory = load_elf(blob)
        self.enable_m = enable_m
        self.regs = [0] * 32
        self.regs[2] = STACK_TOP
        self.stdin, self.input_pos = bytes(stdin), 0
        self.stdout, self.stderr = bytearray(), bytearray()
        self.status = None
        self.steps = 0

    def step(self):
        if self.status is not None:
            return False
        if self.steps >= MAX_STEPS:
            raise Trap("instruction budget")
        if self.pc & 3:
            raise Trap("misaligned fetch")
        word = int.from_bytes(self.memory.read(self.pc, 4, X), "little")
        effect = decode(word, self.pc, self.regs, self.memory.load, enable_m=self.enable_m)
        if effect.store:
            addr, width, value = effect.store
            self.memory.write(addr, value.to_bytes(width, "little"))
        if effect.syscall:
            self._syscall()
        elif effect.rd:
            self.regs[effect.rd] = effect.value
        self.pc = effect.pc
        self.steps += 1
        return True

    def _syscall(self):
        number = self.regs[17]
        fd, addr, size = self.regs[10:13]
        if number in (93, 94):
            self.status = fd & 255
        elif number == 63 and fd == 0:
            data = self.stdin[self.input_pos:self.input_pos + size]
            self.memory.write(addr, data)
            self.input_pos += len(data)
            self.regs[10] = len(data)
        elif number == 64 and fd in (1, 2):
            target = self.stdout if fd == 1 else self.stderr
            if len(target) + size > MAX_IO:
                raise Trap("output budget")
            target.extend(self.memory.read(addr, size))
            self.regs[10] = size
        else:
            raise Trap(f"unsupported guest syscall {number} / fd {fd}")

    def run(self, budget=MAX_STEPS):
        if type(budget) is not int or not 0 <= budget <= MAX_STEPS:
            raise ValueError("invalid instruction budget")
        for _ in range(budget):
            if self.status is not None:
                break
            self.step()
        if self.status is None:
            raise Trap("instruction budget")
        return self.status, bytes(self.stdout), bytes(self.stderr)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("elf", type=Path)
    parser.add_argument("--stdin", type=Path)
    parser.add_argument("--isa", choices=("rv32i", "rv32im"), default="rv32i")
    parser.add_argument("--steps", type=int, default=MAX_STEPS)
    args = parser.parse_args()
    try:
        with args.elf.open("rb") as f:
            blob = f.read(MAX_ELF + 1)
        data = b""
        if args.stdin:
            with args.stdin.open("rb") as f:
                data = f.read(MAX_IO + 1)
        status, out, err = Machine(blob, data, enable_m=args.isa == "rv32im").run(args.steps)
    except (Trap, ValueError, OSError) as exc:
        print(f"tayf-rv32: {exc}", file=sys.stderr)
        return 125
    sys.stdout.buffer.write(out)
    sys.stderr.buffer.write(err)
    return status


if __name__ == "__main__":
    sys.exit(main())

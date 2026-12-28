"""Retired Python RV32 ELF runner: differential test oracle only.

The supported standalone execution path is now build/tayf-rv32 (Burhan).
The old decoder remains shared by the legacy event adapter until it migrates.
"""
from dataclasses import dataclass
import struct
from universal.rv32 import (
    MASK, MAX_ELF, MAX_MAPPED, MAX_IO, MAX_STEPS, STACK_BASE, STACK_SIZE, STACK_TOP,
    R, W, X, Trap, decode,
)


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

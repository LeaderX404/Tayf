"""Bounded x86 BIOS-sector execution, from the legacy firmware handoff.

Implements the instruction/device subset required by Rukn K0, not a BIOS,
general x86 emulator, paging implementation, or a full PC.
"""
from dataclasses import dataclass
import argparse
import json
from pathlib import Path
from .rv32 import Trap, sx

RAM_SIZE = 1 << 20
MAX_IMAGE = 16 << 20
MAX_STEPS = 100_000
BOOT = 0x7C00


@dataclass(frozen=True)
class Segment:
    base: int
    limit: int
    wide: bool = False
    code: bool = False


class UART:
    """Minimal 8250-compatible COM1 register model, always transmitter-ready."""
    def __init__(self):
        self.registers = bytearray(8)
        self.divisor = bytearray(2)
        self.output = bytearray()

    def write(self, port, value):
        off = port - 0x3F8
        if not 0 <= off <= 4:
            raise Trap("unsupported UART write")
        if off < 2 and self.registers[3] & 128:
            self.divisor[off] = value
        elif off == 0:
            if len(self.output) >= 4096:
                raise Trap("UART output budget")
            self.output.append(value)
        else:
            self.registers[off] = value

    def read(self, port):
        if port != 0x3FD:
            raise Trap("unsupported UART read")
        return 0x60


class Machine:
    def __init__(self, image):
        if (type(image) is not bytes or not 512 <= len(image) <= MAX_IMAGE
                or image[510:512] != b"\x55\xaa"):
            raise Trap("invalid BIOS boot image/signature")
        self.ram = bytearray(RAM_SIZE)
        self.ram[BOOT:BOOT + 512] = image[:512]
        self.regs = [0] * 8
        self.segments = [Segment(0, 0xFFFF) for _ in range(6)]
        self.selectors = [0] * 6  # ES CS SS DS FS GS
        self.ip, self.cr0, self.gdtr = BOOT, 0x10, (0, 0)
        self.interrupts, self.direction, self.zero = True, False, False
        self.halted, self.steps = False, 0
        self.uart = UART()

    def read(self, address, size):
        if not 0 <= address <= RAM_SIZE - size:
            raise Trap("x86 physical memory fault")
        return int.from_bytes(self.ram[address:address + size], "little")

    def linear(self, segment, offset, size):
        seg = self.segments[segment]
        if not 0 <= offset <= seg.limit - size + 1:
            raise Trap("x86 segment limit")
        return seg.base + offset

    def fetch(self, size=1):
        value = self.read(self.linear(1, self.ip, size), size)
        self.ip += size
        return value

    def get(self, reg, bits):
        if bits == 8 and reg >= 4:
            return (self.regs[reg - 4] >> 8) & 255
        return self.regs[reg] & ((1 << bits) - 1)

    def put(self, reg, bits, value):
        shift = 0
        if bits == 8 and reg >= 4:
            reg, shift = reg - 4, 8
        mask = ((1 << bits) - 1) << shift
        self.regs[reg] = (self.regs[reg] & ~mask) | ((value << shift) & mask)

    def descriptor(self, selector, code):
        base, limit = self.gdtr
        index = selector & ~7
        if selector & 7 or index == 0 or index + 7 > limit:
            raise Trap("unsupported x86 selector")
        d = self.read(base + index, 8)
        access = (d >> 40) & 255
        # Ring 0, present ordinary nonconforming code / writable data.
        if access & 0xF0 != 0x90 or bool(access & 8) != code or access & 4:
            raise Trap("invalid x86 descriptor access")
        if not code and not access & 2:
            raise Trap("read-only x86 data descriptor")
        segbase = ((d >> 16) & 0xFFFFFF) | ((d >> 32) & 0xFF000000)
        seglimit = (d & 0xFFFF) | ((d >> 32) & 0xF0000)
        if d & (1 << 55):
            seglimit = (seglimit << 12) | 0xFFF
        if d & (1 << 53):
            raise Trap("64-bit descriptor unsupported")
        return Segment(segbase, seglimit, bool(d & (1 << 54)), code)

    def load_segment(self, reg, selector):
        if reg not in (0, 2, 3, 4, 5):
            raise Trap("unsupported segment load")
        seg = self.descriptor(selector, False) if self.cr0 & 1 else Segment(selector << 4, 0xFFFF)
        self.selectors[reg], self.segments[reg] = selector, seg

    def step(self):
        if self.halted:
            return
        wide = self.segments[1].wide
        bits = 32 if wide else 16
        opcode = self.fetch()
        if opcode == 0x66:
            bits = 48 - bits
            opcode = self.fetch()
        if opcode == 0xFA:
            self.interrupts = False
        elif opcode == 0xFC:
            self.direction = False
        elif opcode == 0x31:  # XOR r/m,reg (register operand)
            m = self.fetch()
            if m >> 6 != 3:
                raise Trap("x86 memory XOR unsupported")
            value = self.get(m & 7, bits) ^ self.get((m >> 3) & 7, bits)
            self.put(m & 7, bits, value)
            self.zero = value == 0
        elif opcode == 0x8E:
            m = self.fetch()
            if m >> 6 != 3:
                raise Trap("x86 memory segment load unsupported")
            self.load_segment((m >> 3) & 7, self.get(m & 7, 16))
        elif 0xB8 <= opcode <= 0xBF:
            self.put(opcode - 0xB8, bits, self.fetch(bits // 8))
        elif 0xB0 <= opcode <= 0xB7:
            self.put(opcode - 0xB0, 8, self.fetch())
        elif opcode == 0x0F:
            op, m = self.fetch(), self.fetch()
            if op == 1 and m == 0x16 and not wide:
                addr = self.linear(3, self.fetch(2), 6)
                limit, base = self.read(addr, 2), self.read(addr + 2, 4)
                self.gdtr = (base & (0xFFFFFF if bits == 16 else 0xFFFFFFFF), limit)
            elif op == 0x20 and m == 0xC0:
                self.put(0, 32, self.cr0)
            elif op == 0x22 and m == 0xC0:
                value = self.get(0, 32)
                if value != (self.cr0 | 1):
                    raise Trap("only CR0 PE transition supported")
                self.cr0 = value
            else:
                raise Trap("unsupported x86 system instruction")
        elif opcode == 0x83:
            m, imm = self.fetch(), sx(self.fetch(), 8)
            if m >> 6 != 3 or (m >> 3) & 7 != 1:
                raise Trap("unsupported x86 group-1 instruction")
            value = self.get(m & 7, bits) | imm
            self.put(m & 7, bits, value)
            self.zero = self.get(m & 7, bits) == 0
        elif opcode == 0xEA:
            offset, selector = self.fetch(bits // 8), self.fetch(2)
            if not self.cr0 & 1:
                raise Trap("real-mode far jump unsupported")
            seg = self.descriptor(selector, True)
            if not seg.wide or offset > seg.limit:
                raise Trap("unsupported x86 far jump target")
            self.selectors[1], self.segments[1], self.ip = selector, seg, offset
        elif opcode == 0xA8:
            self.zero = (self.get(0, 8) & self.fetch()) == 0
        elif opcode in (0x84, 0x88):
            m = self.fetch()
            if m >> 6 != 3:
                raise Trap("x86 memory byte operand unsupported")
            a, b = m & 7, (m >> 3) & 7
            if opcode == 0x84:
                self.zero = (self.get(a, 8) & self.get(b, 8)) == 0
            else:
                self.put(a, 8, self.get(b, 8))
        elif opcode in (0x74, 0x75, 0xEB):
            offset = sx(self.fetch(), 8)
            if opcode == 0xEB or self.zero == (opcode == 0x74):
                self.ip = (self.ip + offset) & (0xFFFFFFFF if wide else 0xFFFF)
        elif opcode == 0xAC:
            addr_bits = 32 if wide else 16
            offset = self.get(6, addr_bits)
            self.put(0, 8, self.read(self.linear(3, offset, 1), 1))
            self.put(6, addr_bits, offset + (-1 if self.direction else 1))
        elif opcode == 0xEC:
            self.put(0, 8, self.uart.read(self.get(2, 16)))
        elif opcode == 0xEE:
            self.uart.write(self.get(2, 16), self.get(0, 8))
        elif 0x48 <= opcode <= 0x4F:
            reg = opcode - 0x48
            self.put(reg, bits, self.get(reg, bits) - 1)
            self.zero = self.get(reg, bits) == 0
        elif opcode == 0xF4:
            if self.interrupts:
                raise Trap("interruptible halt unsupported")
            self.halted = True
        else:
            raise Trap(f"unsupported x86 opcode {opcode:#04x}")
        self.steps += 1

    def run(self, budget=MAX_STEPS):
        if type(budget) is not int or not 1 <= budget <= MAX_STEPS:
            raise ValueError("invalid x86 budget")
        for _ in range(budget):
            if self.halted:
                break
            self.step()
        if not self.halted:
            raise Trap("x86 instruction budget")
        return bytes(self.uart.output)

    def report(self):
        return {"schema": "tayf.x86.boot.v1", "steps": self.steps,
                "cr0": self.cr0, "cs": self.selectors[1],
                "protected_mode": bool(self.cr0 & 1),
                "cs_default_32": self.segments[1].wide,
                "halted": self.halted, "serial_hex": bytes(self.uart.output).hex()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image", type=Path)
    args = parser.parse_args()
    with args.image.open("rb") as f:
        machine = Machine(f.read(MAX_IMAGE + 1))
    machine.run()
    print(json.dumps(machine.report(), sort_keys=True))


if __name__ == "__main__":
    main()

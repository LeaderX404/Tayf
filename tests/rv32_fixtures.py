"""Independent fixed-width encoders and minimal static ELF test images."""
import struct
import random

CODE = 0x10000
DATA = 0x20000


def i(rd, rs1, imm, funct=0, op=0x13):
    return ((imm & 0xFFF) << 20) | (rs1 << 15) | (funct << 12) | (rd << 7) | op


def r(rd, rs1, rs2, funct=0, high=0):
    return (high << 25) | (rs2 << 20) | (rs1 << 15) | (funct << 12) | (rd << 7) | 0x33


def s(rs1, rs2, imm, funct=2):
    n = imm & 0xFFF
    return ((n >> 5) << 25) | (rs2 << 20) | (rs1 << 15) | (funct << 12) | ((n & 31) << 7) | 0x23


def b(rs1, rs2, offset, funct):
    n = offset & 0x1FFF
    return ((n >> 12) << 31) | (((n >> 5) & 63) << 25) | (rs2 << 20) | (rs1 << 15) | (funct << 12) | (((n >> 1) & 15) << 8) | (((n >> 11) & 1) << 7) | 0x63


def j(rd, offset):
    n = offset & 0x1FFFFF
    return ((n >> 20) << 31) | (((n >> 1) & 1023) << 21) | (((n >> 11) & 1) << 20) | (((n >> 12) & 255) << 12) | (rd << 7) | 0x6F


def u(rd, value, op=0x37):
    return (value & 0xFFFFF000) | rd << 7 | op


def li(rd, n):
    lo = n & 0xFFF
    lo = lo - 4096 if lo >= 2048 else lo
    return (u(rd, n - lo), i(rd, rd, lo))


def elf(words, data=b"", memsz=256):
    code = struct.pack("<" + "I" * len(words), *words)
    textoff, dataoff = 116, 116 + len(code)
    header = b"\x7fELF\x01\x01\x01" + bytes(9)
    header += struct.pack("<HHIIIIIHHHHHH", 2, 243, 1, CODE, 52, 0, 0, 52, 32, 2, 0, 0, 0)
    ph = struct.pack("<8I", 1, textoff, CODE, CODE, len(code), len(code), 5, 1)
    ph += struct.pack("<8I", 1, dataoff, DATA, DATA, len(data), memsz, 6, 1)
    return header + ph + code + data


EXIT = (i(10, 0, 0), i(17, 0, 93), 0x73)


def alu_vectors():
    """100 diverse binary arithmetic programs; results emitted as LE u32."""
    rng = random.Random(20261227)
    ops = [(0, 0), (0, 32), (1, 0), (2, 0), (3, 0), (4, 0),
           (5, 0), (5, 32), (6, 0), (7, 0)]
    pairs = [(0, 0), (0xFFFFFFFF, 1), (0x80000000, 31), (0x7FFFFFFF, 32),
             (0x80000000, 0xFFFFFFFF), (1, 31)]
    pairs += [(rng.getrandbits(32), rng.getrandbits(32)) for _ in range(4)]
    for f3, f7 in ops:
        for a, b_ in pairs:
            words = (*li(5, a), *li(6, b_), r(7, 5, 6, f3, f7),
                     u(8, DATA), s(8, 7, 0), i(10, 0, 1), u(11, DATA),
                     i(12, 0, 4), i(17, 0, 64), 0x73, *EXIT)
            yield elf(words)

"""Differential acceptance of native Burhan memory, PLIC, UART libraries.

Python is only the existing implementation/reference and test transport.
This gate does not switch the Linux CPU engines or qualify their checkpoints.
"""
import argparse
import hashlib
from pathlib import Path
import random
import subprocess
import tempfile

from burhan_oracle import SEED_SHA256
from universal.linux_memory import RAM, UART
from universal.plic import PLIC
from universal.legacy_timer import Timer
from universal.fabric import Fabric, Window
from universal.gic_linux import GIC
from universal.gicv2 import DIST, CPU
from universal.rv32 import Trap

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "أصلي/اختبار-ذاكرة-وأجهزة.برهان"
MASK32 = (1 << 32) - 1


def pair(value):
    return [value >> 32, value & MASK32]


class Cases:
    def __init__(self, name):
        self.name, self.rows, self.wanted = name, [], []

    def add(self, args, result):
        self.rows.append(args)
        self.wanted.append(list(result))

    def execute(self, executable):
        data = str(len(self.rows)) + "\n" + "\n".join(
            ",".join(map(str, row)) for row in self.rows
        ) + "\n"
        result = subprocess.run([executable], input=data, text=True,
                                capture_output=True, timeout=60, check=True)
        actual = [list(map(int, row.split(","))) for row in result.stdout.splitlines()]
        if len(actual) != len(self.wanted):
            raise AssertionError((self.name, "result count", len(actual), len(self.wanted)))
        for i, (a, b) in enumerate(zip(actual, self.wanted)):
            if a != b:
                raise AssertionError((self.name, i, self.rows[i], a, b))
        print(f"{self.name}: {len(actual)}/{len(actual)}", flush=True)
        return len(actual)


def memory_cases():
    rng = random.Random(0x54415946)
    c = Cases("RAM and translation cache")
    for base in (0, 0xFFFFF000, 0xFFFF800080000000, (1 << 64) - 8192):
        size = 8192
        m = RAM(base, size)
        c.add([0, *pair(base), size], [5])

        def read(a, n):
            try:
                b = m.access(a, n).to_bytes(n, "little")
            except Trap:
                b = b""
            c.add([1, *pair(a), n], [len(b), *b])

        def write(a, b):
            try:
                m.load(a, b)
                ok = 1
            except Trap:
                ok = 0
            c.add([2, *pair(a), *b], [ok])

        def put(k, pa, pages):
            m.cache.put(k, pa, pages)
            c.add([3, k, *pair(pa), *[v for p in pages for v in pair(p)]],
                  [int(m.cache.enabled)])

        def get(k):
            v = m.cache.get(k)
            c.add([4, k], [0] if v is None else [2, *pair(v)])

        read(base, 8)
        # High unsigned address, page-crossing writes and exact last byte.
        for off in (255, 4093, 4095, 8184, 8191):
            data = rng.randbytes(min(8, size - off))
            write(base + off, data)
            read(base + off, len(data))
        read(base + size - 1, 2)
        write(base + size - 1, b"AB")
        read(base + size - 1, 1)
        read(base, 0)
        write(base, b"")
        if base:
            read(base - 1, 1)
        if base + size < 1 << 64:
            read(base + size, 1)
        for _ in range(70):
            off = rng.randrange(size)
            n = rng.randrange(1, 17)
            if rng.randrange(2):
                write(base + off, rng.randbytes(n))
            read(base + off, n)
        # Cache invalidation on observed table writes including crossed page.
        put(1, base + 53, [base + 4096])
        put(2, base + 4098, [base + 4096])
        get(1)
        get(2)
        write(base + 3, b"A")
        get(1)
        write(base + 4095, b"BC")
        get(1)
        get(2)
        put(3, base + 500, [])
        m.cache.enabled = False
        c.add([5, 0], [1])
        get(3)
        put(4, base, [])
        m.cache.enabled = True
        c.add([5, 1], [1])
        get(3)
        get(4)
    for base, n in [(1, 4096), (0, 0), (0, 4097), (0, 512 << 20 | 4096),
                    ((1 << 64)-4096, 8192)]:
        try:
            RAM(base, n)
        except ValueError:
            c.add([0, *pair(base), n], [0])
        else:
            raise AssertionError("invalid configuration admitted by reference")
    # The largest supported configuration is sparse in native Burhan. No
    # reference 512MiB allocation is necessary to verify its zero/end behavior.
    c.add([0, 0, 0, 512 << 20], [5])
    c.add([1, 0, (512 << 20)-1, 1], [1, 0])
    c.add([2, 0, (512 << 20)-1, 255], [1])
    c.add([1, 0, (512 << 20)-1, 1], [1, 255])
    c.add([1, 0, (512 << 20)-1, 2], [0])
    return c


def interrupt_cases():
    rng = random.Random(0x504C4943)
    c = Cases("PLIC")
    for _ in range(8):
        lines = [0]
        p = PLIC({1: lambda: bool(lines[0] & 2), 2: lambda: bool(lines[0] & 4)})
        c.add([10], [1])
        for _ in range(100):
            lines[0] = rng.choice((0, 2, 4, 6))
            off = rng.choice([4, 8, 0x1000, 0x2080, 0x201000, 0x201004, 5, 0x2000])
            wr, value = rng.randrange(2), rng.randrange(-1, 10)
            try:
                r = p.reg(off, value if wr else None)
                expected = [1, 0 if r is None else r]
            except Trap:
                expected = [0, 0]
            c.add([11, lines[0], off, wr, value], expected)
            c.add([12, lines[0]], [p.candidate()])
            c.add([13], [p.priority[1], p.priority[2], p.enable, p.threshold,
                         sum(1 << i for i in p.active)])
    return c


def serial_cases():
    rng = random.Random(0x55415254)
    c = Cases("NS16550 and PL011")
    for kind, name in enumerate(("ns16550", "pl011")):
        u = UART(name)
        u.limit = 16
        c.add([20, kind, u.limit], [1])
        # Provoke output overflow, and then check that all invalid writes are inert.
        special = [(0, 1, 1, i) for i in range(20)]
        special += [(3, 1, 1, 128), (0, 1, 1, 211), (0, 1, 0, 0),
                    (3, 1, 1, 0), (5, 1, 0, 0)]
        candidates = list(range(10)) + [24, 4064, 4068, 4072, 4076, 4080, 4084, 4088, 4092, 4096, -1]
        for _ in range(300):
            special.append((rng.choice(candidates), rng.choice((1, 2, 3, 4, 8)),
                            rng.randrange(2), rng.randrange(-(1 << 33), 1 << 33)))
        for off, n, wr, v in special:
            try:
                r = u.access(off, n, v if wr else None)
                expected = [1, 0 if r is None else r]
            except Trap:
                expected = [0, 0]
            c.add([21, off, n, wr, v], expected)
            c.add([22], [len(u.output), *u.output])
    return c


def timer_cases():
    c = Cases("PIC/PIT")
    t = Timer()
    c.add([30], [1])
    def state():
        c.add([34], [*t.init, *t.base, *t.mask, int(t.control),
                     -1 if t.low is None else t.low, t.period,
                     -1 if t.next_tick is None else t.next_tick,
                     int(t.pending), int(t.in_service), t.delivered])
    def write(port, val, step):
        try:
            t.write(port, val, step)
            ok = 1
        except Trap:
            ok = 0
        c.add([31, port, val, step], [ok])
        state()
    def update(step):
        t.update(step)
        c.add([32, step], [int(t.ready())])
        state()
    def accept():
        try:
            result = [1, t.accept()]
        except Trap:
            result = [0, 0]
        c.add([33], result)
        state()
    # Complete PIC master/slave initialization. Program timer, mask, EOI.
    for port, value in [(0x40, 1), (0x20, 0x11), (0xa0, 0x11),
                        (0x21, 0x20), (0xa1, 0x28), (0x21, 4), (0xa1, 2),
                        (0x21, 1), (0xa1, 1), (0x21, 254), (0xa1, 255),
                        (0x43, 0x34), (0x40, 1), (0x40, 0)]:
        write(port, value, 0)
    for step in [0, 63, 64, 65, 128, 1000000]:
        update(step)
        accept()
        write(0x20, 0x20, step)
    # Zero divisor, skipped periods, deliberate malformed command.
    for port, value in [(0x43, 0x34), (0x40, 0), (0x40, 0),
                        (0x21, 255), (0x43, 0), (0x21, 254)]:
        write(port, value, 1000000)
    update(1000000 + (65536 * 64))
    accept()
    rng = random.Random(0x8259)
    for step in range(10000000, 10002000, 10):
        if rng.randrange(3) == 0:
            update(step)
        elif rng.randrange(2):
            accept()
        else:
            write(rng.choice([0x20, 0x21, 0xa0, 0xa1, 0x40, 0x43, 0x80]),
                  rng.choice([0, 1, 2, 4, 17, 32, 52, 254, 255]), step)
    return c


def fabric_cases():
    c = Cases("Fabric/DMA")
    windows = {"0": (Window(0, 128, True, True),),
               "1": (Window(0, 32), Window(32, 32, False, True)),
               "2": (Window(16, 64, True, True),),
               "3": (Window(0, 4), Window(4, 4))}
    f = Fabric(128, windows)
    c.add([40, 128, *[v for actor, regions in windows.items() for w in regions
                     for v in (int(actor), w.start, w.size, int(w.read), int(w.write))]], [4])
    rng = random.Random(0x464142)
    for i in range(180):
        actor = rng.randrange(5)
        addr = rng.randrange(-2, 130)
        n = rng.randrange(0, 17)
        op = rng.randrange(3)
        if i == 0: actor, addr, n, op = 0, 0, 16, 1
        if i == 1: actor, addr, n, op = 0, 0, 16, 2
        if i == 2: actor, addr, n, op = 3, 0, 8, 0
        if op == 0:
            try:
                b = f.read(str(actor), addr, n)
            except Trap:
                b = b""
            c.add([41, actor, addr, n], [len(b), *b])
        elif op == 1:
            b = rng.randbytes(n)
            try:
                f.write(str(actor), addr, b)
                ok = 1
            except Trap:
                ok = 0
            c.add([42, actor, addr, *b], [ok])
        else:
            dst = 4 if i == 1 else rng.randrange(-2, 130)
            try:
                f.dma(str(actor), addr, dst, n)
                ok = 1
            except Trap:
                ok = 0
            c.add([43, actor, addr, dst, n], [ok])
        c.add([44], [128, *f.snapshot()])
        c.add([45], [f.dma_bytes])
    # Reject invalid window configuration, not merely an out-of-bounds access.
    c.add([40, 128, 0, 127, 2, 1, 1], [0])
    c.add([40, 0], [0])
    return c


def gic_cases():
    c = Cases("GICv2")
    rng = random.Random(0x474943)
    lines = [0]
    for _ in range(5):
        g = GIC({i: lambda i=i: bool(lines[0] & (1 << i)) for i in range(64)})
        c.add([50], [1])
        def call(a, n, wr, v):
            try:
                result = g.reg(a, n, v if wr else None)
                wanted = [1, 0 if result is None else result]
            except Trap:
                wanted = [0, 0]
            c.add([51, *reversed(pair(lines[0])), a, n, wr, v], wanted)
            c.add([52, *reversed(pair(lines[0]))],
                  [g.candidate(), *reversed(pair(g.bits())), *reversed(pair(g.enabled)),
                   *reversed(pair(sum(1 << i for i in g.active)))])
        # Force IRQ 63 through claim/complete and explicitly exercise IDs.
        lines[0] = 1 << 63
        for a, n, wr, v in [(DIST,4,1,1),(CPU,4,1,1),(CPU+4,4,1,255),
                            (DIST+0x104,4,1,1<<31),(DIST+0x43f,1,1,2),
                            (CPU+0xc,4,0,0),(CPU+0x14,4,0,0),
                            (CPU+0x10,4,1,63),(DIST+8,4,0,0),(CPU+0xfc,4,0,0)]:
            call(a,n,wr,v)
        offsets = [DIST+v for v in (0,4,8,0x80,0x84,0x100,0x104,0x180,0x184,
                  0x200,0x204,0x280,0x284,0x300,0x304,0x380,0x384,0xc00,0xc0c,
                  0xc10,0xf00,0x800,0x83c)] + [CPU+v for v in
                  (0,4,8,12,16,20,24,0xd0,0xdc,0xfc,0x100)]
        offsets += [DIST+0x400+i for i in range(64)]
        for _ in range(180):
            lines[0] = rng.getrandbits(64) if rng.randrange(3) == 0 else 0
            call(rng.choice(offsets),rng.choice((1,4,4,4,2)),
                 rng.randrange(2),rng.randrange(-(1<<32),1<<32))
    return c


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--seed", required=True, type=Path)
    a = p.parse_args()
    seed = a.seed.resolve(strict=True)
    if hashlib.sha256(seed.read_bytes()).hexdigest() != SEED_SHA256:
        raise SystemExit("unpinned Burhan compiler")
    with tempfile.TemporaryDirectory(prefix="tayf-native-devices-") as d:
        exe = Path(d) / "devices"
        subprocess.run([seed, "--check", SRC], check=True, timeout=30)
        subprocess.run([seed, SRC, "-o", exe], check=True, timeout=30)
        count = sum(case.execute(exe) for case in
                    (memory_cases(), interrupt_cases(), serial_cases(), timer_cases(), fabric_cases(), gic_cases()))
    print(f"TAYF_BURHAN_DEVICES={count}/{count} (component-only)")


if __name__ == "__main__":
    main()

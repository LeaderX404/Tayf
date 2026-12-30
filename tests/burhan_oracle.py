"""Opt-in parity gate, using the actual pinned, external Burhan compiler."""
import argparse
import hashlib
from pathlib import Path
import subprocess
import tempfile

from universal.models import world

SEED_SHA256 = "57c0e7bbc2ce60e0984547e36f1b6679e9d08309a282390a6644efd8a5c282ef"
SOURCE = Path(__file__).resolve().parent / "fixtures/dot-oracle.برهان"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--seed", type=Path, required=True)
    seed = parser.parse_args().seed.resolve(strict=True)
    if not seed.is_file() or hashlib.sha256(seed.read_bytes()).hexdigest() != SEED_SHA256:
        raise SystemExit("unrecognized Burhan compiler digest; use the documented pinned seed")
    with tempfile.TemporaryDirectory(prefix="tayf-burhan-") as tmp:
        binary = Path(tmp) / "oracle"
        subprocess.run((seed, "--check", SOURCE), check=True, timeout=30)
        subprocess.run((seed, SOURCE, "-o", binary), check=True, timeout=30)
        out = subprocess.check_output((binary,), timeout=10, text=True)
    expected = [(a, b) for a in range(10) for b in range(10)]
    lines = out.splitlines()
    if len(lines) != len(expected):
        raise SystemExit("oracle must output exactly 100 rows")
    for line, pair in zip(lines, expected):
        fields = line.split(",")
        if len(fields) != 3:
            raise SystemExit("invalid oracle row")
        a, b, result = map(int, fields)
        if (a, b) != pair:
            raise SystemExit("invalid oracle ordering or duplicated input")
        w = world()
        w.schedule(0, "cpu", "request", pair)
        w.run()
        if w.state("sink") != (result,):
            raise SystemExit(f"parity mismatch at {pair}")
    print("TAYF_U0_BURHAN_PARITY=100/100")


if __name__ == "__main__":
    main()

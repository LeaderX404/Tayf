"""Compile every Tayf-owned Burhan adapter using pinned external imports."""
import argparse
import hashlib
import json
from pathlib import Path
import tempfile

from burhan_oracle import SEED_SHA256
from ecosystem_gate import DB, MIRSAD, copy_pinned
from k1_gate import build, require

ROOT = Path(__file__).resolve().parents[1]


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for arg in ("seed", "bdb-root", "mirsad-root"):
        p.add_argument("--" + arg, type=Path, required=True)
    a = p.parse_args()
    seed = a.seed.resolve(strict=True)
    require(hashlib.sha256(seed.read_bytes()).hexdigest() == SEED_SHA256, "unpinned compiler")
    sources = sorted((ROOT / "integrations").glob("*.برهان"))
    require(sources and not list((ROOT / "integrations").glob("*.burhan")), "noncanonical integration source")
    results = {}
    with tempfile.TemporaryDirectory(prefix="tayf-adapters-") as t:
        root = Path(t)
        copy_pinned(a.bdb_root, root, DB)
        copy_pinned(a.mirsad_root, root, MIRSAD)
        for source in sources:
            # Build with exactly the original import layout, but with the canonical
            # Arabic extension for Tayf's own translation unit.
            target = root / source.name
            target.write_bytes(source.read_bytes())
            executable = root / source.stem
            build(seed, target, executable)
            require(executable.is_file() and executable.stat().st_size > 0, "missing adapter executable")
            results[source.name] = hashlib.sha256(executable.read_bytes()).hexdigest()
    print(json.dumps({"schema": "tayf.integration-sources.v1", "scope": "compile-only",
                      "compiled": len(results), "executables": results}, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()

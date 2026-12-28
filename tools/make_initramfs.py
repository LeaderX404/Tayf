#!/usr/bin/env python3
"""Build a deterministic Linux newc fixture from the trusted, static ARM64 init."""
import argparse
from pathlib import Path
import stat
import struct


def entry(name, ino, mode, payload=b"", rdev=(0, 0)):
    name = name.encode("ascii") + b"\0"
    fields = (ino, mode, 0, 0, 2 if stat.S_ISDIR(mode) else 1,
              0, len(payload), 0, 0, *rdev, len(name), 0)
    header = b"070701" + "".join(f"{value:08x}" for value in fields).encode("ascii")
    head = header + name
    return head + bytes(-len(head) % 4) + payload + bytes(-len(payload) % 4)


def build(init,machine=183):
    # ELF64, little-endian, version 1; static ET_EXEC for the requested ISA.
    if (len(init) < 64 or init[:7] != b"\x7fELF\x02\x01\x01" or
            machine not in (183,243) or struct.unpack_from("<HH", init, 16) != (2, machine)):
        raise ValueError("expected a matching ELF64 little-endian executable")
    phoff, = struct.unpack_from("<Q", init, 32)
    phsize, phnum = struct.unpack_from("<HH", init, 54)
    if (phsize != 56 or not phnum or phoff < 64 or phoff + phsize * phnum > len(init)):
        raise ValueError("invalid ELF program header table")
    kinds = [struct.unpack_from("<I", init, phoff + i * phsize)[0]
             for i in range(phnum)]
    if 1 not in kinds or 2 in kinds or 3 in kinds:
        raise ValueError("expected static /init without a dynamic loader")
    return b"".join((
        entry("dev", 1, stat.S_IFDIR | 0o755),
        entry("dev/console", 2, stat.S_IFCHR | 0o600, rdev=(5, 1)),
        entry("init", 3, stat.S_IFREG | 0o755, init),
        entry("dev/kmsg", 4, stat.S_IFCHR | 0o600, rdev=(1, 11)),
        entry("TRAILER!!!", 0, 0),
    ))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--init", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    try:
        archive = build(args.init.read_bytes())
        with args.out.open("xb") as stream:
            stream.write(archive)
    except (OSError, ValueError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()

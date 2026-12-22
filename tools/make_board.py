#!/usr/bin/env python3
"""Build Tayf's single-vCPU FDT using local files; this does not start a VM."""
import argparse
import os
from pathlib import Path
import struct
import subprocess
import tempfile


def cells(*data):
    return struct.pack(">" + "I" * len(data), *data)


def strings(*data):
    return b"".join(s.encode("ascii") + b"\0" for s in data)


def pairs(*ranges):
    return b"".join(struct.pack(">QQ", address, size) for address, size in ranges)


def padded(data):
    return data + bytes(-len(data) % 4)


def build(initrd):
    names = bytearray()
    offsets = {}
    tokens = bytearray()

    def node(name, props, children=()):
        tokens.extend(cells(1) + padded(strings(name)))
        for key, data in props.items():
            if key not in offsets:
                offsets[key] = len(names)
                names.extend(strings(key))
            tokens.extend(cells(3, len(data), offsets[key]) + padded(data))
        for child in children:
            node(*child)
        tokens.extend(cells(2))

    chosen = {"stdout-path": strings("serial0:115200n8"),
              "bootargs": strings("console=ttyS0,115200 earlycon=uart8250,mmio,0x09000000")}
    if initrd is not None:
        start, end = initrd
        chosen["linux,initrd-start"] = struct.pack(">Q", start)
        chosen["linux,initrd-end"] = struct.pack(">Q", end)

    node("", {"#address-cells": cells(2), "#size-cells": cells(2),
              "compatible": strings("tayf,arm64-v1"), "interrupt-parent": cells(1)}, (
        ("aliases", {"serial0": strings("/serial@9000000")}),
        ("chosen", chosen),
        ("memory@40000000", {"device_type": strings("memory"),
                             "reg": pairs((0x40000000, 0x10000000))}),
        ("cpus", {"#address-cells": cells(1), "#size-cells": cells(0)}, (
            ("cpu@0", {"device_type": strings("cpu"), "compatible": strings("arm,armv8"),
                        "reg": cells(0), "enable-method": strings("psci")}),)),
        ("psci", {"compatible": strings("arm,psci-0.2"), "method": strings("hvc")}),
        ("interrupt-controller@8000000", {
            "compatible": strings("arm,gic-v3"), "#interrupt-cells": cells(3),
            "interrupt-controller": b"", "phandle": cells(1),
            "reg": pairs((0x08000000, 0x10000), (0x080A0000, 0x20000))}),
        ("timer", {"compatible": strings("arm,armv8-timer"),
                   "interrupts": cells(1, 13, 4, 1, 14, 4, 1, 11, 4, 1, 10, 4)}),
        ("serial@9000000", {"compatible": strings("ns16550a"),
                            "reg": pairs((0x09000000, 0x1000)),
                            "clock-frequency": cells(1843200), "interrupts": cells(0, 1, 4)}),
    ))
    tokens.extend(cells(9))
    reserve = bytes(16)
    tree_at = 40 + len(reserve)
    strings_at = tree_at + len(tokens)
    total = strings_at + len(names)
    return cells(0xD00DFEED, total, tree_at, strings_at, 40,
                 17, 16, 0, len(names), len(tokens)) + reserve + tokens + names


def plan(args, temp_dtb):
    cmd = [str(args.tayf.resolve()), "plan", str(args.image), str(temp_dtb)]
    if args.initrd is not None:
        cmd.append(str(args.initrd))
    result = subprocess.run(cmd, check=True, stdout=subprocess.PIPE, text=True, timeout=5)
    return dict(line.split("=", 1) for line in result.stdout.splitlines())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tayf", type=Path, default=Path("build/tayf"))
    parser.add_argument("--image", type=Path, required=True)
    parser.add_argument("--initrd", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    # Stage in the destination directory; hard link publishes only a complete file.
    with tempfile.TemporaryDirectory(prefix=".tayf-board-", dir=args.out.parent) as d:
        temp_dtb = Path(d) / "board.dtb"
        temp_dtb.write_bytes(build((0, 0) if args.initrd is not None else None))
        first = plan(args, temp_dtb)
        if args.initrd is not None:
            bounds = tuple(int(first[key], 0) for key in ("initrd_start", "initrd_end"))
            temp_dtb.write_bytes(build(bounds))
            if plan(args, temp_dtb) != first:
                raise RuntimeError("DTB rewrite unexpectedly changed the boot layout")
        os.link(temp_dtb, args.out)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        raise SystemExit(f"board DTB not generated: {exc}")

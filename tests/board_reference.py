"""Independent historical board FDT reference (tests only)."""
import struct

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



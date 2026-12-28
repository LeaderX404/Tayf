#!/usr/bin/env python3
"""Optional nested KVM engineering lab. This is NOT the native merge gate."""
import argparse
from pathlib import Path
import stat
import subprocess
import sys

from make_initramfs import build, entry

ROOT = Path(__file__).resolve().parents[1]
EXPECTED = (
    b"TAYF_NESTED_SOFTWARE_HOST_ONLY",
    b"TAYF_KVM_READY",
    b"NESTED_TEST_EXIT probe=0",
    b"TAYF_GUEST_OK",
    b"NESTED_TEST_EXIT smoke=0",
    b"TAYF_LINUX_OK",
    b"NESTED_TEST_EXIT boot=0",
    b"NESTED_SEQUENCE_PASS",
)


def check(log):
    lines = log.splitlines()
    if any(lines.count(marker) != 1 for marker in EXPECTED):
        return False
    order = [lines.index(marker) for marker in EXPECTED]
    poweroff = any(b"reboot: Power down" in line for line in lines[order[5]:order[6]])
    return order == sorted(order) and poweroff


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("image", "out", "aarch64-tayf", "guest-init", "lab-init"):
        parser.add_argument(f"--{name}", type=Path, required=True)
    parser.add_argument("--qemu", default="qemu-system-aarch64")
    parser.add_argument("--qemu-data", type=Path)
    args = parser.parse_args()

    out = args.out.resolve()
    out.mkdir(mode=0o700)
    inner = out / "guest-initramfs.cpio"
    inner.write_bytes(build(args.guest_init.read_bytes()))
    board = out / "board.dtb"
    subprocess.run((sys.executable, "tools/make_board.py", "--image", args.image.resolve(),
                    "--initrd", inner, "--out", board),
                   cwd=ROOT, check=True, timeout=30)
    outer = out / "lab-initramfs.cpio"
    files = (
        ("dev", stat.S_IFDIR | 0o755, b"", (0, 0)),
        ("dev/console", stat.S_IFCHR | 0o600, b"", (5, 1)),
        ("dev/kvm", stat.S_IFCHR | 0o600, b"", (10, 232)),
        ("init", stat.S_IFREG | 0o755, args.lab_init.read_bytes(), (0, 0)),
        ("tayf", stat.S_IFREG | 0o755, args.aarch64_tayf.read_bytes(), (0, 0)),
        ("Image", stat.S_IFREG | 0o644, args.image.read_bytes(), (0, 0)),
        ("board.dtb", stat.S_IFREG | 0o644, board.read_bytes(), (0, 0)),
        ("guest-initramfs.cpio", stat.S_IFREG | 0o644, inner.read_bytes(), (0, 0)),
        ("TRAILER!!!", 0, b"", (0, 0)),
    )
    with outer.open("xb") as stream:
        for ino, (name, mode, data, device) in enumerate(files, 1):
            stream.write(entry(name, ino, mode, data, device))

    cmd = [args.qemu]
    if args.qemu_data:
        cmd += ["-L", str(args.qemu_data)]
    cmd += ["-machine", "virt,gic-version=3,virtualization=on", "-accel", "tcg",
            "-cpu", "max", "-m", "1024", "-smp", "1", "-nodefaults", "-nic", "none",
            "-display", "none", "-monitor", "none", "-serial", "stdio",
            "-kernel", str(args.image), "-initrd", str(outer), "-append",
            "console=ttyAMA0 panic=0"]
    log = out / "nested.log"
    with log.open("xb") as stdout, (out / "nested.err").open("xb") as stderr:
        try:
            process = subprocess.run(cmd, stdout=stdout, stderr=stderr, timeout=65,
                                     check=False)
        except subprocess.TimeoutExpired:
            parser.exit(1, f"SOFTWARE LAB timed out; see {log}\n")
    if process.returncode or not check(log.read_bytes()):
        parser.exit(1, f"SOFTWARE LAB failed; see {log}\n")
    print(f"SOFTWARE LAB passed (not native acceptance): {log}")


if __name__ == "__main__":
    sys.exit(main())

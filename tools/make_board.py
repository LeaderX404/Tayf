#!/usr/bin/env python3
"""Build Tayf's single-vCPU FDT using local files; this does not start a VM."""
import argparse
import os
from contextlib import ExitStack
import re
import stat
from pathlib import Path
import subprocess
import tempfile


_WORKER=Path(__file__).resolve().parents[1]/"build/tayf-kvm-board"
_PLANNER=_WORKER.with_name("tayf-kvm-plan")

def build(initrd):
    # Only split the u64 transport into exact u32 words; the native worker
    # validates the request and constructs the entire FDT.
    if initrd is None:
        fields=[0,0,0,0,0]
    else:
        start,end=initrd
        fields=[1,*divmod(start,1<<32),*divmod(end,1<<32)]
    if not _WORKER.is_file():
        raise ValueError("native board worker missing: make build/tayf-kvm-board BURHAN_SEED=...")
    try:
        p=subprocess.run([str(_WORKER)],input=",".join(map(str,fields))+"\n",
                         capture_output=True,text=True,timeout=5)
    except (OSError,subprocess.TimeoutExpired) as exc:
        raise ValueError("native board worker unavailable") from exc
    report=p.stdout.splitlines()
    if p.returncode or len(report)!=1 or len(report[0])>16384 or any(c not in "0123456789abcdef" for c in report[0]):
        raise ValueError("native board worker rejected")
    blob=bytes.fromhex(report[0])
    if blob[:4]!=b"\xd0\x0d\xfe\xed" or len(blob)<56 or int.from_bytes(blob[4:8],"big")!=len(blob):
        raise ValueError("native board response")
    return blob


def snapshot(fd):
    info = os.fstat(fd)
    if not stat.S_ISREG(info.st_mode) or info.st_size <= 0:
        raise ValueError("expected a nonempty regular input file")
    return info.st_size, info.st_mtime_ns, info.st_ctime_ns


def opened(stack, path, count):
    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC | os.O_NOCTTY)
    stack.callback(os.close, fd)
    before = snapshot(fd)
    header = os.pread(fd, count, 0)
    if len(header) != count:
        raise ValueError("incomplete input header")
    return fd, before, header


def plan(planner, image, tree, initrd):
    # File descriptors and hex transport only; the native worker validates
    # both headers and calculates the entire layout.
    sizes = (image[1][0], len(tree), initrd[1][0] if initrd else 0)
    wire = ",".join(map(str, sizes)) + "\n" + image[2].hex() + "\n" + tree[:40].hex() + "\n"
    result = subprocess.run([str(planner.resolve())], input=wire, capture_output=True,
                            text=True, timeout=5)
    keys = ["ram_base", "ram_bytes", "image_pc", "image_file_bytes",
            "image_reserved_bytes", "x0_dtb", "dtb_bytes", "x1", "x2", "x3"]
    if initrd:
        keys += ["initrd_start", "initrd_end"]
    rows = result.stdout.splitlines()
    if result.returncode or result.stderr or not result.stdout.endswith("\n") or len(rows) != len(keys):
        raise ValueError("native KVM planner rejected input")
    report = {}
    for key, row in zip(keys, rows):
        name, sep, value = row.partition("=")
        pattern = r"0x[0-9a-f]{8}" if key in (
            "ram_base", "image_pc", "x0_dtb", "initrd_start", "initrd_end") else r"0|[1-9][0-9]{0,9}"
        if name != key or not sep or not re.fullmatch(pattern, value):
            raise ValueError("invalid native KVM plan response")
        report[key] = int(value, 16 if value.startswith("0x") else 10)
    if (report["image_file_bytes"], report["dtb_bytes"]) != sizes[:2]:
        raise ValueError("native KVM plan input size mismatch")
    if initrd and report["initrd_end"] - report["initrd_start"] != sizes[2]:
        raise ValueError("native KVM plan initrd size mismatch")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--planner", type=Path, default=_PLANNER, help="native Burhan KVM planner executable")
    parser.add_argument("--image", type=Path, required=True)
    parser.add_argument("--initrd", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    # Keep the input descriptors open and check their snapshots before
    # publishing. All layout decisions and FDT bytes originate in Burhan.
    with ExitStack() as stack:
        image = opened(stack, args.image, 64)
        initrd = opened(stack, args.initrd, 0) if args.initrd is not None else None
        tree = build((0, 0) if initrd else None)
        first = plan(args.planner, image, tree, initrd)
        if initrd:
            tree = build((first["initrd_start"], first["initrd_end"]))
            if plan(args.planner, image, tree, initrd) != first:
                raise RuntimeError("DTB rewrite unexpectedly changed the boot layout")
        d = stack.enter_context(tempfile.TemporaryDirectory(prefix=".tayf-board-", dir=args.out.parent))
        temp_dtb = Path(d) / "board.dtb"
        temp_dtb.write_bytes(tree)
        for source in (image, initrd):
            if source and snapshot(source[0]) != source[1]:
                raise ValueError("input changed during board generation")
        os.link(temp_dtb, args.out)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        raise SystemExit(f"board DTB not generated: {exc}")

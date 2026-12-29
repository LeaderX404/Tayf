#!/usr/bin/env python3
"""Build Tayf's single-vCPU FDT using local files; this does not start a VM."""
import argparse
import os
from pathlib import Path
import subprocess
import tempfile


_WORKER=Path(__file__).resolve().parents[1]/"build/tayf-kvm-board"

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

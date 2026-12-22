#!/usr/bin/env python3
"""Run the native Tayf ARM64 Linux acceptance gate and preserve the evidence."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import subprocess
import sys

import native_host

ROOT = Path(__file__).resolve().parents[1]
MARKER = b"TAYF_LINUX_OK"


def marker_count(log):
    # Require a complete console line; tolerate only terminal CRLF translation.
    return sum(line in (MARKER, MARKER + b"\r") for line in log.split(b"\n")[:-1])


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def git(*args):
    return subprocess.check_output(("git", *args), cwd=ROOT, text=True).strip()


def require_clean():
    if git("status", "--porcelain", "--untracked-files=all"):
        raise ValueError("acceptance requires a clean Git checkout")
    return git("rev-parse", "HEAD")


def run_gate(image, out):
    out.mkdir(mode=0o700)
    receipt = {"schema": 2, "status": "error", "utc": datetime.now(timezone.utc).isoformat(),
               "host": {},
               "steps": {}, "sha256": {}}

    def step(name, command, timeout):
        with (out / f"{name}.stdout.log").open("xb") as stdout, \
             (out / f"{name}.stderr.log").open("xb") as stderr:
            try:
                result = subprocess.run(command, cwd=ROOT, stdout=stdout, stderr=stderr,
                                        timeout=timeout, check=False)
            except subprocess.TimeoutExpired:
                receipt["steps"][name] = {"timeout_seconds": timeout}
                raise ValueError(f"{name} timed out") from None
        receipt["steps"][name] = {"exit_code": result.returncode}
        if result.returncode:
            raise ValueError(f"{name} exited {result.returncode}; check its logs")

    rc = 1
    try:
        receipt["host"], blocked = native_host.assess()
        if blocked:
            raise NotImplementedError(blocked)
        receipt["commit"] = require_clean()
        initrd = out / "initramfs.cpio"
        board = out / "board.dtb"
        binary = ROOT / "build/tayf"
        step("native-tests", ("make", "-B", "test-arm64", "build/arm64-init"), 180)
        step("initramfs", (sys.executable, "tools/make_initramfs.py",
                           "--init", "build/arm64-init", "--out", initrd), 15)
        files = {"image": image, "initramfs": initrd, "tayf": binary}
        before = {name: digest(path) for name, path in files.items()}
        step("board", (sys.executable, "tools/make_board.py", "--image", image,
                       "--initrd", initrd, "--out", board), 30)
        before["dtb"] = digest(board)
        files["dtb"] = board
        receipt["sha256"] = before
        step("boot", (binary, "boot", image, board, initrd), 20)
        log = out / "boot.stdout.log"
        count = marker_count(log.read_bytes())
        receipt["linux_marker_count"] = count
        receipt["sha256"]["boot_log"] = digest(log)
        if count != 1:
            raise ValueError("expected exactly one complete PID 1 marker")
        if any(digest(path) != before[name] for name, path in files.items()):
            raise ValueError("boot inputs changed during the run")
        if require_clean() != receipt["commit"]:
            raise ValueError("source commit changed during the run")
        receipt["status"] = "pass"
        rc = 0
    except NotImplementedError as error:
        receipt.update(status="skipped", reason=str(error))
        rc = 77
    except (OSError, subprocess.CalledProcessError, ValueError) as error:
        receipt.update(status="fail", reason=str(error))
    finally:
        with (out / "receipt.json").open("x") as stream:
            json.dump(receipt, stream, indent=2, sort_keys=True)
            stream.write("\n")
    return rc


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--preflight", action="store_true",
                        help="inspect host readiness without building or starting a guest")
    parser.add_argument("--image", type=Path)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    if args.preflight:
        if args.image is not None or args.out is not None:
            parser.error("--preflight cannot be combined with --image or --out")
        host, blocked = native_host.assess()
        print(json.dumps({"status": "skipped" if blocked else "candidate",
                          "host": host, "reason": blocked}, indent=2, sort_keys=True))
        return 77 if blocked else 0
    if args.image is None or args.out is None:
        parser.error("--image and --out are required unless using --preflight")
    try:
        out = args.out.resolve()
        if out.is_relative_to(ROOT) and not out.is_relative_to(ROOT / "build"):
            raise ValueError("use a new evidence directory outside the checkout or under build/")
        rc = run_gate(args.image.resolve(), out)
    except (OSError, ValueError) as error:
        parser.exit(1, f"{error}\n")
    print(out / "receipt.json")
    return rc


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""Run the native Tayf ARM64 Linux acceptance gate and preserve the evidence."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import platform
import stat
import subprocess
import sys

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
    receipt = {"schema": 1, "status": "error", "utc": datetime.now(timezone.utc).isoformat(),
               "host": {"machine": platform.machine(), "kernel": platform.release()},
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
        if platform.system() != "Linux" or receipt["host"]["machine"] != "aarch64":
            raise NotImplementedError("requires a native Linux aarch64 host")
        kvm = Path("/dev/kvm")
        if (not kvm.exists() or not stat.S_ISCHR(kvm.stat().st_mode)
                or not os.access(kvm, os.R_OK | os.W_OK)):
            raise NotImplementedError("requires read/write access to /dev/kvm")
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
    parser.add_argument("--image", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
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

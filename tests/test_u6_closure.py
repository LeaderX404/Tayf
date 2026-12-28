"""Acceptance plumbing regressions; these fixtures are not real boot receipts."""
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
NONCE = "a" * 32


class ClosureGate(unittest.TestCase):
    def command(self, **values):
        args = ["make", "--no-print-directory", "-n", "test-u6-closure", f"U6_NONCE={NONCE}"]
        # Avoid picking up external acceptance input from a caller's environment.
        for name in ("RV_BOOT", "ARM_BOOT", "RV_PID1", "ARM_PID1", "QEMU_USER",
                     "QEMU_RV_SYSTEM", "QEMU_ARM_SYSTEM", "U6_COMPETITORS"):
            args.append(f"{name}={values.get(name, '')}")
        env = {k: v for k, v in os.environ.items() if k not in ("MAKEFLAGS", "MFLAGS", "MAKELEVEL")}
        line = subprocess.check_output(args, cwd=ROOT, text=True, env=env).strip()
        parts = shlex.split(line)
        return [sys.executable, *parts[parts.index("python3") + 1:]]

    def run_gate(self, **values):
        cmd = self.command(**values)
        r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True,
                           env={**os.environ, "PYTHONPATH": str(ROOT)}, timeout=10)
        self.assertTrue(r.stdout, r.stderr)
        return r.returncode, json.loads(r.stdout)

    def test_no_inputs_are_blocked_not_failed(self):
        code, report = self.run_gate()
        self.assertEqual((code, report["status"]), (77, "open"))
        self.assertEqual(len(report["gates"]), 12)
        self.assertEqual({g["status"] for g in report["gates"].values()}, {"blocked"})

    def test_explicit_invalid_receipt_fails_but_unset_ones_stay_blocked(self):
        with tempfile.TemporaryDirectory() as d:
            code, report = self.run_gate(RV_BOOT=d)
        self.assertEqual((code, report["status"]), (1, "open"))
        self.assertEqual(report["gates"]["native-rv-devices"]["status"], "failed")
        self.assertEqual(report["gates"]["native-arm-devices"]["status"], "blocked")
        self.assertEqual(report["gates"]["qemu-user"]["status"], "blocked")

    def test_native_inputs_are_forwarded_independently(self):
        cmd = self.command(ARM_BOOT="/tmp/arm receipt", RV_PID1="/tmp/rv pid1")
        self.assertIn("--native-arm", cmd)
        self.assertIn("/tmp/arm receipt", cmd)
        self.assertIn("--pid1-rv", cmd)
        self.assertIn("/tmp/rv pid1", cmd)
        self.assertNotIn("--native-rv", cmd)


if __name__ == "__main__":
    unittest.main()

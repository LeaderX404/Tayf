"""Checkpoint equivalence and rejection tests; not Linux-boot certificates."""
import json
import struct
import tempfile
import unittest
from unittest.mock import patch
import zipfile
from pathlib import Path

from universal.a64_linux import Machine as ARM
from universal.rv64_linux import Machine as RV
from universal.native_boot import run
from universal.native_checkpoint import (write_checkpoint, read_checkpoint,
                                         machine_state, canonical, fingerprint)
from universal.virtio_net import Net


class NativeCheckpoint(unittest.TestCase):
    identity = {"fixture": "checkpoint-equivalence"}

    def test_evidence_worker_is_bound_to_checkpoint_identity(self):
        root = Path(__file__).resolve().parents[1]
        before = fingerprint(root)
        original = Path.read_bytes
        for changed in ("build/tayf-linux-evidence", "أصلي/بوابة-دليل-لينكس.برهان",
                        "tools/linux_burhan.py","build/tayf-linux-device-evidence",
                        "أصلي/بوابة-دليل-أجهزة-لينكس.برهان","أصلي/قطاع-ضيف-لينكس.برهان",
                        "tools/native_device_evidence.py"):
            def modified(path):
                return original(path) + (b"changed" if path == root / changed else b"")
            with patch.object(Path,"read_bytes",modified):
                self.assertNotEqual(fingerprint(root),before,changed)

    def machine(self, arch, budget):
        m = (ARM if arch == "aarch64" else RV)(ram_base=0, ram_size=8192,
                                                 disk=bytes(1024), budget=budget)
        if arch == "aarch64":
            m.mem.load(0, struct.pack("<II", 0x91000421, 0x17ffffff))
            m.el = 0
            m.sys["cntv_cval"] = 500
            m.gic.enabled = 1 << 27
        else:
            m.mem.load(0, struct.pack("<II", 0x00108093, 0xffdff06f))
            m.mode = 0
            m.mtimecmp = 500
            m.plic.enable = 2
        m.net.connect(Net(bytearray(4096)))
        m.net.receive(bytes(range(60)))
        m.net.peer.receive(bytes(reversed(range(60))))
        m.net.total_tx = 4
        m.block.disk[512:520] = b"snapshot"
        m.block.total_reads = 2
        m.uart.output.extend(b"guest serial\n")
        m.uart.regs[4] = 31
        m.mem.access(0x1000, 8, 0x1234)
        m.reservation = (0x1000, 8)
        return m

    @staticmethod
    def runner_state(receipt):
        return {"user_steps": receipt["user_steps"],
                "recent_pc": [int(x, 16) for x in receipt["recent_pc"]],
                "last_serial_size": 0}

    def test_uninterrupted_equals_resumed_both_architectures(self):
        for arch in ("riscv64", "aarch64"):
            with self.subTest(arch=arch), tempfile.TemporaryDirectory() as d:
                p = Path(d) / "checkpoint.zip"
                direct = self.machine(arch, 40)
                a = run(direct, arch)
                split = self.machine(arch, 16)
                writes = []
                def save(m, r):
                    write_checkpoint(p, m, arch, self.identity, r, 3)
                    writes.append(m.steps)
                b = run(split, arch, checkpoint=save, checkpoint_interval=7)
                self.assertEqual(writes, [7, 14, 16])
                self.assertEqual(b["user_steps"], 16)
                resumed = self.machine(arch, 40)
                state, matches = read_checkpoint(p, resumed, arch, self.identity)
                self.assertEqual((resumed.steps, matches), (16, 3))
                c = run(resumed, arch, resume=state)
                self.assertEqual(a, c)
                self.assertEqual(a["user_steps"], 40)
                self.assertEqual(direct.ram, resumed.ram)
                self.assertEqual(direct.block.disk, resumed.block.disk)
                self.assertEqual(canonical(machine_state(direct, arch, self.runner_state(a), 3)),
                                 canonical(machine_state(resumed, arch, self.runner_state(c), 3)))
                self.assertEqual(list(Path(d).iterdir()), [p])

    def test_identity_and_budget_mismatch_rejected(self):
        arch = "aarch64"
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "checkpoint.zip"
            m = self.machine(arch, 10)
            run(m, arch, checkpoint=lambda m,r:write_checkpoint(p,m,arch,self.identity,r),
                checkpoint_interval=10)
            with self.assertRaisesRegex(ValueError, "identity"):
                read_checkpoint(p, self.machine(arch, 20), arch, {"fixture": "wrong"})
            with self.assertRaisesRegex(ValueError, "larger step budget"):
                read_checkpoint(p, self.machine(arch, 10), arch, self.identity)

    def test_corrupted_member_with_valid_zip_crc_rejected(self):
        arch = "riscv64"
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "checkpoint.zip"
            bad = Path(d) / "damaged.zip"
            m = self.machine(arch, 10)
            run(m, arch, checkpoint=lambda m,r:write_checkpoint(p,m,arch,self.identity,r),
                checkpoint_interval=10)
            with zipfile.ZipFile(p) as src, zipfile.ZipFile(bad, "w") as dst:
                for member in src.namelist():
                    data = src.read(member)
                    if member == "ram.bin":
                        data = bytes([data[0] ^ 1]) + data[1:]
                    dst.writestr(member, data)
            with self.assertRaisesRegex(ValueError, "memory digest"):
                read_checkpoint(bad, self.machine(arch, 20), arch, self.identity)

    def test_stopped_guest_checkpoint_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            m = self.machine("aarch64", 10)
            m.stopped = True
            with self.assertRaisesRegex(ValueError, "stopped"):
                write_checkpoint(Path(d)/"bad.zip", m, "aarch64", self.identity,
                                 {"user_steps":0,"recent_pc":[],"last_serial_size":0})


if __name__ == "__main__":
    unittest.main()

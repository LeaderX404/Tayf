import json
import os
from pathlib import Path
import stat
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import linux_gate
import linux_tcg_lab
import make_initramfs
import native_host


def minimal_elf(program_type=1):
    ident = b"\x7fELF\x02\x01\x01" + bytes(9)
    header = struct.pack("<HHIQQQIHHHHHH", 2, 183, 1, 0, 64, 0, 0, 64, 56, 1, 0, 0, 0)
    ph = struct.pack("<IIQQQQQQ", program_type, 5, 0, 0, 0, 120, 120, 4096)
    return ident + header + ph


def parse_newc(blob):
    entries = {}
    pos = 0
    while pos < len(blob):
        if blob[pos:pos + 6] != b"070701":
            raise AssertionError("archive entry has invalid magic")
        fields = [
            int(blob[i:i+8], 16) for i in range(pos + 6, pos + 110, 8)
        ]
        mode, size, major, minor, length = (fields[i] for i in (1, 6, 9, 10, 11))
        name = blob[pos + 110:pos + 110 + length]
        if not name.endswith(b"\0"):
            raise AssertionError("unterminated name")
        data = (pos + 110 + length + 3) & ~3
        entries[name[:-1]] = (mode, (major, minor), blob[data:data + size])
        pos = (data + size + 3) & ~3
    if pos != len(blob) or next(reversed(entries)) != b"TRAILER!!!":
        raise AssertionError("invalid archive end")
    return entries


class LinuxGateTests(unittest.TestCase):
    def test_newc_contents_and_determinism(self):
        init = minimal_elf()
        archive = make_initramfs.build(init)
        self.assertEqual(archive, make_initramfs.build(init))
        self.assertEqual(parse_newc(archive), {
            b"dev": (stat.S_IFDIR | 0o755, (0, 0), b""),
            b"dev/console": (stat.S_IFCHR | 0o600, (5, 1), b""),
            b"dev/kmsg": (stat.S_IFCHR | 0o600, (1, 11), b""),
            b"init": (stat.S_IFREG | 0o755, (0, 0), init),
            b"TRAILER!!!": (0, (0, 0), b""),
        })

    def test_refuses_truncated_foreign_and_dynamic_init(self):
        foreign = bytearray(minimal_elf())
        foreign[18] = 62
        for init in (b"", minimal_elf()[:-1], foreign, minimal_elf(3), minimal_elf(2)):
            with self.subTest(init=init), self.assertRaises(ValueError):
                make_initramfs.build(init)

    def test_archive_cli_does_not_overwrite(self):
        with tempfile.TemporaryDirectory() as tmp:
            init, out = (Path(tmp) / name for name in ("init", "initramfs.cpio"))
            init.write_bytes(minimal_elf())
            command = (sys.executable, ROOT / "tools/make_initramfs.py",
                       "--init", init, "--out", out)
            subprocess.run(command, check=True)
            archive = out.read_bytes()
            failure = subprocess.run(command, capture_output=True)
            self.assertNotEqual(failure.returncode, 0)
            self.assertEqual(out.read_bytes(), archive)

    def test_marker_must_be_a_complete_line(self):
        for log in (b"", b"TAYF_LINUX_OK", b"prefix TAYF_LINUX_OK\n",
                    b"TAYF_LINUX_OK \n", b"TAYF_LINUX_OK\r\r\n"):
            self.assertEqual(linux_gate.marker_count(log), 0)
        self.assertEqual(linux_gate.marker_count(b"console\r\nTAYF_LINUX_OK\r\n"), 1)
        self.assertEqual(linux_gate.marker_count(b"TAYF_LINUX_OK\nTAYF_LINUX_OK\n"), 2)

    def test_nested_log_requires_order_and_inner_poweroff(self):
        markers = linux_tcg_lab.EXPECTED
        boot = b"[time] reboot: Power down"
        lines = markers[:6] + (boot,) + markers[6:]
        self.assertTrue(linux_tcg_lab.check(b"\n".join(lines)))
        self.assertFalse(linux_tcg_lab.check(b"\n".join(markers + (boot,))))
        self.assertFalse(linux_tcg_lab.check(b"\n".join(lines[::-1])))
        self.assertFalse(linux_tcg_lab.check(b"\n".join(lines + (markers[5],))))

    def test_emulated_arm_host_is_rejected_before_opening_kvm(self):
        with patch.object(native_host.platform, "system", return_value="Linux"), \
             patch.object(native_host.platform, "machine", return_value="aarch64"), \
             patch.object(native_host, "host_field", side_effect=["linux,dummy-virt", None]), \
             patch.object(native_host, "detect_vm", return_value=None), \
             patch.object(native_host.os, "open") as open_kvm:
            host, reason = native_host.assess()
            self.assertEqual(host["board_model"], "linux,dummy-virt")
            self.assertIn("emulated", reason)
            open_kvm.assert_not_called()

    def test_kvm_device_without_access_is_rejected(self):
        with patch.object(native_host.platform, "system", return_value="Linux"), \
             patch.object(native_host.platform, "machine", return_value="aarch64"), \
             patch.object(native_host, "host_field", return_value="Example GICv3 Board"), \
             patch.object(native_host, "detect_vm", return_value="none"), \
             patch.object(native_host, "KVM", Path("/dev/null")), \
             patch.object(native_host.os, "open", side_effect=PermissionError(13, "Denied")):
            _, reason = native_host.assess()
            self.assertIn("Denied", reason)

    def test_version_ioctl_is_required_and_closes_fd(self):
        with patch.object(native_host.platform, "system", return_value="Linux"), \
             patch.object(native_host.platform, "machine", return_value="aarch64"), \
             patch.object(native_host, "host_field", return_value="Example GICv3 Board"), \
             patch.object(native_host, "detect_vm", return_value="none"), \
             patch.object(native_host, "KVM", Path("/dev/null")), \
             patch("fcntl.ioctl", return_value=12) as ioctl, \
             patch.object(native_host.os, "close", wraps=os.close) as close:
            host, reason = native_host.assess()
            self.assertIsNone(reason)
            self.assertEqual(host["kvm_api_version"], 12)
            fd = ioctl.call_args.args[0]
            ioctl.assert_called_once_with(fd, native_host.KVM_GET_API_VERSION, 0)
            close.assert_called_once_with(fd)
        with self.assertRaises(OSError):
            os.fstat(fd)

    def test_unsupported_host_cannot_boot_or_pass(self):
        with tempfile.TemporaryDirectory() as tmp, \
             patch.object(native_host.platform, "machine", return_value="x86_64"), \
             patch.object(linux_gate.subprocess, "run") as run:
            out = Path(tmp) / "evidence"
            self.assertEqual(linux_gate.run_gate(Path("/missing-image"), out), 77)
            run.assert_not_called()
            receipt = json.loads((out / "receipt.json").read_text())
            self.assertEqual(receipt["status"], "skipped")
            self.assertEqual(receipt["steps"], {})
            self.assertEqual(os.stat(out).st_mode & 0o777, 0o700)
            with self.assertRaises(FileExistsError):
                linux_gate.run_gate(Path("/missing-image"), out)


if __name__ == "__main__":
    unittest.main()

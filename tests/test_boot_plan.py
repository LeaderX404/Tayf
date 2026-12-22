from pathlib import Path
import os
import struct
import subprocess
import tempfile
import unittest


def header(offset=0x80000, effective=0x300000, flags=2, magic=0x644D5241):
    return struct.pack("<II6QII", 0, 0, offset, effective, flags, 0, 0, 0, magic, 0)


def fdt(*, tree_at=56, strings_at=72, tree_bytes=16, strings_bytes=0,
        total=72, reserve_at=40, version=17):
    # Empty root: FDT_BEGIN_NODE, empty name, FDT_END_NODE, FDT_END.
    return (struct.pack(">10I", 0xD00DFEED, total, tree_at, strings_at,
                        reserve_at, version, 16, 0, strings_bytes, tree_bytes)
            + bytes(16) + struct.pack(">4I", 1, 0, 2, 9))


class BootPlanner(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.img, self.dtb, self.initrd = [Path(d.name) / v for v in ("Image", "board.dtb", "initrd")]
        self.img.write_bytes(header())
        self.dtb.write_bytes(fdt())
        self.initrd.write_bytes(b"test")

    def run_plan(self, *extra):
        return subprocess.run(["./build/tayf", "plan", self.img, self.dtb, *extra],
                              capture_output=True, text=True, timeout=2)

    def accept(self, *args):
        p = self.run_plan(*args)
        self.assertEqual((p.returncode, p.stderr), (0, ""))
        return dict(line.split("=", 1) for line in p.stdout.splitlines())

    def reject(self, reason, *args):
        p = self.run_plan(*args)
        self.assertEqual((p.returncode, p.stdout), (1, ""))
        self.assertIn(reason, p.stderr)

    def test_pc_and_registers_and_initrd(self):
        plan = self.accept(self.initrd)
        self.assertEqual(plan["image_pc"], "0x40080000")
        self.assertEqual(plan["x0_dtb"], "0x40400000")
        self.assertEqual([plan[f"x{i}"] for i in range(1, 4)], ["0"] * 3)
        self.assertEqual(plan["initrd_start"], "0x40600000")
        self.assertEqual(plan["initrd_end"], "0x40600004")
        self.assertNotIn("initrd_start", self.accept())

    def test_stage_copies_real_bytes_and_keeps_zero_fill(self):
        self.img.write_bytes(header() + b"tail")
        for extra in ([], [self.initrd]):
            p = subprocess.run(["./build/test-stage", self.img, self.dtb, *extra],
                               capture_output=True, text=True, timeout=3)
            self.assertEqual((p.returncode, p.stdout, p.stderr), (0, "", ""))
            p = subprocess.run(["./build/tayf", "stage", self.img, self.dtb, *extra],
                               capture_output=True, text=True, timeout=3)
            self.assertEqual((p.returncode, p.stdout, p.stderr), (0, "TAYF_FILES_STAGED\n", ""))

    def test_stage_invalid_layout_is_not_reported_as_success(self):
        self.dtb.write_bytes(fdt(strings_bytes=9))
        p = subprocess.run(["./build/tayf", "stage", self.img, self.dtb, self.initrd],
                           capture_output=True, text=True, timeout=3)
        self.assertEqual((p.returncode, p.stdout), (1, ""))
        self.assertIn("invalid DTB", p.stderr)

    def test_padded_image_reserves_file_extent(self):
        with self.img.open("r+b") as stream:
            stream.truncate(0x410000)
        self.assertEqual(self.accept()["x0_dtb"], "0x40600000")

    def test_bad_magic_legacy_big_endian_and_unknown_flags(self):
        for data, expected in [(header(magic=0), "raw arm64"), (header(effective=0), "size or flags"),
                               (header(flags=3), "size or flags"), (header(flags=0x10), "size or flags")]:
            self.img.write_bytes(data)
            self.reject(expected)

    def test_out_of_range_alignment_and_arithmetic(self):
        for data, reason in [(header(offset=2), "text_offset"), (header(offset=2**64-4), "text_offset"),
                             (header(effective=2**64-1), "Image does not fit"),
                             (header(offset=0, effective=0x10000000), "DTB does not fit")]:
            self.img.write_bytes(data)
            self.reject(reason)

    def test_invalid_dtb_headers(self):
        for data in (fdt(version=16), fdt(total=73), fdt(reserve_at=44),
                     fdt(tree_bytes=20), fdt(strings_at=55), fdt(strings_bytes=1),
                     fdt(tree_at=0xFFFFFFFC), fdt(total=0x200001) + bytes(0x200001-72)):
            self.dtb.write_bytes(data)
            self.reject("invalid DTB")

    def test_initrd_must_fit(self):
        with self.initrd.open("r+b") as stream:
            stream.truncate(0x10000000)
        self.reject("initrd does not fit", self.initrd)

    def test_truncated_and_non_regular_inputs(self):
        self.img.write_bytes(bytes(63))
        self.reject("complete header")
        self.img.unlink()
        os.mkfifo(self.img)
        self.reject("regular file")


if __name__ == "__main__":
    unittest.main()

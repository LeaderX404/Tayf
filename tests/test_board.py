from pathlib import Path
import struct
import os
import subprocess
import sys
import tempfile
import unittest
from test_boot_plan import header


def parse(blob):
    magic, total, pos, strings, reserve, version, compat, cpu, namesz, treesz = struct.unpack_from(">10I", blob)
    assert (magic, total, version, compat, cpu) == (0xD00DFEED, len(blob), 17, 16, 0)
    assert strings + namesz == len(blob) and pos + treesz == strings
    assert blob[reserve:pos] == bytes(16)
    tree_end = pos + treesz
    nodes, stack = {}, []
    while pos < tree_end:
        token, = struct.unpack_from(">I", blob, pos)
        pos += 4
        if token == 1:
            end = blob.index(0, pos, tree_end)
            stack.append(blob[pos:end].decode())
            pos = (end + 4) & ~3
            path = "/".join(stack) or "/"
            assert path not in nodes
            nodes[path] = {}
        elif token == 2:
            stack.pop()
        elif token == 3:
            size, offset = struct.unpack_from(">II", blob, pos)
            pos += 8
            key_start = strings + offset
            key = blob[key_start:blob.index(0, key_start)].decode()
            nodes["/".join(stack) or "/"][key] = blob[pos:pos + size]
            pos = (pos + size + 3) & ~3
        elif token == 9:
            assert not stack and pos == tree_end
            return nodes
        else:
            raise AssertionError(token)
    raise AssertionError("FDT_END missing")


class Board(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        root = Path(scratch.name)
        self.image, self.initrd, self.out = (root / n for n in ("Image", "initrd", "out.dtb"))
        self.image.write_bytes(header())
        self.initrd.write_bytes(b"initrd contents")

    def generate(self, *additional):
        return subprocess.run([sys.executable, "tools/make_board.py", "--image", self.image,
                               "--out", self.out, *additional], capture_output=True, timeout=10)

    def test_machine_description_and_staging(self):
        p = self.generate()
        self.assertEqual(p.returncode, 0, p.stderr)
        tree = parse(self.out.read_bytes())
        self.assertEqual(tree["/memory@40000000"]["reg"], struct.pack(">QQ", 0x40000000, 0x10000000))
        self.assertEqual(tree["/cpus/cpu@0"]["reg"], bytes(4))
        self.assertEqual(tree["/psci"]["method"], b"hvc\0")
        self.assertEqual(tree["/"]["interrupt-parent"], tree["/interrupt-controller@8000000"]["phandle"])
        self.assertEqual(tree["/serial@9000000"]["compatible"], b"ns16550a\0")
        self.assertNotIn("linux,initrd-start", tree["/chosen"])
        p = subprocess.run(["build/tayf", "stage", self.image, self.out], capture_output=True, timeout=4)
        self.assertEqual((p.returncode, p.stdout), (0, b"TAYF_FILES_STAGED\n"), p.stderr)

    def test_initrd_bounds_match_live_plan(self):
        p = self.generate("--initrd", self.initrd)
        self.assertEqual(p.returncode, 0, p.stderr)
        chosen = parse(self.out.read_bytes())["/chosen"]
        layout = dict(line.split("=", 1) for line in
                      subprocess.check_output(["build/tayf", "plan", self.image, self.out, self.initrd],
                                              text=True, timeout=5).splitlines())
        start = int.from_bytes(chosen["linux,initrd-start"], "big")
        end = int.from_bytes(chosen["linux,initrd-end"], "big")
        self.assertEqual((start, end), (int(layout["initrd_start"], 0), int(layout["initrd_end"], 0)))
        self.assertEqual(end - start, self.initrd.stat().st_size)

    def test_determinism_and_no_overwrite(self):
        self.assertEqual(self.generate().returncode, 0)
        prior = self.out.read_bytes()
        self.assertNotEqual(self.generate().returncode, 0)
        self.assertEqual(self.out.read_bytes(), prior)
        self.out.unlink()
        self.assertEqual(self.generate().returncode, 0)
        self.assertEqual(self.out.read_bytes(), prior)

    def test_wrong_image_never_creates_output(self):
        self.image.write_bytes(header(magic=0))
        self.assertNotEqual(self.generate().returncode, 0)
        self.assertFalse(self.out.exists())

    def test_missing_planner_never_falls_back_to_c(self):
        p = self.generate("--planner", self.out.parent / "missing-planner")
        self.assertNotEqual(p.returncode, 0)
        self.assertFalse(self.out.exists())

    def test_invalid_inputs_fail_closed(self):
        self.initrd.write_bytes(b"")
        self.assertNotEqual(self.generate("--initrd", self.initrd).returncode, 0)
        self.assertFalse(self.out.exists())
        self.image.write_bytes(bytes(63))
        self.assertNotEqual(self.generate().returncode, 0)
        self.assertFalse(self.out.exists())
        self.image.unlink()
        os.mkfifo(self.image)
        self.assertNotEqual(self.generate().returncode, 0)
        self.assertFalse(self.out.exists())


if __name__ == "__main__":
    unittest.main()

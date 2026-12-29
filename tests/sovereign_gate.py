"""Opt-in reproducible integration gate: trusted Burhan seed + pinned Rukn source."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile
from x86_boot_reference import Machine, Trap
from universal.accelerators import GPU, NPU, iksir_q8_fixture
from burhan_oracle import SEED_SHA256

SOURCE_BLOB = "5f03f9111544ad83aa761138b814f6131091bda9"
IMAGE_SHA256 = "9a89fc7a4e4ee4f4354b6daeb916ec6e2a2d3ceafe89ae350e716830041d1e5e"
MARKER = b"RUKN K0 PM32\r\n"
ORACLE = Path(__file__).resolve().parent / "fixtures/iksir-q8-oracle.برهان"


def require(condition, description):
    if not condition:
        raise SystemExit(description)


def build(seed, filename, output):
    subprocess.run((seed, "--check", filename), check=True, timeout=30)
    subprocess.run((seed, filename, "-o", output), check=True, timeout=30)


def verify_boot(image):
    m = Machine(image)
    require(m.run() == MARKER and m.cr0 & 1 and m.selectors[1] == 8
            and m.segments[1].wide and m.halted, "Rukn K0 boot gate failed")
    # Mutate a byte in the real guest message: the output must follow the bytes.
    require(image.count(MARKER) == 1, "unexpected marker placement")
    altered = image.replace(MARKER, b"X" + MARKER[1:])
    require(Machine(altered).run() == b"X" + MARKER[1:], "serial not guest-derived")
    # Mutate OR EAX,1 -> OR EAX,0, which prevents entering protected mode.
    insn = b"\x66\x83\xc8\x01"
    require(image[:512].count(insn) == 1, "unexpected PE instruction")
    altered = image[:512].replace(insn, insn[:-1]+b"\x00") + image[512:]
    try:
        Machine(altered).run()
    except Trap:
        pass
    else:
        raise SystemExit("corrupt PE transition accepted")
    return m.report()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--seed", type=Path, required=True)
    p.add_argument("--rukn-builder", type=Path, required=True)
    args = p.parse_args()
    seed, builder = args.seed.resolve(strict=True), args.rukn_builder.resolve(strict=True)
    require(hashlib.sha256(seed.read_bytes()).hexdigest() == SEED_SHA256, "unrecognized Burhan seed")
    source = builder.read_bytes()
    require(hashlib.sha1(b"blob " + str(len(source)).encode() + b"\0" + source).hexdigest() == SOURCE_BLOB,
            "unrecognized Rukn K0 builder")
    with tempfile.TemporaryDirectory(prefix="tayf-sovereign-") as tmp:
        root = Path(tmp)
        source_path, executable, image_path = root/"build-k0.burhan", root/"build-k0", root/"rukn.img"
        source_path.write_bytes(source)
        build(seed, source_path, executable)
        subprocess.run((executable, image_path), check=True, timeout=30)
        image = image_path.read_bytes()
        require(hashlib.sha256(image).hexdigest() == IMAGE_SHA256, "Rukn image digest mismatch")
        report = verify_boot(image)
        oracle = root/"oracle"
        build(seed, ORACLE, oracle)
        expected = tuple(map(int,subprocess.check_output((oracle,),text=True,timeout=10).splitlines()))
    require(len(expected) == 33,"wrong oracle row count")
    w,x = iksir_q8_fixture(33,65)
    gpu, npu = GPU(32).gemv(w,x,33,65), NPU(16).gemv(w,x,33,65)
    require(gpu.values == npu.values == expected, "Iksir Q8 accumulator parity mismatch")
    print(json.dumps({"schema":"tayf.sovereign.gate.v1","rukn":report,
                      "image_sha256":IMAGE_SHA256,"negative_boot_checks":2,
                      "iksir_q8":{"rows":33,"cols":65,"macs_per_backend":2145,
                                  "gpu_rows_match":33,"npu_rows_match":33,
                                  "gpu_issue_steps":gpu.issue_steps,"gpu_idle_slots":gpu.idle_slots,
                                  "npu_logical_ticks":npu.issue_steps,"npu_idle_slots":npu.idle_slots,
                                  "accumulators":expected}}, sort_keys=True))


if __name__ == "__main__":
    main()

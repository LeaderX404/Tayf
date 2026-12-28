"""Opt-in differential gate against the pinned native Burhan RV32I emulator."""
import argparse
import hashlib
from pathlib import Path
import subprocess
import tempfile

from universal.rv32 import Trap
from rv32_reference import Machine
from rv32_fixtures import alu_vectors

REF = "cdadecf1bc124ecdddf6f28470899af624535706"
SEED_SHA256 = "16d627c60867ff7ec81e03c5dedc99fb6000cf25a22d0ee1bfc8cb3b3978dcae"
ORACLE_SHA256 = "9b990cf93348c69e64ed6aeeaddeee735cedbaa91a5ec8edd52853e999074ee7"
CORPUS = {
    "00.in": "669147cbeba8ecdaccba6fad8dae780ccdae1b2f",
    "00.out": "a8a390420b0b474e7a7d0139cb639d2dcfca9d6d",
    "01.in": "636b1eef8a9a90dd995d53d3bc0dbe8615344c8f",
    "02.in": "242d3da3570ec24ecbcebcc3f6cc87fecc0204f7",
    "03.in": "10e426f97d0ebd981025f7c4695f2f7fe60f5777",
    "04.in": "0b651321b5a631471375e08a2f6a44a9a2968b16",
    "05.in": "12baeafb114d5e7cfb9b65aea90bf615e0474c0f",
    "06.in": "f9cc22895242fb4ce4f9bf14ccd2209cbe15b92f",
    "06.out": "2c556768dbf97ffb5e1ab610aa5e7f92c9ac3d48",
    "07.in": "59a5598d16daece97e86816738feb5c83f275277",
    "07.out": "2c556768dbf97ffb5e1ab610aa5e7f92c9ac3d48",
    "08.in": "9da849b6e90a986d515b2d096313474acb52f5d3",
    "08.out": "e793e4368a0563fbf97c678904a091cac6709a9b",
    "09.in": "a7be17f06e0488dff8365b53f2929b603f438a91",
    "10.in": "5e3f05e75aab626196f775c9a151d2261b0e62d2",
    "مرحبا.in": "4f9626e38cceb15f706a4a0c733a6bb65966d55d",
    "مرحبا.out": "482caad6579a51eb8bc158f15d0b3ae7fe856316",
}
VALID = ("00", "06", "07", "08", "مرحبا")


def checked(path, sha, git_blob=False):
    data = path.read_bytes()
    actual = (hashlib.sha1(b"blob " + str(len(data)).encode() + b"\0" + data).hexdigest()
              if git_blob else hashlib.sha256(data).hexdigest())
    if actual != sha:
        raise SystemExit(f"unexpected pinned artifact digest: {path}")
    return data


def parse_result(data):
    lines = data.decode("ascii").splitlines()
    if len(lines) != 3:
        raise ValueError("invalid oracle output")
    return int(lines[0]), bytes.fromhex(lines[1]), bytes.fromhex(lines[2])


def transport(blob, stdin=b""):
    return blob.hex().encode() + b"\n" + stdin.hex().encode() + b"\n"


def compare(binary, payload, expected=None, reject=False):
    outcome = subprocess.run((binary,), input=payload, capture_output=True, timeout=30)
    lines = payload.decode("ascii").splitlines()
    try:
        actual = Machine(bytes.fromhex(lines[0]), bytes.fromhex(lines[1])).run()
    except Trap:
        if reject and outcome.returncode == 1:
            return
        raise
    if reject or outcome.returncode != 0:
        raise ValueError(f"acceptance mismatch: Burhan exit={outcome.returncode}")
    reference = parse_result(outcome.stdout)
    if actual != reference or (expected is not None and actual != expected):
        raise ValueError("guest status/stdout/stderr parity mismatch")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--burhan-root", required=True, type=Path)
    root = parser.parse_args().burhan_root.resolve(strict=True)
    seed = root / "لينكس/إكس86_64/بذرة1"
    source = root / "ريسك_في/محاكي.برهان"
    corpus = root / "اختبارات/أصلي/ريسك32-محاكي"
    checked(seed, SEED_SHA256)
    checked(source, ORACLE_SHA256)
    artifacts = {name: checked(corpus / name, sha, git_blob=True) for name, sha in CORPUS.items()}
    with tempfile.TemporaryDirectory(prefix="tayf-rv32-burhan-") as tmp:
        binary = Path(tmp) / "oracle"
        subprocess.run((seed, "--check", source), check=True, timeout=30)
        subprocess.run((seed, source, "-o", binary), check=True, timeout=30)
        for name, payload in artifacts.items():
            if not name.endswith(".in"):
                continue
            key = name[:-3]
            expected = parse_result(artifacts[key + ".out"]) if key in VALID else None
            compare(binary, payload, expected, reject=key not in VALID)
        print("TAYF_RV32_BURHAN_CORPUS=12/12 (5 acceptance, 7 rejection)")
        vectors = list(alu_vectors())
        for blob in vectors:
            compare(binary, transport(blob))
        print(f"TAYF_RV32_BURHAN_ALU={len(vectors)}/{len(vectors)}")


if __name__ == "__main__":
    main()

"""Qualify the raw native RV32I/M ELF runner with real files and OS exit status."""
import argparse
import random
import struct
import subprocess
import tempfile
from pathlib import Path

from rv32_reference import Machine
from universal.rv32 import Trap, MAX_ELF, MAX_IO, MAX_MAPPED
from rv32_fixtures import CODE, DATA, EXIT, alu_vectors, b, elf, i, j, li, r, s, u
from rv32_burhan import CORPUS, VALID, checked, parse_result

def result_program(words, addr=DATA):
    return elf((*words, u(8,addr), s(8,7,0), i(10,0,1), u(11,addr),
                i(12,0,4), i(17,0,64), 0x73, *EXIT))

def patch(blob, offset, val):
    a=bytearray(blob)
    a[offset:offset+len(val)]=val
    return bytes(a)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--binary",required=True,type=Path)
    p.add_argument("--burhan-root",required=True,type=Path)
    args=p.parse_args()
    exe=args.binary.resolve(strict=True)
    corpus=args.burhan_root/"اختبارات/أصلي/ريسك32-محاكي"
    rng=random.Random(0x52563332)
    with tempfile.TemporaryDirectory(prefix="tayf-native-rv32-") as d:
        guest=Path(d)/"ضيف.elf"
        inp=Path(d)/"دخل"
        passed=0
        def compare(blob, stdin=b"", enable_m=False, budget=2000, expected=None, reject=None):
            nonlocal passed
            guest.write_bytes(blob)
            inp.write_bytes(stdin)
            legacy=None
            try:
                legacy=Machine(blob,stdin,enable_m=enable_m).run(budget)
            except Trap:
                pass
            if reject is not None:
                assert (legacy is None)==reject,(passed,legacy)
            if expected is not None:assert legacy==expected,(passed,legacy,expected)
            a=subprocess.run([exe,"--steps",str(budget),"--isa",
                              "rv32im" if enable_m else "rv32i",guest,
                              "--stdin",inp],capture_output=True,timeout=10)
            native=(a.returncode,a.stdout,a.stderr)
            if legacy is None:
                assert a.returncode==125 and not a.stdout and a.stderr.startswith(b"tayf-rv32:"),(passed,native)
            else:
                assert native==legacy,(passed,native,legacy)
            passed+=1
        for blob in alu_vectors():compare(blob)
        print("RV32I arithmetic ELF: 100/100")
        # Parent compiler corpus independently pinned before migration.
        for name, sha in CORPUS.items():
            if not name.endswith(".in"):continue
            lines=checked(corpus/name,sha,git_blob=True).decode("ascii").splitlines()
            key=name[:-3]
            exp=parse_result(checked(corpus/(key+".out"),CORPUS[key+".out"],git_blob=True)) if key in VALID else None
            compare(bytes.fromhex(lines[0]),bytes.fromhex(lines[1]),budget=100000,
                    expected=exp,reject=key not in VALID)
        print("Burhan pinned corpus: 12/12")
        pairs=[(0,0),(0xffffffff,1),(0x80000000,0xffffffff),(0x80000000,0),
               (0xffffffff,0x80000000),(0xffffffff,5),(0x80000001,0x80000000),
               (0x80000001,3),(0x7fffffff,0),(0,0xffffffff),(0xffffffff,0xffffffff),
               (0x7fffffff,0x7fffffff)]
        pairs += [(rng.getrandbits(32),rng.getrandbits(32)) for _ in range(64)]
        for f in range(8):
            for a,z in pairs:
                compare(result_program((*li(5,a),*li(6,z),r(7,5,6,f,1))),enable_m=True)
        print(f"RV32M ELF arithmetic: {len(pairs)*8}/{len(pairs)*8}")
        # Taken/untaken branches and JALR including deliberate misalignment.
        for kind in (0,1,4,5,6,7):
            for a,z in pairs[:12]:
                compare(result_program((*li(5,a),*li(6,z),i(7,0,1),b(5,6,8,kind),i(7,0,2))))
        for off in (2,4,8,-4):
            compare(elf((j(0,off),*EXIT)),budget=16)
        compare(elf((u(5,CODE),i(5,5,16),i(5,5,1,0,0x67),0,*EXIT)))
        # Exact bytes, BSS, permissions, signed/unsigned loads and I/O.
        for funct in (0,1,2,4,5):
            for off in (0,1,2,4):
                compare(result_program((u(5,DATA),i(7,5,off,funct,3))) + b"")
                compare(elf((u(5,DATA),i(7,5,off,funct,3),s(5,7,8),
                             i(10,0,1),u(11,DATA),i(12,0,12),i(17,0,64),0x73,*EXIT),
                            b"\xff\x80\x12\x01"))
        for fd in (1,2):
            words=(i(10,0,0),u(11,DATA),i(12,0,9),i(17,0,63),0x73,
                   i(12,10,0),i(10,0,fd),i(17,0,64),0x73,
                   i(10,0,125),i(17,0,93),0x73)
            for data in (b"",b"\x00\xff\x80\x7f",b"123456789012"):
                compare(elf(words),data)
        # Full output cap, guest cannot ask host to open files or call a real syscall.
        for n in (MAX_IO,MAX_IO+1):
            compare(elf((i(10,0,1),u(11,DATA),*li(12,n),i(17,0,64),0x73,*EXIT),
                        b"",memsz=MAX_IO+1))
        for word in (0,0x00100073,0x0000100f,r(7,0,0,0,1),i(3,0,0,2,3),
                     i(3,0,1,2,3),s(0,0,1,2),0x73):
            compare(elf((word,*EXIT)),reject=True)
        compare(elf((u(5,CODE),s(5,0,0),*EXIT)),reject=True)
        compare(elf((i(17,0,56),0x73,*EXIT)),reject=True)
        compare(elf((j(0,0),)),budget=0,reject=True)
        compare(elf((j(0,0),)),budget=32,reject=True)
        compare(elf(EXIT),budget=3,expected=(0,b"",b""))
        compare(elf(EXIT),budget=2,reject=True)
        # ELF region limits and top-of-address-space handling.
        original=elf(EXIT)
        for off,val in ((18,b"\x3e\x00"),(36,b"\x01"),(24,struct.pack("<I",DATA)),
                        (52,struct.pack("<I",3)),(84+20,struct.pack("<I",MAX_MAPPED)),
                        (84+8,struct.pack("<I",CODE)),(84+8,struct.pack("<I",0xfffffffc)),
                        (84+28,struct.pack("<I",3)),(28,struct.pack("<I",0xffffffff)),
                        (44,struct.pack("<H",17)),(84+16,struct.pack("<I",0xffffffff))):
            compare(patch(original,off,val),reject=True)
        compare(original[:70],reject=True)
        compare(original+b"\0"*(MAX_ELF-len(original)))
        compare(original+b"\0"*(MAX_ELF+1-len(original)),reject=True)
        compare(original,b"\xff"*(MAX_IO+1),reject=True)
        topcode=elf((*li(5,0xfffffffc),i(7,5,0,2,3),*EXIT),b"abcd",4)
        compare(patch(topcode,84+8,struct.pack("<I",0xfffffffc)))
        # Seeded malformed headers: exact parity of acceptance/rejection.
        for _ in range(120):
            off=rng.randrange(0,116)
            blob=patch(original,off,bytes([rng.randrange(256)]))
            compare(blob,budget=64)
        print(f"TAYF_BURHAN_RV32_NATIVE={passed}/{passed} (direct ELF/stdio/exit)")
        # Retired Python CLI only execs the native runner, for transition.
        guest.write_bytes(elf(EXIT))
        alias=subprocess.run(["python3","-m","universal.rv32",guest],
                             capture_output=True,timeout=10)
        assert (alias.returncode,alias.stdout,alias.stderr)==(0,b"",b""), alias
        for av in ([],["--isa","bogus",guest],["--steps","2000001",guest],
                   ["--steps","-1",guest],[guest,guest],["--stdin"]):
            outcome=subprocess.run([exe,*av],capture_output=True,timeout=10)
            assert outcome.returncode==125 and outcome.stderr.startswith(b"tayf-rv32:"),outcome
        print("RV32 CLI: 7/7")

if __name__=="__main__":main()

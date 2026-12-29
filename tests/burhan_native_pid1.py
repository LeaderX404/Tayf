"""Byte-exact PID1 ELF differential and fail-closed transport tests."""
from unittest.mock import patch
import random,struct,subprocess
import tools.native_pid1 as native
from pid1_reference import build as reference

def rejected(call):
    try:
        call()
    except ValueError:
        return
    raise AssertionError("invalid PID1 accepted")

def main():
    rng=random.Random(0x50494431)
    nonces=["0"*32,"f"*32,"0123456789abcdef"*2,"a"*32]+[rng.randbytes(16).hex() for _ in range(64)]
    valid=0
    for arch,machine in (("riscv64",243),("aarch64",183)):
        for nonce in nonces:
            got=native.build(arch,nonce)
            assert got==reference(arch,nonce),(arch,nonce)
            assert got[:7]==b"\x7fELF\x02\x01\x01"
            assert struct.unpack_from("<H",got,18)[0]==machine
            assert got[8192:]==f"TAYF_NATIVE_PID1 {arch} {nonce}\n".encode()
            valid+=1
    bad=[("x86_64","a"*32),("RV64","a"*32),("riscv64\n","a"*32),("aarch64",""),("riscv64","A"*32),("aarch64","a"*31),("aarch64","a"*33),("riscv64","g"*32),("aarch64","ع"*32),("aarch64","a"*31+"\n"),("aarch64","a"*31+"\0"),("aarch64",None)]
    for args in bad:
        rejected(lambda:native.build(*args))
    worker=native._WORKER
    malformed=(
        subprocess.CompletedProcess([],1,"","bad"),
        subprocess.CompletedProcess([],0,"",""),
        subprocess.CompletedProcess([],0,"ff\nff\n",""),
        subprocess.CompletedProcess([],0,"0"*16500+"\n",""),
        subprocess.CompletedProcess([],0,"A"*16500+"\n",""),
        subprocess.CompletedProcess([],0,"f"*16499+"\n",""),
    )
    with patch.object(native,"_WORKER",worker.parent/"missing-native-pid1"):
        rejected(lambda:native.build("riscv64","a"*32))
    n=1
    for report in malformed:
        with patch.object(native.subprocess,"run",return_value=report):
            rejected(lambda:native.build("riscv64","a"*32))
        n+=1
    for exc in (OSError("unavailable"),subprocess.TimeoutExpired("worker",30)):
        with patch.object(native.subprocess,"run",side_effect=exc):
            rejected(lambda:native.build("riscv64","a"*32))
        n+=1
    print(f"TAYF_NATIVE_PID1={valid}/{valid} byte-exact ELF images; {len(bad)}/{len(bad)} rejected inputs; {n}/{n} fail-closed transports")
if __name__=="__main__":main()

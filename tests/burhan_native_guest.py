"""Independent byte-exact guest ELF, disk, frame and ABI differential tests."""
import random,subprocess
from unittest.mock import patch
import native_guest_reference as ref
import tools.native_guest as native

def ref_open(arch,path,flags):
    a=ref.Assembler(arch)
    name=a.obj(path+b"\0")
    a.call(56,-100,name,flags,0);a.nonnegative()
    a.call(93,0);a.jump("halt")
    a.label("fail");a.call(93,1)
    a.label("halt");a.jump("halt")
    return a.finish()

def rejected(fn):
    try:fn()
    except ValueError:return
    raise AssertionError("invalid native guest accepted")

def main():
    rng=random.Random(0x4755455354)
    nonces=["0"*32,"f"*32,"0123456789abcdef"*2,"a"*32]+[rng.randbytes(16).hex() for _ in range(12)]
    images=opens=frames=0
    for arch in ("riscv64","aarch64"):
        for nonce in nonces:
            for devices in (False,True):
                blob=native.build(arch,nonce,devices)
                assert blob==ref.build(arch,nonce,devices),(arch,nonce,devices)
                images+=1
        assert native.direct_open_flags(arch)==ref.direct_open_flags(arch)
        for path in (b"/tmp/data",b"/dev/vda",b"a"*4096,b"\xff\x80a"):
            for flags in (0,0x10002,0x4002,-1,0xffffffff):
                assert native.open_probe(arch,path,flags)==ref_open(arch,path,flags),(arch,path,flags)
                opens+=1
    for nonce in nonces+["","برهان","\n\0","x"*4096]:
        for reply in (False,True):
            assert native.frame(nonce,reply)==ref.frame(nonce,reply)
            frames+=1
    assert native.initial_disk()==ref.initial_disk() and native.written_sector()==ref.written_sector()
    bad=[("build","x86_64","61"*32,"0"),("build","riscv64","61"*31,"0"),
      ("build","aarch64","41"*32,"0"),("build","aarch64","61"*32,"2"),
      ("build","aarch64","6G"*32,"1"),("open","aarch64","00","0"),
      ("open","aarch64","","0"),("open","riscv64","61","4294967296"),
      ("frame","61","2"),("frame","61","01"),("flags","x86_64"),("unknown",)]
    for fields in bad:
        p=subprocess.run([str(native._WORKER)],input="\n".join(fields)+"\n",text=True,capture_output=True,timeout=30)
        assert p.returncode and not p.stdout,fields
    for call in (lambda:native.build("riscv64\n","a"*32),lambda:native.frame("x"*4097),lambda:native.open_probe("aarch64",b"a",1<<40)):
        rejected(call)
    mock=[subprocess.CompletedProcess([],1,"","err"),subprocess.CompletedProcess([],0,"",""),
      subprocess.CompletedProcess([],0,"00\n00\n",""),subprocess.CompletedProcess([],0,"AA\n",""),
      subprocess.CompletedProcess([],0,"0"*1024+"\n",""),subprocess.CompletedProcess([],0,"00\n","warning")]
    with patch.object(native,"_WORKER",native._WORKER.parent/"missing-native-guest"):
        rejected(lambda:native.build("riscv64","a"*32))
    for p in mock:
        with patch.object(native.subprocess,"run",return_value=p):
            rejected(lambda:native.build("riscv64","a"*32))
    for e in (OSError("unavailable"),subprocess.TimeoutExpired("worker",30)):
        with patch.object(native.subprocess,"run",side_effect=e):
            rejected(lambda:native.build("riscv64","a"*32))
    print(f"TAYF_NATIVE_GUEST={images}/{images} ELF; {opens}/{opens} ABI ELF; {frames}/{frames} frame; 2/2 disk/sector; 2/2 flags; {len(bad)+3}/{len(bad)+3} malformed; {len(mock)+3}/{len(mock)+3} fail-closed")
if __name__=="__main__":main()

"""Build both pinned K1 images and run the original Rukn verifier against Tayf."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile
from burhan_oracle import SEED_SHA256
from universal.x86_pm import Machine, Trap

FILES={
    "boot/build-k1.burhan":"09ccd5e053360a32db672d131300bb8ff52e8030",
    "boot/نواة.burhan":"e5c3858de1df2e180ad906682f0e9e32ddf888e4",
    "boot/تناوب.burhan":"89c0e88caa5107784cf83ed3f191cf0523ba41ce",
    "boot/حمولة.burhan":"8894a88da7269edf22cbefdc10a335191f88c0b0",
    "boot/ترميز.burhan":"b0a3785c256df22fa6464ae69fd2760184a495e5",
    "boot/لقطة.burhan":"b0526c739939111e5fffb3b986ff68e7ddead88b",
    "boot/قرص.burhan":"06c4f46f08a0b47a399d2ee5a3489a135d6055e8",
    "boot/سجل.burhan":"61ce4aafcf0e7b6d82ad5e098b556aae1592f7aa",
    "tests/verify-k1.burhan":"5da0fcf48cc27afc6f39ed57a9d259961c0fbdff",
}
IMAGES={
    "fault":"984bc7515de4089e18cb7f7daf1e165c4354d6440535c1fe58cc7b46e4aa3304",
    "normal":"3b1b1adffef61abbde979f73bfab1dde21155269f346dfc54741af68912f4297",
}

def require(ok,why):
    if not ok:
        raise SystemExit(why)

def build(seed,source,binary):
    subprocess.run((seed,"--check",source),check=True,timeout=30)
    subprocess.run((seed,source,"-o",binary),check=True,timeout=30)

def run_gate(seed,source_root,root):
    require(hashlib.sha256(seed.read_bytes()).hexdigest()==SEED_SHA256,"unpinned compiler")
    for path,expected in FILES.items():
        content=(source_root/path).read_bytes()
        require(hashlib.sha1(b"blob "+str(len(content)).encode()+b"\0"+content).hexdigest()==expected,
                "unpinned Rukn source: "+path)
        dest=root/path
        dest.parent.mkdir(parents=True,exist_ok=True)
        dest.write_bytes(content)
    builder=root/"builder"
    verifier=root/"verifier"
    build(seed,root/"boot/build-k1.burhan",builder)
    build(seed,root/"tests/verify-k1.burhan",verifier)
    reports={}
    for mode,expected in IMAGES.items():
        img=root/(mode+".img")
        subprocess.run((builder,img,mode),check=True,timeout=30)
        data=img.read_bytes()
        require(hashlib.sha256(data).hexdigest()==expected,"image digest mismatch")
        machine=Machine(data)
        serial=machine.run()
        require(machine.halted and machine.cpl==0 and machine.cr0&0x80010001==0x80010001,
                "bad halt/paging state")
        require(machine.cr3_history==[0x10000,0x11000],"wrong CR3 switch")
        require(machine.disk_reads==[(1,16,0x8000)],"wrong EDD disk read")
        require({e[0] for e in machine.ring3_entries}=={0x10000,0x11000},"both processes did not enter ring3")
        require(machine.read(0x17000,4)==123 and machine.read(0x18000,4)==0,"private data mismatch")
        require(machine.user_writes==[(0x10000,0x401000,0x17000,4,123)],"unexpected guest store")
        require([f[:4] for f in machine.page_faults]==([(0x10000,0x402000,4,3)] if mode=="fault" else []),
                "unexpected actual page faults")
        (root/(mode+".serial")).write_bytes(serial)
        reports[mode]={**machine.report(),"image_sha256":expected,
                       "private_data_values":[machine.read(0x17000,4),machine.read(0x18000,4)]}
    subprocess.run((verifier,root/"fault.serial",root/"normal.serial"),check=True,timeout=10)

    # Corrupt actual guest instruction that provisions P2 data to share P1.
    data=(root/"fault.img").read_bytes()
    pte=bytes.fromhex("c7050440010007800100")
    require(data.count(pte)==1,"unexpected second-process mapping encoding")
    corrupt=data.replace(pte,bytes.fromhex("c7050440010007700100"))
    bad=Machine(corrupt)
    try:
        output=bad.run()
    except Trap:
        output=bytes(bad.uart.output)
    require(b"P1 PAGE FAULT" in output and b"P2 RING3 PRIVATE" not in output and
            b"K1 PASS" not in output,"shared-page corruption accepted")
    return {"schema":"tayf.rukn.k1.gate.v1","original_verifier":"pass","shared_page_negative":"pass","modes":reports}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--seed",type=Path,required=True)
    p.add_argument("--rukn-root",type=Path,required=True)
    a=p.parse_args()
    with tempfile.TemporaryDirectory(prefix="tayf-k1-") as d:
        report=run_gate(a.seed.resolve(strict=True),a.rukn_root.resolve(strict=True),Path(d))
        print(json.dumps(report,sort_keys=True))

if __name__=="__main__":
    main()

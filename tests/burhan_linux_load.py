"""Isolate native Image-loading pressure from guest CPU execution."""
import argparse,hashlib,json,subprocess
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
SEED_SHA="57c0e7bbc2ce60e0984547e36f1b6679e9d08309a282390a6644efd8a5c282ef"
EXPECTED={"riscv64":"c7cb21efbf2810c8556cb055aa812807e82b2aaee76e5790f4b112ff1f9f9df5",
          "aarch64":"dbe1ff1bbc30e2771676a16a88eb397ad3e9884cba7c5b1db2bd576dc449fe40"}
def attempt(data):
    chunks=[(a,data[a:a+512]) for a in range(0,len(data),512) if any(data[a:a+512])]
    lines=[str(128<<20),str(len(chunks))]
    for addr,chunk in chunks:lines.extend((str(addr),chunk.hex(),str(chunk[0]),str(chunk[-1])))
    r=subprocess.run([ROOT/"build/test-linux-image-load"],input="\n".join(lines)+"\n",capture_output=True,text=True,timeout=120)
    reports=r.stdout.splitlines()
    report={"image_bytes":len(data),"image_sha256":hashlib.sha256(data).hexdigest(),"nonzero_chunks":len(chunks),
            "worker_returncode":r.returncode,"last_completed_report":reports[-1] if reports else None,"stderr":r.stderr.strip(),
            "scope":"load and first/last byte readback of every nonzero chunk; no CPU instruction execution"}
    if r.returncode:
        report["status"]="failed"
        report["failure_kind"]="runtime_arena_exhausted" if "تجاوز مخزن تشغيل برهان" in r.stderr else "native_worker_failed"
    else:
        assert reports[-1]==f"loaded,{sum(len(b) for _,b in chunks)}"
        report["status"]="pass"
    return report
def main():
    p=argparse.ArgumentParser();p.add_argument("--arch",choices=EXPECTED);p.add_argument("--image",type=Path);a=p.parse_args()
    if not a.image:
        for b in (bytes(512),b"x"*1024,b"x"*512+bytes(512)+b"y"):
            assert attempt(b)["status"]=="pass"
        print("TAYF_NATIVE_IMAGE_LOAD_DIAGNOSTIC=3/3")
        return 0
    if not a.arch:p.error("--image requires --arch")
    b=a.image.read_bytes()
    if hashlib.sha256(b).hexdigest()!=EXPECTED[a.arch]:p.error("pinned Image digest mismatch")
    result=attempt(b);result.update(arch=a.arch,compiler_sha256=SEED_SHA)
    print(json.dumps(result,sort_keys=True))
    return 0 if result["status"]=="pass" else 1
if __name__=="__main__":raise SystemExit(main())

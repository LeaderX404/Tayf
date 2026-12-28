"""Bind independently measured native prefix receipts to a Burhan-DB proof.
This is explicitly an observation proof, not a PID1 or production certificate.
"""
import argparse,hashlib,json,subprocess,tempfile
from pathlib import Path
from k1_gate import build,require
from ecosystem_gate import DB,copy_pinned
from burhan_oracle import SEED_SHA256
ROOT=Path(__file__).resolve().parents[1]
def sha(b):return hashlib.sha256(b).hexdigest()
def canonical(v):return json.dumps(v,sort_keys=True,separators=(",",":"),ensure_ascii=False).encode()
def run(a,root):
    require(sha(a.seed.read_bytes())==SEED_SHA256,"unpinned seed")
    old=ROOT/"docs/validation/u6-evidence"
    prior=json.loads((old/"ecosystem.json").read_text())
    require(sha(canonical(prior["payload"]))==prior["payload_sha256"],"prior payload")
    require(sha((old/"u6.bdb").read_bytes())==prior["burhan_db"]["snapshot_sha256"],"prior snapshot")
    copy_pinned(a.bdb_root,root,DB)
    def compile_proof(name):
        script=root/(name+".burhan");script.write_bytes((ROOT/"integrations"/(name+".burhan")).read_bytes())
        exe=root/name;build(a.seed,script,exe);return exe
    prior_exe=compile_proof("bdb-u6")
    old_text="tayf-u6-local-verified=صحيح\nproof-nodes=5\ntayf-production-certified=مجهول\n"
    require(subprocess.check_output([prior_exe,"read",old/"u6.bdb",prior["payload_sha256"]],text=True,timeout=10)==old_text,"prior DB proof")
    rv=json.loads(a.rv_diff.read_text());arm=json.loads(a.arm_diff.read_text())
    require(rv["cases"]==rv["matches"]==rv["unicorn_matches"]==1268,"RV comparator incomplete")
    require(arm["cases"]==arm["matches"]==1280,"ARM comparator incomplete")
    receipts={}
    for arch,directory,digest in (
        ("riscv64",a.rv_boot,"c7cb21efbf2810c8556cb055aa812807e82b2aaee76e5790f4b112ff1f9f9df5"),
        ("aarch64",a.arm_boot,"dbe1ff1bbc30e2771676a16a88eb397ad3e9884cba7c5b1db2bd576dc449fe40")):
        r=json.loads((directory/"receipt.json").read_text());serial=(directory/"serial.log").read_bytes()
        require(r["arch"]==arch and r["backend"]=="tayf-native-independent" and r["kernel_sha256"]==digest,"kernel receipt identity")
        require(r["serial_bytes"]==len(serial) and r["serial_sha256"]==sha(serial),"serial receipt")
        require(r["steps"]>=500000 and int(r["last_pc"],16)>>63==1,"native kernel execution prefix missing")
        require(b"Linux version " in serial,"kernel identification missing")
        receipts[arch]={"receipt":r,"serial_sha256":sha(serial)}
    live=json.loads(a.live.read_text())
    require(live["schema"]=="tayf.native.live.v1" and set(live["results"])=={"riscv64","aarch64"},"live scope")
    for arch,v in live["results"].items():
        require(v["mirsad"]==v["raqim"]=="pass" and v["unauthorized"]==403 and v["kernel_sha256"]==receipts[arch]["receipt"]["kernel_sha256"] and [x["steps"] for x in v["states"]]==[0,1,2],"live proof identity")
    payload={"live":live,"schema":"tayf.native.observations.v1","prior_u6_payload_sha256":prior["payload_sha256"],"rv_reference":rv,"arm_reference":arm,"native_kernel_prefixes":receipts}
    digest=sha(canonical(payload));exe=compile_proof("bdb-native");snapshot=root/"native.bdb"
    wanted="tayf-native-linux-pid1-certified=مجهول\ntayf-native-observations-verified=صحيح\nproof-nodes=5\ntayf-production-certified=مجهول\n"
    for mode in ("write","read"):
        require(subprocess.check_output([exe,mode,snapshot,digest],text=True,timeout=10)==wanted,"native DB proof")
    require(subprocess.run([exe,"read",snapshot,"0"*64],capture_output=True,timeout=10).returncode!=0,"wrong digest accepted")
    return {"payload":payload,"payload_sha256":digest,"burhan_db":{"native_observations":"صحيح","linux_pid1_certificate":"مجهول","production":"مجهول","prior_snapshot_verified":True,"wrong_digest_rejected":True,"proof_nodes":5,"snapshot_sha256":sha(snapshot.read_bytes())}},snapshot.read_bytes()
def main():
    p=argparse.ArgumentParser(description=__doc__)
    for n in ("seed","bdb-root","rv-diff","arm-diff","rv-boot","arm-boot","live","out"):p.add_argument("--"+n,type=Path,required=True)
    a=p.parse_args()
    for n in vars(a):setattr(a,n,getattr(a,n).resolve())
    with tempfile.TemporaryDirectory(prefix="tayf-native-proof-") as d:result,snapshot=run(a,Path(d))
    a.out.mkdir();(a.out/"ecosystem.json").write_bytes(canonical(result)+b"\n");(a.out/"native.bdb").write_bytes(snapshot)
    print(json.dumps(result["burhan_db"],ensure_ascii=False))
if __name__=="__main__":main()

"""Bind the measured RV PID1, Linux block/network and QEMU observations to actual Burhan DB.
This is a narrow observation proof; all unverified closure claims remain unknown.
"""
import argparse,hashlib,json,subprocess,tempfile
from pathlib import Path
from k1_gate import build,require
from ecosystem_gate import DB,copy_pinned
from burhan_oracle import SEED_SHA256
from u6_closure_gate import valid_native,native_device_part,qemu_user,qemu_system,sha
ROOT=Path(__file__).resolve().parents[1]
def canonical(v):return json.dumps(v,sort_keys=True,separators=(",",":"),ensure_ascii=False).encode()
def main():
    p=argparse.ArgumentParser(description=__doc__)
    for n in ("seed","bdb-root","native-rv","qemu-user","qemu-system-rv","out"):p.add_argument("--"+n,type=Path,required=True)
    p.add_argument("--nonce",required=True);a=p.parse_args()
    require(sha(a.seed.read_bytes())==SEED_SHA256,"unpinned compiler")
    require(valid_native(a.native_rv,"riscv64",a.nonce,True,only_pid1=True)["status"]=="pass","RV PID1 evidence")
    require(valid_native(a.native_rv,"riscv64",a.nonce,True)["status"]=="pass","RV full device evidence")
    for part in ("block","net"):require(native_device_part(a.native_rv,"riscv64",a.nonce,part)["status"]=="pass","RV Linux "+part+" evidence")
    require(qemu_user(a.qemu_user)["status"]=="pass","QEMU user evidence")
    require(qemu_system(a.qemu_system_rv,"riscv64",a.nonce)["status"]=="pass","QEMU system evidence")
    payload={"schema":"tayf.u6.closure.observations.v3","rv_native":json.loads((a.native_rv/"receipt.json").read_text()),
             "qemu_user":json.loads(a.qemu_user.read_text()),"qemu_rv_system":json.loads((a.qemu_system_rv/"receipt.json").read_text())}
    digest=sha(canonical(payload))
    with tempfile.TemporaryDirectory(prefix="tayf-u6-closure-db-") as d:
        tmp=Path(d);copy_pinned(a.bdb_root,tmp,DB)
        script=tmp/"evidence.burhan";script.write_bytes((ROOT/"integrations/bdb-u6-closure.burhan").read_bytes())
        exe=tmp/"evidence";build(a.seed.resolve(),script,exe);snapshot=tmp/"closure.bdb"
        expected="tayf-u6-complete=مجهول\ntayf-production-certified=مجهول\ntayf-native-arm64-pid1-certified=مجهول\ntayf-native-rv64-linux-block=صحيح\ntayf-native-rv64-linux-net=صحيح\ntayf-native-rv64-device-certified=صحيح\ntayf-u6-closure-observations=صحيح\nproof-nodes=9\n"
        for mode in ("write","read"):require(subprocess.check_output([exe,mode,snapshot,digest],text=True,timeout=10)==expected,"Burhan closure observation mismatch")
        require(subprocess.run([exe,"read",snapshot,"0"*64],capture_output=True,timeout=10).returncode!=0,"wrong digest accepted")
        data=snapshot.read_bytes()
    result={"payload":payload,"payload_sha256":digest,"burhan_db":{"observations":"صحيح","u6_complete":"مجهول","production":"مجهول","native_rv_devices":"صحيح","native_arm_pid1":"مجهول","native_rv_block":"صحيح","native_rv_net":"صحيح","proof_nodes":9,"snapshot_sha256":sha(data),"wrong_digest_rejected":True}}
    a.out.mkdir();(a.out/"closure.bdb").write_bytes(data);(a.out/"ecosystem.json").write_bytes(canonical(result)+b"\n")
    print(json.dumps(result["burhan_db"],ensure_ascii=False))
if __name__=="__main__":main()

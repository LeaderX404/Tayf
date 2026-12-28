"""Persist the bounded upgrade witness in the pinned Burhan DB."""
import argparse
import json
import subprocess
import tempfile
from pathlib import Path
from k1_gate import build, require
from ecosystem_gate import DB, copy_pinned
from burhan_oracle import SEED_SHA256
from native_checkpoint_gate import read_run, file_sha
from native_checkpoint_db import sha, canonical

ROOT=Path(__file__).resolve().parents[1]

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for n in ("seed","bdb-root","qualified","out"):
        p.add_argument("--"+n,type=Path,required=True)
    a=p.parse_args()
    require(sha(a.seed.read_bytes())==SEED_SHA256,"unpinned compiler")
    payload=json.loads((a.qualified/"proof.json").read_text())
    r,serial,path,meta,state_sha=read_run(a.qualified)
    require(payload["schema"]=="tayf.native-checkpoint-upgrade.v1" and payload["status"]=="pass"
            and payload["state_equal_except_engine_identity"] is True and payload["receipt_equal"] is True
            and payload["reference_engine"]!=payload["optimized_engine"],"upgrade witness")
    require(file_sha(path)==payload["new_checkpoint_sha256"] and state_sha==payload["optimized_state_sha256"]
            and meta["identity"]["engine_sha256"]==payload["optimized_engine"]
            and meta["ram_sha256"]==payload["ram_sha256"] and meta["disk_sha256"]==payload["disk_sha256"]
            and r["steps"]==payload["final_steps"]>payload["start_steps"]
            and r["user_steps"]==payload["user_steps"] and r["serial_sha256"]==payload["serial_sha256"],
            "qualified checkpoint mismatch")
    digest=sha(canonical(payload))
    expected=("tayf-u6-complete=مجهول\ntayf-production-certified=مجهول\n"
              "tayf-native-arm64-pid1-certified=مجهول\n"
              "tayf-arm64-checkpoint-upgrade-equal=صحيح\nproof-nodes=5\n")
    with tempfile.TemporaryDirectory(prefix="tayf-upgrade-db-") as d:
        tmp=Path(d)
        copy_pinned(a.bdb_root,tmp,DB)
        source=tmp/"upgrade.burhan";source.write_bytes((ROOT/"integrations/bdb-native-upgrade.burhan").read_bytes())
        exe,snapshot=tmp/"upgrade",tmp/"upgrade.bdb"
        build(a.seed.resolve(),source,exe)
        for mode in ("write","read"):
            require(subprocess.check_output([exe,mode,snapshot,digest],text=True,timeout=10)==expected,"upgrade verdict")
        require(subprocess.run([exe,"read",snapshot,"0"*64],capture_output=True,timeout=10).returncode!=0,"wrong digest accepted")
        data=snapshot.read_bytes()
    a.out.mkdir()
    (a.out/"upgrade.bdb").write_bytes(data)
    result={"payload":payload,"payload_sha256":digest,"burhan_db":{"upgrade_equivalence":"صحيح","u6_complete":"مجهول",
            "production":"مجهول","native_arm_pid1":"مجهول","proof_nodes":5,
            "snapshot_sha256":sha(data),"wrong_digest_rejected":True}}
    (a.out/"ecosystem.json").write_bytes(canonical(result)+b"\n")
    print(json.dumps(result["burhan_db"],ensure_ascii=False))

if __name__=="__main__":main()

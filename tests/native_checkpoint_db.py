"""Record the actual Linux checkpoint equivalence gate in pinned Burhan DB."""
import argparse
import hashlib
import json
import subprocess
import tempfile
from pathlib import Path
from k1_gate import build, require
from ecosystem_gate import DB, copy_pinned
from burhan_oracle import SEED_SHA256
from native_checkpoint_gate import gate

ROOT = Path(__file__).resolve().parents[1]

def sha(data):
    return hashlib.sha256(data).hexdigest()

def canonical(v):
    return json.dumps(v, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()

def main():
    p = argparse.ArgumentParser(description=__doc__)
    for n in ("seed", "bdb-root", "first", "resumed", "direct", "out"):
        p.add_argument("--"+n, type=Path, required=True)
    a = p.parse_args()
    require(sha(a.seed.read_bytes()) == SEED_SHA256, "unpinned compiler")
    payload = gate(a.first, a.resumed, a.direct)
    require(payload["arch"] == "aarch64" and payload["status"] == "pass", "ARM checkpoint gate")
    digest = sha(canonical(payload))
    expected = ("tayf-u6-complete=مجهول\ntayf-production-certified=مجهول\n"
                "tayf-native-arm64-pid1-certified=مجهول\n"
                "tayf-arm64-linux-checkpoint-equivalence=صحيح\nproof-nodes=5\n")
    with tempfile.TemporaryDirectory(prefix="tayf-checkpoint-db-") as d:
        tmp = Path(d)
        copy_pinned(a.bdb_root, tmp, DB)
        source = tmp/"checkpoint.burhan"
        source.write_bytes((ROOT/"integrations/bdb-native-checkpoint.burhan").read_bytes())
        exe, snapshot = tmp/"checkpoint", tmp/"checkpoint.bdb"
        build(a.seed.resolve(), source, exe)
        for mode in ("write","read"):
            require(subprocess.check_output([exe,mode,snapshot,digest],text=True,timeout=10) == expected,
                    "Burhan checkpoint verdict")
        require(subprocess.run([exe,"read",snapshot,"0"*64],capture_output=True,timeout=10).returncode != 0,
                "wrong evidence digest accepted")
        data = snapshot.read_bytes()
    result = {"payload":payload,"payload_sha256":digest,
              "burhan_db":{"equivalence":"صحيح","u6_complete":"مجهول","production":"مجهول",
                           "native_arm_pid1":"مجهول","proof_nodes":5,
                           "snapshot_sha256":sha(data),"wrong_digest_rejected":True}}
    a.out.mkdir()
    (a.out/"checkpoint.bdb").write_bytes(data)
    (a.out/"ecosystem.json").write_bytes(canonical(result)+b"\n")
    print(json.dumps(result["burhan_db"],ensure_ascii=False))

if __name__ == "__main__":
    main()

"""Compare an actual interrupted/resumed Linux prefix to uninterrupted execution.

A pass certifies only checkpoint equivalence for this pinned workload/step
boundary. It is not a Linux PID1 or production qualification gate.
"""
import argparse
import hashlib
import json
from pathlib import Path
import zipfile


def sha(b):
    return hashlib.sha256(b).hexdigest()


def file_sha(p):
    with p.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def read_run(directory):
    r = json.loads((directory/"receipt.json").read_text())
    serial = (directory/"serial.log").read_bytes()
    require(r["backend"] == "tayf-native-independent", "non-native backend")
    require(r["status"] == "failed" and r["reason"] in
            ("A64 native step budget", "RV64 native step budget"), "expected bounded prefix")
    require(r["steps"] == r["requested_budget"] == r["last_checkpoint_steps"], "step boundary")
    require(r["serial_sha256"] == sha(serial), "serial digest")
    p = directory/"checkpoint.zip"
    with zipfile.ZipFile(p) as z:
        meta = z.read("state.json")
        require(z.read("state.sha256").decode("ascii") == sha(meta), "checkpoint metadata digest")
        s = json.loads(meta)
        require(s["schema"] == "tayf.native-checkpoint.v1" and s["arch"] == r["arch"], "schema")
        require(s["state"]["cpu"]["steps"] == r["steps"], "checkpoint steps")
        require(s["state"]["run"]["user_steps"] == r["user_steps"], "checkpoint user steps")
        require(bytes.fromhex(s["state"]["uart"]["output"]) == serial, "checkpoint serial")
        for name, size_key, sha_key in (("ram.bin","ram_size","ram_sha256"),
                                        ("disk.bin","disk_size","disk_sha256")):
            data = z.read(name)
            require(len(data) == s[size_key] and sha(data) == s[sha_key], "checkpoint member digest")
    for k in ("arch","kernel_sha256","init_sha256","initramfs_sha256","layout","devices","nonce","translation_cache"):
        require(s["identity"][k] == r[k], "receipt identity "+k)
    return r, serial, p, s, sha(meta)


def gate(first, resumed, direct):
    a, a_serial, a_zip, a_state, a_hash = read_run(first)
    b, b_serial, b_zip, b_state, b_hash = read_run(resumed)
    c, c_serial, c_zip, c_state, c_hash = read_run(direct)
    require(a["steps"] < c["steps"] == b["steps"], "invalid split")
    require(b["resumed_from_steps"] == a["steps"] and
            b["checkpoint_input_sha256"] == file_sha(a_zip), "wrong resume origin")
    require(a_state["identity"] == b_state["identity"] == c_state["identity"], "different workload")
    require(b_state == c_state and b_hash == c_hash, "machine state mismatch")
    require(b_serial == c_serial and b_serial.startswith(a_serial), "serial mismatch")
    ignored = {"resumed_from_steps", "checkpoint_input_sha256"}
    require({k:v for k,v in b.items() if k not in ignored} == c, "receipt mismatch")
    return {"schema":"tayf.native-checkpoint-equivalence.v1", "status":"pass",
            "scope":"bounded Linux execution prefix; not PID1/shutdown",
            "arch":b["arch"], "kernel_sha256":b["kernel_sha256"],
            "engine_sha256":b_state["identity"]["engine_sha256"],
            "split_steps":a["steps"], "final_steps":b["steps"],
            "user_steps":b["user_steps"], "last_pc":b["last_pc"],
            "serial_bytes":b["serial_bytes"], "serial_sha256":b["serial_sha256"],
            "ram_sha256":b_state["ram_sha256"], "disk_sha256":b_state["disk_sha256"],
            "full_state_sha256":b_hash, "split_checkpoint_sha256":file_sha(a_zip),
            "split_state_sha256":a_hash, "direct_state_equal":True,
            "resumed_receipt_equal":True, "boot_status":b["status"],
            "boot_reason":b["reason"]}


if __name__ == "__main__":
    p=argparse.ArgumentParser(description=__doc__)
    for key in ("first","resumed","direct"):
        p.add_argument("--"+key,type=Path,required=True)
    a=p.parse_args()
    try:
        print(json.dumps(gate(a.first,a.resumed,a.direct),sort_keys=True))
    except (OSError,KeyError,ValueError,zipfile.BadZipFile) as e:
        print(json.dumps({"schema":"tayf.native-checkpoint-equivalence.v1","status":"failed","reason":str(e)}))
        raise SystemExit(1)

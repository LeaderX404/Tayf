"""Record a verified checkpoint observation, never a PID1/shutdown pass."""
import argparse,hashlib,json,zipfile
from pathlib import Path
from native_checkpoint_gate import require,sha

def observation(path):
    with path.open("rb") as f:
        source=hashlib.file_digest(f,"sha256").hexdigest();f.seek(0)
        with zipfile.ZipFile(f) as z:
            require(len(z.namelist())==4 and set(z.namelist())=={"state.json","state.sha256","ram.bin","disk.bin"},"checkpoint members")
            require(z.getinfo("state.json").file_size<=32<<20 and z.getinfo("state.sha256").file_size==64,"metadata size")
            raw=z.read("state.json")
            require(z.read("state.sha256").decode()==sha(raw),"metadata digest")
            m=json.loads(raw)
            require(m["schema"]=="tayf.native-checkpoint.v1","checkpoint schema")
            for name,key,digest in (("ram.bin","ram_size","ram_sha256"),("disk.bin","disk_size","disk_sha256")):
                require(0<=m[key]<=512<<20 and z.getinfo(name).file_size==m[key],"checkpoint member size")
                with z.open(name) as member:
                    require(hashlib.file_digest(member,"sha256").hexdigest()==m[digest],"checkpoint member digest")
    state=m["state"]
    serial=bytes.fromhex(state["uart"]["output"])
    require(len(serial)<=1<<20,"serial size")
    lines=serial.decode("utf-8",errors="replace").splitlines()
    relevant=[l for l in lines if "Linux version " in l or "jent_mod_init" in l or ".virtio_mmio returned" in l
              or "TAYF_DEVICE_STAGE" in l or "TAYF_NATIVE_U6_OK" in l or "Run /init as init process" in l]
    return {"schema":"tayf.native-checkpoint-observation.v1","status":"checkpoint-saved-not-boot-acceptance",
            "arch":m["arch"],"steps":state["cpu"]["steps"],"user_steps":state["run"]["user_steps"],
            "last_pc":hex(state["cpu"]["pc"]),"engine_sha256":m["identity"]["engine_sha256"],
            "kernel_sha256":m["identity"]["kernel_sha256"],"cmdline":m["identity"]["layout"]["cmdline"],
            "checkpoint_sha256":source,"state_sha256":sha(raw),"ram_sha256":m["ram_sha256"],"disk_sha256":m["disk_sha256"],
            "serial_bytes":len(serial),"serial_sha256":sha(serial),"relevant_serial_lines":relevant[-24:],
            "block_counts":{k:state["block"][k] for k in ("total_reads","total_writes","total_flushes")} if state["block"] else None,
            "net_counts":{k:state["net"][k] for k in ("total_tx","total_rx")},"peer_matches":state["peer_matches"],
            "last_serial_lines":lines[-10:]}

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("checkpoint",type=Path);a=p.parse_args()
    print(json.dumps(observation(a.checkpoint),sort_keys=True))

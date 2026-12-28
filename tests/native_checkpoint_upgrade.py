"""Explicit two-engine checkpoint migration qualification, never implicit resume.

The production CLI still refuses every foreign engine fingerprint. This local
test runs the exact old and new trusted source trees from the same verified
checkpoint for a bounded interval. It publishes a NEW checkpoint only if the
complete guest state, disk, RAM, serial and runner receipt are equal. This is
a bounded compatibility witness, not a general equivalence/boot certificate.
"""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile

from native_checkpoint_gate import read_run, require, file_sha, sha


def checkpoint_metadata(path):
    with zipfile.ZipFile(path) as z:
        require(z.getinfo("state.json").file_size <= 32 << 20, "checkpoint metadata too large")
        raw=z.read("state.json")
        require(z.getinfo("state.sha256").file_size==64 and z.read("state.sha256").decode("ascii")==sha(raw),
                "metadata digest")
        return json.loads(raw)


def worker(a):
    # The parent explicitly selects one locally trusted source tree.
    sys.path.insert(0, str(a.engine))
    from universal.native_checkpoint import fingerprint, read_checkpoint, write_checkpoint
    from universal.native_boot import prepare, run
    from universal.virtio_net import Net
    from tools.make_initramfs import build
    from tools.native_guest import build as pid1, initial_disk, frame
    expected = a.old_fingerprint
    meta = checkpoint_metadata(a.checkpoint)
    old = meta["identity"]
    require(old["arch"] == "aarch64" and old["devices"] and old["engine_sha256"] == expected,
            "expected ARM64 device checkpoint from the pinned reference")
    kernel = a.kernel.read_bytes()
    require(sha(kernel) == old["kernel_sha256"], "kernel digest")
    nonce = old["nonce"]
    init = pid1("aarch64", nonce, True)
    rd = build(init, 183)
    m, layout, dtb = prepare("aarch64", kernel, rd, disk=initial_disk(),
                             ram_size=old["layout"]["ram_bytes"], budget=a.budget,
                             cmdline=old["layout"]["cmdline"])
    m.mem.cache.enabled = old["translation_cache"]
    identity = dict(arch="aarch64", nonce=nonce, devices=True,
                    translation_cache=m.mem.cache.enabled, kernel_sha256=sha(kernel),
                    init_sha256=sha(init), initramfs_sha256=sha(rd), layout=layout,
                    engine_sha256=expected)
    require(identity == old, "checkpoint inputs differ")
    peer = Net(bytearray(4096)); m.net.connect(peer)
    state, matches = read_checkpoint(a.checkpoint, m, "aarch64", identity)
    start = m.steps
    require(start + a.delta == a.budget, "wrong migration boundary")
    tx, rx = frame(nonce), frame(nonce, True)
    def service():
        nonlocal matches
        if peer.frames:
            data = peer.frames.pop(0)
            if data == tx:
                matches += 1; m.net.receive(rx)
                if m.net.status & 15 == 15 and m.net.queues[0]["ready"]:
                    m.net.process(0)
    new_identity = dict(identity, engine_sha256=fingerprint(a.engine))
    def save(machine, runner):
        write_checkpoint(a.out/"checkpoint.zip", machine, "aarch64", new_identity, runner, matches)
    t = time.process_time()
    result = run(m, "aarch64", require_marker=f"TAYF_NATIVE_U6_OK aarch64 {nonce} block=pass net=pass".encode(),
                 pid1_marker=b"TAYF_DEVICE_STAGE mount", service=service, resume=state,
                 checkpoint=save, checkpoint_interval=a.budget)
    elapsed = time.process_time() - t
    require(result["reason"] == "A64 native step budget" and m.steps == a.budget,
            "comparison did not reach the requested boundary")
    result.update({k:v for k,v in identity.items() if k!="engine_sha256"},
                  last_checkpoint_steps=m.steps)
    (a.out/"serial.log").write_bytes(m.uart.output)
    (a.out/"receipt.json").write_text(json.dumps(result, sort_keys=True)+"\n")
    (a.out/"timing.json").write_text(json.dumps({"cpu_seconds_including_checkpoint":elapsed,
                                               "steps":a.delta},sort_keys=True)+"\n")


def qualify(a):
    require(a.out.parent.is_dir() and not a.out.exists(), "output must not exist")
    # Stable private copy; upstream checkpoint may be atomically replaced.
    with tempfile.TemporaryDirectory(dir=a.out.parent) as temp:
        p = Path(temp); source = p/"source.zip"
        shutil.copyfile(a.checkpoint, source)
        meta=checkpoint_metadata(source)
        start=meta["state"]["cpu"]["steps"]
        budget=start+a.delta
        require(1 <= a.delta <= 10_000_000 and budget <= 500_000_000, "comparison budget")
        identities=[]
        for engine in (a.reference, a.optimized):
            r=subprocess.run([sys.executable,"-c",
                "from pathlib import Path; from universal.native_checkpoint import fingerprint; print(fingerprint(Path.cwd()))"],
                cwd=engine, capture_output=True,text=True,check=True)
            identities.append(r.stdout.strip())
        require(identities[0]==a.old_fingerprint and identities[0]!=identities[1],
                "trusted reference fingerprint or distinct engine mismatch")
        dirs=[p/"reference",p/"optimized"]
        for engine,d in zip((a.reference,a.optimized),dirs):
            d.mkdir(mode=0o700)
            subprocess.run([sys.executable,str(Path(__file__).resolve()),"--worker","--engine",str(engine),
                            "--checkpoint",str(source),"--kernel",str(a.kernel),"--old-fingerprint",a.old_fingerprint,
                            "--delta",str(a.delta),"--budget",str(budget),"--out",str(d)],
                           cwd=engine,check=True,timeout=600)
        x, y = [read_run(d) for d in dirs]
        r,s=x[3],y[3]
        require(r["identity"]["engine_sha256"]==identities[0] and
                s["identity"]["engine_sha256"]==identities[1], "result source fingerprint")
        # Everything except declared engine identity must agree.
        require(dict(r,identity=dict(r["identity"],engine_sha256=identities[1]))==s,
                "complete state disagreement")
        require(x[0]==y[0] and x[1]==y[1],"receipt or UART disagreement")
        proof={"schema":"tayf.native-checkpoint-upgrade.v1","status":"pass",
               "scope":"bounded two-engine ARM64 migration witness; not PID1 or general equivalence",
               "reference_engine":identities[0],"optimized_engine":identities[1],
               "source_checkpoint_sha256":file_sha(source),"start_steps":start,"final_steps":budget,
               "user_steps":y[0]["user_steps"],"last_pc":y[0]["last_pc"],
               "serial_sha256":y[0]["serial_sha256"],"ram_sha256":s["ram_sha256"],
               "disk_sha256":s["disk_sha256"],"reference_state_sha256":x[4],
               "optimized_state_sha256":y[4],"state_equal_except_engine_identity":True,
               "receipt_equal":True,"new_checkpoint_sha256":file_sha(y[2]),
               "reference_timing":json.loads((dirs[0]/"timing.json").read_text()),
               "optimized_timing":json.loads((dirs[1]/"timing.json").read_text())}
        # Do not overwrite any checkpoint or expose an unqualified result.
        a.out.mkdir(mode=0o700)
        shutil.copyfile(y[2],a.out/"checkpoint.zip")
        (a.out/"checkpoint.zip").chmod(0o600)
        (a.out/"receipt.json").write_text(json.dumps(y[0],sort_keys=True)+"\n")
        (a.out/"serial.log").write_bytes(y[1])
        (a.out/"proof.json").write_text(json.dumps(proof,sort_keys=True)+"\n")
        print(json.dumps(proof,sort_keys=True))


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--worker",action="store_true")
    for k in ("engine","reference","optimized","checkpoint","kernel","out"):
        p.add_argument("--"+k,type=lambda x:Path(x).resolve())
    p.add_argument("--old-fingerprint",required=True)
    p.add_argument("--delta",type=int,default=1_000_000)
    p.add_argument("--budget",type=int)
    a=p.parse_args()
    if a.worker:worker(a)
    else:qualify(a)

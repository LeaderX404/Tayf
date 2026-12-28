"""Use actual pinned Mirsad protocol and Raqim selectors on a restored snapshot."""
import argparse,hashlib,json,subprocess,tempfile,urllib.request,urllib.error
from pathlib import Path
from k1_gate import build,require
from burhan_oracle import SEED_SHA256
from integrations.live import CheckpointSession,servers
from universal.native_boot import prepare
from universal.native_checkpoint import fingerprint,read_checkpoint
from universal.virtio_net import Net
from tools.native_guest import build as init,initial_disk
from tools.make_initramfs import build as archive
from native_checkpoint_upgrade import checkpoint_metadata
from native_checkpoint_gate import sha,file_sha

ROOT=Path(__file__).resolve().parents[1]

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for n in ("seed","mirsad-root","raqim-root","kernel","checkpoint","out"):
        p.add_argument("--"+n,type=Path,required=True)
    a=p.parse_args()
    require(sha(a.seed.read_bytes())==SEED_SHA256,"seed")
    proto=(a.mirsad_root/"بروتوكول.burhan").read_bytes()
    require(hashlib.sha1(b"blob "+str(len(proto)).encode()+b"\0"+proto).hexdigest()=="f88ac1b7e78fd19cc242b3de0ec970028130be02","Mirsad source")
    with tempfile.TemporaryDirectory() as d:
        tmp=Path(d)
        # Copy exact local snapshot; do not attach mutable debugger to a live runner.
        import shutil
        snap=tmp/"source.zip";shutil.copyfile(a.checkpoint,snap)
        prior=checkpoint_metadata(snap);old=prior["identity"];arch=old["arch"]
        require(arch in ("riscv64","aarch64") and old["devices"] and old["engine_sha256"]==fingerprint(ROOT),"checkpoint engine")
        kernel=a.kernel.read_bytes();require(sha(kernel)==old["kernel_sha256"],"kernel pin")
        nonce=old["nonce"];elf=init(arch,nonce,True);ramdisk=archive(elf,243 if arch=="riscv64" else 183)
        origin=prior["state"]["cpu"]["steps"]
        m,layout,_=prepare(arch,kernel,ramdisk,disk=initial_disk(),ram_size=old["layout"]["ram_bytes"],
                           budget=origin+64,cmdline=old["layout"]["cmdline"])
        m.mem.cache.enabled=old["translation_cache"];m.net.connect(Net(bytearray(4096)))
        identity=dict(arch=arch,nonce=nonce,devices=True,translation_cache=m.mem.cache.enabled,kernel_sha256=sha(kernel),
                      init_sha256=sha(elf),initramfs_sha256=sha(ramdisk),layout=layout,engine_sha256=fingerprint(ROOT))
        read_checkpoint(snap,m,arch,identity)
        (tmp/"بروتوكول.burhan").write_bytes(proto)
        script=tmp/"client.burhan";script.write_bytes((ROOT/"integrations/mirsad-checkpoint.burhan").read_bytes())
        build(a.seed.resolve(),script,tmp/"client")
        session=CheckpointSession(m,arch);dap,http=servers(session)
        try:
            url=f"http://127.0.0.1:{http.server_address[1]}/session"
            try:urllib.request.urlopen(url,timeout=3);raise AssertionError("missing authorization accepted")
            except urllib.error.HTTPError as e:require(e.code==403,"auth")
            subprocess.run((tmp/"client",str(dap.server_address[1]),session.token,str(origin)),check=True,timeout=20)
            data=json.load(urllib.request.urlopen(urllib.request.Request(url,headers={"Authorization":"Bearer "+session.token}),timeout=3))
            states=[json.loads(e["output"]) for e in data["events"]]
            require([x["steps"] for x in states]==[origin,origin+1,origin+2] and states[0]["pc"]!=states[1]["pc"],"actual restored steps")
            require(all(len(x["serial_hex"])<=512 for x in states),"serial bound")
            f=tmp/"session.json";f.write_text(json.dumps(data))
            subprocess.run(("node",str(ROOT/"tests/raqim_native_contract.mjs"),str(a.raqim_root),str(f),str(origin)),check=True,timeout=15)
            proof={"schema":"tayf.native.checkpoint-live.v1","status":"pass","scope":"isolated restored state, not live production service or PID1",
                   "arch":arch,"kernel_sha256":sha(kernel),"engine_sha256":fingerprint(ROOT),"checkpoint_sha256":file_sha(snap),
                   "origin_steps":origin,"final_steps":m.steps,"states":[{k:v for k,v in x.items() if k!="serial_hex"} for x in states],
                   "mirsad":"pass","raqim":"pass","unauthorized":403,"uart_tail_limit":256}
        finally:
            for srv in (dap,http):srv.shutdown();srv.server_close()
    a.out.write_text(json.dumps(proof,sort_keys=True)+"\n")
    print(json.dumps(proof,sort_keys=True))

if __name__=="__main__":main()

"""Use the pinned genuine Mirsad protocol and Raqim selectors on actual Linux entry."""
import argparse,hashlib,json,subprocess,tempfile,urllib.request
from pathlib import Path
from k1_gate import build,require
from burhan_oracle import SEED_SHA256
from integrations.live import NativeSession,servers
from universal.native_boot import prepare
from tools.native_pid1 import build as init
from tools.make_initramfs import build as archive
def main():
    p=argparse.ArgumentParser(description=__doc__)
    for n in ("seed","mirsad-root","raqim-root","rv-kernel","arm-kernel"):p.add_argument("--"+n,type=Path,required=True)
    p.add_argument("--out",type=Path,required=True);a=p.parse_args()
    sha=lambda b:hashlib.sha256(b).hexdigest()
    require(sha(a.seed.read_bytes())==SEED_SHA256,"seed")
    protocol=(a.mirsad_root/"بروتوكول.burhan").read_bytes()
    require(hashlib.sha1(b"blob "+str(len(protocol)).encode()+b"\0"+protocol).hexdigest()=="f88ac1b7e78fd19cc242b3de0ec970028130be02","Mirsad source")
    results={}
    with tempfile.TemporaryDirectory() as d:
        root=Path(d);(root/"بروتوكول.burhan").write_bytes(protocol)
        source=root/"client.burhan";source.write_bytes(Path("integrations/mirsad-native.burhan").read_bytes());build(a.seed.resolve(),source,root/"client")
        for arch,path,expected,machine in (
            ("riscv64",a.rv_kernel,"c7cb21efbf2810c8556cb055aa812807e82b2aaee76e5790f4b112ff1f9f9df5",243),
            ("aarch64",a.arm_kernel,"dbe1ff1bbc30e2771676a16a88eb397ad3e9884cba7c5b1db2bd576dc449fe40",183)):
            kernel=path.read_bytes();require(sha(kernel)==expected,"kernel pin")
            m,_,_=prepare(arch,kernel,archive(init(arch,"a"*32),machine),ram_size=64<<20,budget=64)
            s=NativeSession(m,arch);dap,http=servers(s)
            try:
                url=f"http://127.0.0.1:{http.server_address[1]}/session"
                try:urllib.request.urlopen(url,timeout=3);raise AssertionError("missing authorization accepted")
                except urllib.error.HTTPError as e:require(e.code==403,"auth")
                subprocess.run((root/"client",str(dap.server_address[1]),s.token),check=True,timeout=15)
                data=json.load(urllib.request.urlopen(urllib.request.Request(url,headers={"Authorization":"Bearer "+s.token}),timeout=3))
                states=[json.loads(e["output"]) for e in data["events"]]
                require([x["steps"] for x in states]==[0,1,2] and states[0]["pc"]!=states[1]["pc"],"actual native steps")
                f=root/"session.json";f.write_text(json.dumps(data));subprocess.run(("node","tests/raqim_native_contract.mjs",a.raqim_root,f),check=True,timeout=15)
                results[arch]={"kernel_sha256":expected,"states":states,"mirsad":"pass","raqim":"pass","unauthorized":403}
            finally:
                for srv in (dap,http):srv.shutdown();srv.server_close()
    a.out.write_text(json.dumps({"schema":"tayf.native.live.v1","scope":"entry only, no boot completion","results":results},sort_keys=True)+"\n")
if __name__=="__main__":main()

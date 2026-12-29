"""Live Mirsad wire protocol and Raqim native selector gate on a K2 image."""
import argparse,hashlib,json,subprocess,tempfile,urllib.request
from pathlib import Path
from k1_gate import build,require
from burhan_oracle import SEED_SHA256
from integrations.live import Session,servers
from k2_gate import IMAGES
def main():
    p=argparse.ArgumentParser()
    for n in ("seed","image","mirsad-root","raqim-root"):p.add_argument("--"+n,type=Path,required=True)
    p.add_argument("--workload-report",type=Path)
    a=p.parse_args()
    require(hashlib.sha256(a.seed.read_bytes()).hexdigest()==SEED_SHA256,"seed")
    data=a.image.read_bytes();require(hashlib.sha256(data).hexdigest()==IMAGES["normal"],"K2 image")
    with tempfile.TemporaryDirectory() as d:
        root=Path(d);protocol=(a.mirsad_root/"بروتوكول.burhan").read_bytes()
        require(hashlib.sha1(b"blob "+str(len(protocol)).encode()+b"\0"+protocol).hexdigest()=="f88ac1b7e78fd19cc242b3de0ec970028130be02","Mirsad protocol")
        (root/"بروتوكول.burhan").write_bytes(protocol)
        source=root/"client.برهان";source.write_bytes(Path("integrations/mirsad-live.برهان").read_bytes())
        build(a.seed.resolve(),source,root/"client")
        build(a.seed.resolve(),Path("أصلي/جلسة-إكس32.برهان").resolve(),root/"engine")
        s=Session(data,root/"engine");dap,http=servers(s)
        try:
            url=f"http://127.0.0.1:{http.server_address[1]}/session"
            def fetch():
                return json.load(urllib.request.urlopen(urllib.request.Request(url,headers={"Authorization":"Bearer "+s.token}),timeout=3))
            before=fetch();require(len(before["events"])==1,"entry")
            try:urllib.request.urlopen(url,timeout=3);raise AssertionError("unauthenticated accepted")
            except urllib.error.HTTPError as e:require(e.code==403,"auth")
            subprocess.run((root/"client",str(dap.server_address[1]),s.token),check=True,timeout=15)
            after=fetch();require(len(after["events"])==4 and [json.loads(e["output"])["steps"] for e in after["events"][:3]]==[0,1,2],"live steps")
            final=json.loads(after["events"][-1]["output"]);require(final["halted"] and bytes.fromhex(final["serial_hex"]).endswith(b"P2 EXIT 0; K2 PASS\r\n"),"live boot")
            states=[json.loads(e["output"]) for e in after["events"]]
            extra=None;script="tests/raqim_live_contract.mjs"
            if a.workload_report:
                extra=json.loads(a.workload_report.read_text())
                s.publish_workload(extra);after=fetch()
                require(len(after["events"])==5 and json.loads(after["events"][-1]["output"])==extra,"live U6 workload")
                script="tests/raqim_u6_contract.mjs"
            path=root/"session.json";path.write_text(json.dumps(after))
            subprocess.run(("node",script,a.raqim_root,path),check=True,timeout=15)
            result={"schema":"tayf.live.gate.v1","mirsad":"original protocol client pass","raqim":"authenticated HTTP and original selectors pass","states":states,"unauthorized":403}
            if extra:result["workload"]=extra
            print(json.dumps(result))
        finally:
            for srv in (dap,http):srv.shutdown();srv.server_close()
            s.close()
if __name__=="__main__":main()

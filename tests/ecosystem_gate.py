"""Opt-in integration of the pinned ecosystem tools with a freshly run K1 gate.

All source/binaries come from operator-controlled local paths. No downloads,
remote credentials, service deployment or production claims.
"""
import argparse
import hashlib
import json
from pathlib import Path
import socket
import subprocess
import tempfile
import time

from k1_gate import run_gate, build, require
from integrations.raqim_replay import canonical, export

REPO=Path(__file__).resolve().parents[1]
DB={
    "lib/ادعاء.burhan":"f4b72dad1045877a172fda01d4988c1130c88545",
    "lib/قاعدة.burhan":"c5164216bddfc7cccc5a2b3860e561b535e33f34",
    "lib/شجرة_بحث.burhan":"232300592fe5daf84899c3517d3c9c9c8377a20e",
    "lib/حقل_قاعدة.burhan":"c551afa5112dcc1b80f6355707be8e15dbb9d0c3",
}
MIRSAD={
    "بوابة.burhan":"ca9cbb90a32bbbc80cad85f515a6f828dce00db1",
    "بروتوكول.burhan":"f88ac1b7e78fd19cc242b3de0ec970028130be02",
    "جلسة.burhan":"06dff2c9698b91032efe90bf9a028c6f326babf1",
    "تنفيذ.burhan":"60e576c5cf9681fe9880c85e49a764ec0132cf4b",
}
MAZAL={
    "معزل":"30b528cf8b95420cfaf8c6896d4c5f1a7b4e6acd2a20a7248ef556c9ff8855ba",
    "مزود/أدوات/برهان":"a9af838daaca1457e2a413fb385f002ecb60402229ad2df9c3e06e37942ded28",
    "مزود/واسم/مشغل/واسم-تشغيل":"1cf7f2f89eb558577b2e5f70dfdaf9e102f3f7762b2916da12be7e115a68e76f",
    "مزود/وكيل.md":"17b800d95982da901ba46c73eac1eff4b126efef7e449baeea97ece07df4e119",
    "أمثلة/مرحبا.wasm":"ce63627e46ce1d018bc592d41269a619fb1441afb0728164821e14879f70f6d4",
}

def copy_pinned(src,dst,manifest):
    for path,sha in manifest.items():
        b=(src/path).read_bytes()
        require(hashlib.sha1(b"blob "+str(len(b)).encode()+b"\0"+b).hexdigest()==sha,"unpinned source "+path)
        out=dst/path
        out.parent.mkdir(exist_ok=True,parents=True)
        out.write_bytes(b)

def db_gate(seed,src,tmp,digest):
    copy_pinned(src,tmp,DB)
    script=tmp/"tayf-evidence.burhan"
    script.write_bytes((REPO/"integrations/bdb-evidence.burhan").read_bytes())
    binary=tmp/"evidence"
    build(seed,script,binary)
    snapshot=tmp/"k1.bdb"
    expected="tayf-k1-verified=صحيح\nproof-nodes=5\ntayf-production-certified=مجهول\n"
    for mode in ("write","read"):
        out=subprocess.check_output((binary,mode,snapshot,digest),text=True,timeout=10)
        require(out==expected,"Burhan-DB verdict mismatch")
    bad=subprocess.run((binary,"read",snapshot,"0"*64),capture_output=True,timeout=10)
    require(bad.returncode!=0,"Burhan-DB accepted wrong source reference")
    return {"status":"pass","evidence_sha256":digest,
            "snapshot_sha256":hashlib.sha256(snapshot.read_bytes()).hexdigest(),
            "proof_nodes":5,"verified":"صحيح","production":"مجهول"}

def mazal_gate(src,tmp):
    for path,sha in MAZAL.items():
        require(hashlib.sha256((src/path).read_bytes()).hexdigest()==sha,"unpinned Mazal input: "+path)
    binary=src/"معزل"
    module=src/"أمثلة/مرحبا.wasm"
    sha=MAZAL["أمثلة/مرحبا.wasm"]
    audit=tmp/"isolated"
    out=subprocess.check_output((binary,"run",src/"مزود",sha,module,audit),text=True,timeout=45)
    receipt=json.loads(out)
    verified=json.loads(subprocess.check_output((binary,"verify",sha,audit),text=True,timeout=45))
    require(receipt==verified==json.loads((audit/"result.json").read_text()),"Mazal receipt mismatch")
    require(receipt.get("schema")=="mazal.result.v1" and receipt.get("backend")=="burhan-wasm-isolated-v1"
            and receipt.get("exit_status")==0 and receipt.get("module_sha256")==sha,"Mazal run failed")
    for name in ("stdout","stderr"):
        data=(audit/name).read_bytes()
        require(receipt[name]=={"file":name,"bytes":len(data),"sha256":hashlib.sha256(data).hexdigest()},
                "Mazal stream mismatch")
    require((audit/"stdout").read_bytes()=="مرحبًا من مَعْزَل\n".encode(),"unexpected isolated output")
    # Modify only the locally produced disposable output and require verification failure.
    (audit/"stdout").write_bytes(b"tampered")
    rejected=subprocess.run((binary,"verify",sha,audit),capture_output=True,timeout=45)
    require(rejected.returncode!=0,"Mazal accepted tampered stdout")
    return {"status":"pass","receipt":receipt,"tampered_stdout_rejected":True}

class DAP:
    def __init__(self,sock):
        self.socket=sock
        self.file=sock.makefile("rb")
        self.seq=0

    def recv(self):
        line=self.file.readline(64)
        if not line.startswith(b"Content-Length: ") or not line.endswith(b"\r\n"):
            raise RuntimeError("bad DAP frame")
        n=int(line[len(b"Content-Length: "):].strip())
        if not 1<=n<=65536 or self.file.readline(4)!=b"\r\n":
            raise RuntimeError("bad DAP length")
        b=self.file.read(n)
        require(len(b)==n,"truncated DAP")
        return json.loads(b)

    def request(self,command,args=None):
        self.seq+=1
        b=json.dumps({"seq":self.seq,"type":"request","command":command,"arguments":args or {}}).encode()
        self.socket.sendall(b"Content-Length: "+str(len(b)).encode()+b"\r\n\r\n"+b)
        body=self.recv()
        require(body.get("request_seq")==self.seq and body.get("type")=="response" and body.get("success"),
                "DAP rejected "+command)
        return body.get("body",{})

    def event(self,name):
        b=self.recv()
        require(b.get("type")=="event" and b.get("event")==name,"DAP event mismatch "+name)
        return b.get("body",{})

def mirsad_gate(seed,src,tmp,report):
    copy_pinned(src,tmp,MIRSAD)
    source=tmp/"tayf-replay.burhan"
    source.write_bytes((REPO/"integrations/mirsad-replay.burhan").read_bytes())
    binary=tmp/"replay"
    build(seed,source,binary)
    fault=report["modes"]["fault"]
    f=fault["page_faults"][0]
    before={"cr3":f[0],"cr2":f[1],"error":f[2],"cpl":f[3],"private":fault["user_writes"][0][4]}
    after={"cr3":fault["cr3_history"][1],"private":fault["private_data_values"][1]}
    with socket.socket() as reserve:
        reserve.bind(("127.0.0.1",0))
        port=reserve.getsockname()[1]
    args=(binary,str(port),source,str(before["cr3"]),str(after["cr3"]),str(before["cr2"]),
          str(before["error"]),str(before["private"]),str(after["private"]))
    proc=subprocess.Popen(args,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    try:
        for _ in range(100):
            try:
                sock=socket.create_connection(("127.0.0.1",port),timeout=1)
                break
            except ConnectionRefusedError:
                if proc.poll() is not None:
                    raise RuntimeError("Mirsad exited before connection")
                time.sleep(.01)
        else:
            raise RuntimeError("Mirsad unavailable")
        with sock:
            sock.settimeout(5)
            dap=DAP(sock)
            dap.request("initialize")
            dap.request("launch",{"program":str(source)})
            dap.event("initialized")
            bp=dap.request("setBreakpoints",{"source":{"path":str(source)},"breakpoints":[{"line":17}]})
            require(bp["breakpoints"][0]["verified"],"Mirsad breakpoint rejected")
            dap.request("configurationDone")
            require(dap.event("stopped")["reason"]=="breakpoint","Mirsad breakpoint event")
            def variables():
                body=dap.request("variables",{"variablesReference":1})
                return {v["name"]:int(v["value"]) for v in body["variables"]}
            require(variables()==before,"Mirsad first snapshot differs")
            dap.request("next",{"threadId":1})
            require(dap.event("stopped")["reason"]=="step","Mirsad next event")
            require(variables()==after,"Mirsad second snapshot differs")
            dap.request("continue",{"threadId":1})
            require(dap.event("output")["output"]=="TAYF K1 trace replay complete\n","Mirsad output")
            require(dap.event("exited")["exitCode"]==0,"Mirsad exit")
            dap.event("terminated")
            dap.request("disconnect")
        require(proc.wait(timeout=5)==0,"Mirsad process failed")
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
        proc.communicate()
    return {"status":"pass","mode":"read_only_trace_replay","snapshots":[before,after]}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ("seed","rukn-root","bdb-root","mirsad-root","mazal-root","raqim-root"):
        p.add_argument("--"+name,type=Path,required=True)
    p.add_argument("--evidence-out",type=Path,help="new local directory for verified evidence exports")
    a=p.parse_args()
    with tempfile.TemporaryDirectory(prefix="tayf-ecosystem-") as d:
        root=Path(d)
        for child in ("rukn","bdb","mirsad","mazal"):
            (root/child).mkdir()
        report=run_gate(a.seed.resolve(strict=True),a.rukn_root.resolve(strict=True),root/"rukn")
        digest=hashlib.sha256(canonical(report)).hexdigest()
        db=db_gate(a.seed.resolve(strict=True),a.bdb_root.resolve(strict=True),root/"bdb",digest)
        print("BURHAN_DB_L0=PASS",flush=True)
        mazal=mazal_gate(a.mazal_root.resolve(strict=True),root/"mazal")
        print("MAZAL_RUN_VERIFY=PASS",flush=True)
        mirsad=mirsad_gate(a.seed.resolve(strict=True),a.mirsad_root.resolve(strict=True),root/"mirsad",report)
        print("MIRSAD_DAP_REPLAY=PASS",flush=True)
        session=export(report)
        path=root/"raqim.json"
        path.write_text(json.dumps(session,ensure_ascii=False))
        subprocess.run(("node",REPO/"tests/raqim_contract.mjs",a.raqim_root.resolve(strict=True),path),
                       check=True,timeout=20)
        result={"schema":"tayf.ecosystem.u4.v1","k1_report_sha256":digest,
                "burhan_db":db,"mazal":mazal,"mirsad":mirsad,
                "raqim":{"status":"pass","events":len(session["events"]),"mode":"offline_contract"}}
        if a.evidence_out:
            target=a.evidence_out
            target.mkdir(mode=0o700,exist_ok=False)
            (target/"k1.json").write_bytes(canonical(report))
            (target/"k1.bdb").write_bytes((root/"bdb/k1.bdb").read_bytes())
            (target/"raqim.json").write_bytes(path.read_bytes())
            (target/"ecosystem.json").write_bytes(canonical(result))
        print(json.dumps(result,ensure_ascii=False,sort_keys=True))

if __name__=="__main__":
    main()

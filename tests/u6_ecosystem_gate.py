"""Single local gate: K2 + actual Mirsad/Raqim + U6 devices + Iksir in Mazal + Burhan-DB.
All external inputs pinned, no deployment, no Linux boots claimed.
"""
import argparse,hashlib,json,subprocess,tempfile,shutil
from pathlib import Path
from k1_gate import build,require
from k2_gate import gate as k2
from ecosystem_gate import DB,MAZAL,copy_pinned
from burhan_oracle import SEED_SHA256
from accelerator_u5_gate import run as q8
from u6_workload import run as workload
ROOT=Path(__file__).resolve().parents[1]
WASM_SEED="be0c00ef6e7c18f79e7e521d7ae8986cbf7b2ae2cf8074a0878e05126310d877"
def sha(data):return hashlib.sha256(data).hexdigest()
def canonical(d):return json.dumps(d,sort_keys=True,separators=(",",":"),ensure_ascii=False).encode()
def execute(a,root):
    require(sha(a.seed.read_bytes())==SEED_SHA256 and sha(a.wasm_seed.read_bytes())==WASM_SEED,"unpinned compiler")
    for path,digest in MAZAL.items():require(sha((a.mazal_root/path).read_bytes())==digest,"unpinned Mazal "+path)
    for d in ("rukn","db"): (root/d).mkdir()
    k=k2(a.seed,a.rukn_root,root/"rukn")
    w=workload();wp=root/"workload.json";wp.write_bytes(canonical(w))
    live=subprocess.check_output(["python3",str(ROOT/"tests/live_gate.py"),"--seed",a.seed,"--image",root/"rukn/normal.img","--mirsad-root",a.mirsad_root,"--raqim-root",a.raqim_root,"--workload-report",wp],cwd=ROOT,text=True,timeout=40)
    l=json.loads(live.splitlines()[-1]);require(l["workload"]==w,"live workload mismatch")
    print("U6_K2_MIRSAD_RAQIM=PASS",flush=True)
    values,accelerators=q8()
    src=ROOT/"tests/fixtures/iksir-q8-oracle.برهان";source=src.read_text()
    native=root/"q8-native";build(a.seed,src,native)
    expected=tuple(map(int,subprocess.check_output([native],text=True,timeout=10).splitlines()))
    require(expected==values and len(values)==33,"native Burhan Q8 mismatch")
    manager=a.mazal_root/"مزود/أدوات/برهان";runner=a.mazal_root/"مزود/واسم/مشغل/واسم-تشغيل"
    mazal=a.mazal_root/"معزل";provider=a.mazal_root/"مزود"
    outputs=[];receipts=[]
    # Keep Mazal's original CPU/fuel limits; three independent 11-row shards.
    for i in range(3):
        shard=root/f"q8-{i}.برهان";binary=root/f"q8-{i}.wasm";audit=root/f"audit-{i}"
        shard.write_text(source.replace("اجعل صفوف = 33",f"اجعل صفوف = {11*(i+1)}").replace("اجعل صف = 0",f"اجعل صف = {11*i}"))
        subprocess.run([manager,"compile-target","wasm",runner,a.wasm_seed,shard,binary],check=True,timeout=90)
        digest=sha(binary.read_bytes())
        receipt=json.loads(subprocess.check_output([mazal,"run",provider,digest,binary,audit],text=True,timeout=45))
        verified=json.loads(subprocess.check_output([mazal,"verify",digest,audit],text=True,timeout=45))
        require(receipt==verified==json.loads((audit/"result.json").read_text()) and receipt["exit_status"]==0 and receipt["module_sha256"]==digest and receipt["backend"]=="burhan-wasm-isolated-v1","Mazal receipt")
        for name in ("stdout","stderr"):
            data=(audit/name).read_bytes()
            require(receipt[name]=={"file":name,"bytes":len(data),"sha256":sha(data)},"Mazal stream integrity")
        rows=tuple(map(int,(audit/"stdout").read_text().splitlines()))
        require(len(rows)==11 and rows==values[11*i:11*(i+1)],"Mazal shard mismatch")
        outputs.extend(rows);receipts.append(receipt)
    require(tuple(outputs)==values,"Mazal total Q8 mismatch")
    tampered=root/"audit-tampered";shutil.copytree(root/"audit-0",tampered)
    (tampered/"stdout").write_bytes(b"tampered")
    require(subprocess.run([mazal,"verify",receipts[0]["module_sha256"],tampered],capture_output=True,timeout=45).returncode!=0,"Mazal tamper accepted")
    print("U6_IKSIR_MAZAL_Q8=PASS (33/33)",flush=True)
    payload={"schema":"tayf.u6.ecosystem.payload.v1","k2_report_sha256":sha(canonical(k)),"k2_images":len(k["modes"]),
             "live":l,"workload":w,"q8":{"values":list(values),"native_burhan_rows":33,**accelerators},
             "mazal":{"rows":len(outputs),"receipts":receipts,"tamper_rejected":True}}
    digest=sha(canonical(payload))
    db=root/"db";copy_pinned(a.bdb_root,db,DB)
    script=db/"u6.burhan";script.write_bytes((ROOT/"integrations/bdb-u6.burhan").read_bytes())
    exe=db/"proof";build(a.seed,script,exe);snapshot=db/"u6.bdb"
    wanted="tayf-u6-local-verified=صحيح\nproof-nodes=5\ntayf-production-certified=مجهول\n"
    for mode in ("write","read"):
        require(subprocess.check_output([exe,mode,snapshot,digest],text=True,timeout=10)==wanted,"Burhan-DB proof")
    require(subprocess.run([exe,"read",snapshot,"0"*64],capture_output=True,timeout=10).returncode!=0,"Burhan DB wrong digest accepted")
    print("U6_BURHAN_DB=PASS",flush=True)
    return {"schema":"tayf.u6.ecosystem.v1","payload":payload,"payload_sha256":digest,"burhan_db":{
        "local_verified":"صحيح","production":"مجهول","proof_nodes":5,"snapshot_sha256":sha(snapshot.read_bytes()),"wrong_digest_rejected":True}},snapshot.read_bytes()
def main():
    p=argparse.ArgumentParser(description=__doc__)
    for n in ("seed","wasm-seed","rukn-root","bdb-root","mirsad-root","raqim-root","mazal-root"):p.add_argument("--"+n,type=Path,required=True)
    p.add_argument("--evidence-out",type=Path)
    a=p.parse_args()
    for n in ("seed","wasm_seed","rukn_root","bdb_root","mirsad_root","raqim_root","mazal_root"):setattr(a,n,getattr(a,n).resolve(strict=True))
    with tempfile.TemporaryDirectory(prefix="tayf-u6-") as d:result,snapshot=execute(a,Path(d))
    if a.evidence_out:
        a.evidence_out.mkdir(mode=0o700,exist_ok=False);(a.evidence_out/"ecosystem.json").write_bytes(canonical(result)+b"\n");(a.evidence_out/"u6.bdb").write_bytes(snapshot)
    print(json.dumps(result,sort_keys=True,ensure_ascii=False))
if __name__=="__main__":main()

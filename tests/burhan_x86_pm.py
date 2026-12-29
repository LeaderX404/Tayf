"""Rebuild authentic Rukn images, compare native IA32 and run original verifiers."""
import argparse,hashlib,json,subprocess,tempfile
from pathlib import Path
from burhan_devices import ROOT
from burhan_oracle import SEED_SHA256
from k1_gate import run_gate,IMAGES as K1
from k2_gate import gate as k2_gate,IMAGES as K2
from x86_pm_reference import Machine
from universal.rv32 import Trap

def transport(blob,budget=200000):
    sectors=[(i//512,blob[i:i+512]) for i in range(0,len(blob),512) if i==0 or any(blob[i:i+512])]
    return f"{budget}\n{len(blob)}\n{len(sectors)}\n"+"".join(f"{i}\n{c.hex()}\n" for i,c in sectors)

def exact_report(m):
    return json.loads(json.dumps({**m.report(),"timer_trace":m.timer_trace,"batched_iterations":m.batched_iterations}))

def run_native(exe,blob,budget=200000,timeout=90):
    return subprocess.run([exe],input=transport(blob,budget),text=True,capture_output=True,timeout=timeout)

def gate_k1(seed,rukn,root,exe,probe):
    report=run_gate(seed,rukn,root)
    for name,digest in K1.items():
        blob=(root/(name+".img")).read_bytes()
        m=Machine(blob);m.run()
        native=run_native(exe,blob)
        assert native.returncode==0,(name,native.stderr)
        got=json.loads(native.stdout)
        assert got==exact_report(m),(name,got,exact_report(m))
        p=run_native(probe,blob);assert p.returncode==0,(name,p)
        ok,info,private=p.stdout.splitlines()
        assert ok=="1" and json.loads(info)==got and private=="123,0",(name,p)
        (root/("native-"+name+".serial")).write_bytes(bytes.fromhex(got["serial_hex"]))
        print(f"RUKN K1 {name}: {got['steps']} instructions, report and RAM exact",flush=True)
    subprocess.run([root/"verifier",root/"native-fault.serial",root/"native-normal.serial"],check=True,timeout=30)
    b=(root/"fault.img").read_bytes()
    old=bytes.fromhex("c7050440010007800100");new=bytes.fromhex("c7050440010007700100")
    assert b.count(old)==1
    p=run_native(probe,b.replace(old,new));assert p.returncode==0,p
    ok,info,private=p.stdout.splitlines()
    out=bytes.fromhex(json.loads(info)["serial_hex"])
    assert b"P1 PAGE FAULT" in out and b"P2 RING3 PRIVATE" not in out and b"K1 PASS" not in out,(p,private)
    print("TAYF_BURHAN_X86_K1=3/3 (both pinned images and shared-page corruption; original verifier PASS)",flush=True)

def gate_k2(seed,rukn,root,exe):
    reports=k2_gate(seed,rukn,root)
    for name,digest in K2.items():
        blob=(root/(name+".img")).read_bytes()
        budget=50_000_000 if name in ("timer","control") else 200000
        ref=Machine(blob);ref.run(budget)
        p=run_native(exe,blob,budget)
        assert p.returncode==0,(name,p.stderr)
        result=json.loads(p.stdout)
        assert result==exact_report(ref),(name,result,exact_report(ref))
        (root/("native-"+name+".serial")).write_bytes(bytes.fromhex(result["serial_hex"]))
        print(f"RUKN K2 {name}: {result['steps']} instructions, report exact",flush=True)
    for verifier,names in (("k2",("fault","normal","alt","bad")),("schedule",("switch","early","schedule-fault")),("timer",("timer","control"))):
        subprocess.run([root/("verify-"+verifier),*[root/("native-"+n+".serial") for n in names]],check=True,timeout=30)
    print("TAYF_BURHAN_X86_K2=9/9 (three original verifiers PASS)",flush=True)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--seed",required=True,type=Path);p.add_argument("--rukn-root",required=True,type=Path)
    p.add_argument("--k2",action="store_true")
    a=p.parse_args();seed=a.seed.resolve(strict=True);rukn=a.rukn_root.resolve(strict=True)
    assert hashlib.sha256(seed.read_bytes()).hexdigest()==SEED_SHA256
    with tempfile.TemporaryDirectory(prefix="tayf-native-ia32-") as d:
        d=Path(d);exe=d/"runner";probe=d/"probe"
        for name,out in (("تشغيل-إكس32.برهان",exe),("اختبار-إكس32.برهان",probe)):
            src=ROOT/"أصلي"/name
            subprocess.run([seed,"--check",src],check=True,timeout=30)
            subprocess.run([seed,src,"-o",out],check=True,timeout=30)
        k1=d/"k1";k1.mkdir()
        gate_k1(seed,rukn,k1,exe,probe)
        if a.k2:
            k2=d/"k2";k2.mkdir();gate_k2(seed,rukn,k2,exe)
if __name__=="__main__":main()

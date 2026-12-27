"""Opt-in external comparator execution; never substitutes a missing engine."""
import argparse,hashlib,json,shutil,subprocess,tempfile
from pathlib import Path
from differential_u6 import elf
from universal.elf64 import Process
from u6_workload import gpu_workload
def digest(path):
    with Path(path).open("rb") as f:return hashlib.file_digest(f,"sha256").hexdigest()
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--gem5-riscv64");p.add_argument("--gem5-aarch64");p.add_argument("--gpgpu-app",type=Path);p.add_argument("--require-all",action="store_true")
    a=p.parse_args();root=Path(__file__).resolve().parents[1];result={}
    with tempfile.TemporaryDirectory() as d:
        out=Path(d)
        for name,arch,engine in (("riscv64",243,a.gem5_riscv64),("aarch64",183,a.gem5_aarch64)):
            q=shutil.which(engine) if engine else None
            if not q:result["gem5-"+name]={"status":"blocked","reason":"architecture-enabled gem5 binary not supplied"};continue
            version=subprocess.run([q,"--version"],capture_output=True,timeout=15)
            if version.returncode:raise RuntimeError("gem5 version unavailable")
            n=0;corpus=[]
            for i in range(8):
                data=elf(arch,i*7+13,i*17+3,bool(i&1));path=out/f"{name}-{i}.elf";path.write_bytes(data);path.chmod(0o700)
                corpus.append(hashlib.sha256(data).digest());code,expected=Process(data).run();stdout=out/f"{name}-{i}.bin"
                proc=subprocess.run([q,"--outdir="+str(out/f"{name}-{i}-gem5"),str(root/"tools/gem5_u6.py"),name,str(path),str(stdout)],capture_output=True,timeout=60)
                if proc.returncode!=code or not stdout.is_file() or stdout.read_bytes()!=expected or b"TAYF_GEM5_EVENT" not in proc.stdout:raise AssertionError("gem5 mismatch: "+str(proc.stderr[-200:]))
                n+=1
            result["gem5-"+name]={"status":"pass","matches":n,"binary_sha256":digest(q),"version":version.stdout.decode(errors="replace").strip(),"corpus_sha256":hashlib.sha256(b"".join(corpus)).hexdigest()}
        if not a.gpgpu_app:result["gpgpu-sim"]={"status":"blocked","reason":"CUDA fixture compiled for GPGPU-Sim not supplied"}
        else:
            proc=subprocess.run([str(a.gpgpu_app.resolve(strict=True))],capture_output=True,timeout=120)
            log=proc.stdout+proc.stderr;expected="TAYF_GPU_VALUES "+" ".join(map(str,gpu_workload()["values"]))
            if proc.returncode or expected.encode() not in proc.stdout.splitlines() or b"gpu_tot_sim_cycle" not in log:raise AssertionError("GPGPU-Sim evidence mismatch")
            result["gpgpu-sim"]={"status":"pass","semantic_outputs":8,"fixture_sha256":digest(a.gpgpu_app),"raw_log_sha256":hashlib.sha256(log).hexdigest()}
    print(json.dumps({"schema":"tayf.competitors.u6.v1",**result},sort_keys=True))
    if a.require_all and any(v["status"]!="pass" for v in result.values()):raise SystemExit(77)
if __name__=="__main__":main()

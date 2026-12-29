"""Rebuild nine pinned Rukn K2 images and run all three original verifiers."""
import argparse,hashlib,json,subprocess,tempfile
from pathlib import Path
from k1_gate import FILES as K1,build,require
from burhan_oracle import SEED_SHA256
from x86_pm_reference import Machine
FILES={**K1,
"boot/build-k2.burhan":"f12e44203a4fe0d6031b72472a0e1366216f0593",
"boot/صور.burhan":"85e0d3ad06c2c6ae6711d7dc1dda02b9171cd0f1",
"boot/build-rkp-demo.burhan":"c59587c485eb812bdfeee86059500bc1c74769e6",
"boot/build-rkp-schedule.burhan":"a4d5b323d06c02b43cc2c322bcd6cbd31ec1a82e",
"boot/build-rkp-timer.burhan":"8db49fac296056f3423b5a1a16ecc73fd995e881",
"tests/verify-k2.burhan":"9a8818d4a527c85d0855c49febad185a5fc83ae3",
"tests/verify-schedule.burhan":"0336673309b3515abf735c62343657b47321a4ea",
"tests/verify-timer.burhan":"d1bd266486cd7397f520be928c6a393549304bad"}
IMAGES={
"fault":"32c5a00c14c4c51ea7f823042b9b55912a133298d3b206cc2270c4907dd7925c",
"normal":"abbfd6968148b04fea6bd556b63c74ade992045b125e45cece67236cca7594f0",
"alt":"8e649ab6219a207e2a20256293cbb0074958160f943875b55f837627404f9705",
"bad":"414150fab4ad0e79e751b9fbf38095ad3214859b9977a6cdfeefbaa3159b8a2d",
"switch":"ce427832f073ae4746e905448af0c3007426c3cff88415a7a9bde06c119a7ec7",
"early":"0a9266e017a03122ddefee8a4bfbdd58186f3bfc22d1935cb81321736e4d4176",
"schedule-fault":"806a44593482db0adc91ec954c66052af64efe4cf539e25dff1d9eaa13e0c7da",
"timer":"bde5cc089b6e0b79758e26fd1219ea92d03f35854e5322001ffb8bd6fe9cda4a",
"control":"eac0c130a02da60615d15291511a33d0717307c805530ceda77048cba448d799"}
def gate(seed,src,root):
    require(hashlib.sha256(seed.read_bytes()).hexdigest()==SEED_SHA256,"unpinned compiler")
    for path,digest in FILES.items():
        data=(src/path).read_bytes()
        require(hashlib.sha1(b"blob "+str(len(data)).encode()+b"\0"+data).hexdigest()==digest,"unpinned "+path)
        p=root/path;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(data)
    groups={"demo":("first-normal","first-fault","second","second-alt"),"schedule":("p1","p1-fault","p2","p2-early"),"timer":("busy","peer")}
    def call(program,*args):subprocess.run((root/program,*args),check=True,timeout=30)
    for g,names in groups.items():
        name="build-rkp-"+g
        build(seed,root/"boot"/(name+".burhan"),root/name)
        for n in names:call(name,n,root/(n+".rkp.hex"))
    # Malformed RKP header declaring an excessive payload; original negative witness.
    (root/"bad-length.rkp.hex").write_bytes(b"524b5031f90f0000ab")
    build(seed,root/"boot/build-k2.burhan",root/"build-k2")
    cases={"fault":("first-fault","second"),"normal":("first-normal","second"),"alt":("first-normal","second-alt"),"bad":("first-normal","bad-length"),"switch":("p1","p2","schedule"),"early":("p1","p2-early","schedule"),"schedule-fault":("p1-fault","p2","schedule"),"timer":("busy","peer","timer"),"control":("busy","peer","schedule")}
    reports={}
    for name,(a,b,*mode) in cases.items():
        img=root/(name+".img");call("build-k2",img,root/(a+".rkp.hex"),root/(b+".rkp.hex"),*mode)
        data=img.read_bytes();require(hashlib.sha256(data).hexdigest()==IMAGES[name],"image hash "+name)
        m=Machine(data);serial=m.run(50_000_000 if name in ("timer","control") else 200_000)
        require(m.halted and m.cpl==0 and (name=="bad" or m.cr0&0x80010001==0x80010001),"halt/paging "+name)
        require(m.disk_reads==[(1,32,0x8000)],"EDD read "+name)
        require(bool(m.ring3_entries)==(name!="bad"),"ring3 "+name)
        (root/(name+".serial")).write_bytes(serial)
        reports[name]={**m.report(),"image_sha256":IMAGES[name],"irq0_count":m.timer.delivered,"timer_cpl3_count":sum(t[0]==3 for t in m.timer_trace),"batched_iterations":m.batched_iterations}
    require(reports["timer"]["timer_cpl3_count"]>0 and reports["control"]["irq0_count"]==0,"timer control")
    for verifier,names in (("k2",("fault","normal","alt","bad")),("schedule",("switch","early","schedule-fault")),("timer",("timer","control"))):
        name="verify-"+verifier;build(seed,root/"tests"/(name+".burhan"),root/name);call(name,*(root/(n+".serial") for n in names))
    return {"schema":"tayf.rukn.k2.gate.v1","rukn_commit":"446f5852a43443fbe21ea360aee68b5d60eb15c1","original_verifiers":3,"modes":reports}
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--seed",type=Path,required=True);p.add_argument("--rukn-root",type=Path,required=True);p.add_argument("--evidence-out",type=Path)
    a=p.parse_args()
    with tempfile.TemporaryDirectory(prefix="tayf-k2-") as d:r=gate(a.seed.resolve(),a.rukn_root.resolve(),Path(d))
    result=json.dumps(r,sort_keys=True)
    if a.evidence_out:a.evidence_out.write_text(result+"\n")
    print(result)
if __name__=="__main__":main()

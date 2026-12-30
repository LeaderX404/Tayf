"""Byte-exact KVM ARM64 FDT differential tests; no claim of KVM_RUN."""
import random,subprocess,tempfile,sys
from pathlib import Path
from contextlib import ExitStack
from unittest.mock import patch
import tools.make_board as native
from board_reference import build as reference
from test_board import parse
from test_boot_plan import header

def rejected(fn):
    try:
        fn()
    except (ValueError,TypeError):
        return
    raise AssertionError("invalid KVM board accepted")

def main():
    rng=random.Random(0x4b564d46)
    m=(1<<64)-1
    cases=[None,(0,0),(0x40000000,0x40000001),(m,m),(0,m),(m,0),(1<<32,(1<<32)-1)]
    cases.extend((rng.getrandbits(64),rng.getrandbits(64)) for _ in range(128))
    for bounds in cases:
        image=native.build(bounds)
        assert image==reference(bounds),bounds
        tree=parse(image)
        assert tree["/interrupt-controller@8000000"]["compatible"]==b"arm,gic-v3\0"
        if bounds is None:
            assert "linux,initrd-start" not in tree["/chosen"]
        else:
            assert tuple(int.from_bytes(tree["/chosen"][k],"big") for k in ("linux,initrd-start","linux,initrd-end"))==bounds
    bad=["","0","2,0,0,0,0","0,0,1,0,0","1,-1,0,0,0","1,4294967296,0,0,0","1,0,0,0,4294967296","1,00,0,0,0","1,1.5,0,0,0","1,0,0,0,0,0"]
    for wire in bad:
        p=subprocess.run([str(native._WORKER)],input=wire+"\n",capture_output=True,text=True,timeout=5)
        assert p.returncode!=0 and not p.stdout.startswith("d00dfeed"),wire
    for bounds in [(-1,0),(0,1<<64),(1.5,2)]:
        rejected(lambda:native.build(bounds))
    with patch.object(native,"_WORKER",native._WORKER.parent/"missing-board-worker"):
        rejected(lambda:native.build(None))
    malformed=[subprocess.CompletedProcess([],1,"","failure"),subprocess.CompletedProcess([],0,"",""),
      subprocess.CompletedProcess([],0,"a\nb\n",""),subprocess.CompletedProcess([],0,"D00DFEED\n",""),
      subprocess.CompletedProcess([],0,"d00dfeed"+"00"*56+"\n","")]
    for r in malformed:
        with patch.object(native.subprocess,"run",return_value=r):
            rejected(lambda:native.build(None))
    with patch.object(native.subprocess,"run",side_effect=subprocess.TimeoutExpired("worker",5)):
        rejected(lambda:native.build(None))
    # Exercise actual production planner transport, with no C command
    # permitted, and verify that broken workers and changed input fail closed.
    with tempfile.TemporaryDirectory() as d:
        root=Path(d)
        image,rd,out=(root/n for n in ("Image","initrd","out.dtb"))
        image.write_bytes(header())
        rd.write_bytes(b"test")
        args=["make_board.py","--image",str(image),"--initrd",str(rd),"--out",str(out)]
        real_run=subprocess.run
        calls=[]
        def workers_only(command,*a,**kw):
            assert Path(command[0]).resolve() in (native._WORKER,native._PLANNER),command
            calls.append(Path(command[0]).name)
            return real_run(command,*a,**kw)
        with patch.object(sys,"argv",args),patch.object(native.subprocess,"run",side_effect=workers_only):
            native.main()
        assert calls==["tayf-kvm-board","tayf-kvm-plan"]*2,calls
        assert out.read_bytes()==reference((0x40600000,0x40600004))
        out.unlink()
        with ExitStack() as stack:
            inp=native.opened(stack,image,64)
            init=native.opened(stack,rd,0)
            tree=reference((0,0))
            wire=f"64,{len(tree)},4\n{header().hex()}\n{tree[:40].hex()}\n"
            response=real_run([native._PLANNER],input=wire,text=True,capture_output=True,check=True).stdout
            for malformed_plan in ("",response.rstrip(),response.replace("ram_base=","unknown="),
                        response.replace("image_file_bytes=64","image_file_bytes=65"),
                        response.replace("initrd_end=0x40600004","initrd_end=0x40600005"),
                        response.replace("x1=0","x1=00"),response+"extra=1\n"):
                with patch.object(native.subprocess,"run",return_value=subprocess.CompletedProcess([],0,malformed_plan,"")):
                    rejected(lambda:native.plan(native._PLANNER,inp,tree,init))
        def mutate(command,*a,**kw):
            result=workers_only(command,*a,**kw)
            if Path(command[0])==native._PLANNER:
                image.write_bytes(header()+b"changed")
            return result
        with patch.object(sys,"argv",args),patch.object(native.subprocess,"run",side_effect=mutate):
            rejected(native.main)
        assert not out.exists()
    print("TAYF_KVM_BOARD_NATIVE_PLAN=4/4 native worker calls, 7/7 malformed responses rejected, 1/1 changed input rejected")
    print(f"TAYF_BURHAN_KVM_BOARD={len(cases)}/{len(cases)} byte-exact FDT; {len(bad)+3}/{len(bad)+3} malformed inputs; {len(malformed)+2}/{len(malformed)+2} fail-closed")
if __name__=="__main__":main()

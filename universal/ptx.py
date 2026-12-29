"""Host transport for the bounded native Burhan PTX 6.0 interpreter."""
from .rv32 import Trap
from .fabric import Fabric

def run(source,fabric,lanes,actor="gpu"):
    if type(source) is not str or len(source)>65536 or type(lanes) is not int or not 1<=lanes<=1024:
        raise Trap("PTX budget")
    if type(fabric) is not Fabric:raise Trap("PTX fabric")
    import subprocess
    from pathlib import Path
    worker=Path(__file__).resolve().parents[1]/"build/tayf-ptx"
    if not worker.is_file():raise Trap("native PTX worker missing: make build/tayf-ptx BURHAN_SEED=...")
    raw=source.encode("utf-8")
    if not 0<len(raw)<=65536:raise Trap("PTX source encoding budget")
    windows=fabric._windows.get(actor,())
    image=fabric.snapshot()
    chunks=[(i,image[i:i+512]) for i in range(0,len(image),512) if any(image[i:i+512])]
    src_chunks=[raw[i:i+512].hex() for i in range(0,len(raw),512)]
    lines=[f"{fabric.size},{lanes},{len(windows)},{len(chunks)},{len(src_chunks)}"]
    lines.extend(f"{w.start},{w.size},{int(bool(w.read))},{int(bool(w.write))}" for w in windows)
    for addr,data in chunks:lines.extend((str(addr),data.hex()))
    lines.extend(src_chunks)
    try:
        p=subprocess.run([worker],input="\n".join(lines)+"\n",text=True,capture_output=True,check=True,timeout=60)
        header,*writes=p.stdout.splitlines()
        ok,n,minimum,maximum,number,loads,stores,shared_loads,shared_stores,barriers,divergence,total=map(int,header.split(","))
        if ok not in (0,1) or number!=len(writes) or not 1<=n<=1024 or not 0<=minimum<=maximum<=total<=2000000 or min(loads,stores,shared_loads,shared_stores,barriers,divergence)<0:
            raise ValueError("PTX native report")
        pending={}
        for line in writes:
            addr,value=map(int,line.split(","))
            if addr in pending or addr%4 or not 0<=value<=0xffffffff:raise ValueError("PTX native store")
            fabric.check(actor,addr,4,True)
            pending[addr]=value.to_bytes(4,"little")
    except (OSError,subprocess.SubprocessError,ValueError) as e:
        raise Trap("native PTX execution rejected or failed") from e
    for addr,data in pending.items():fabric.write(actor,addr,data)
    if not ok:raise Trap("native PTX guest trap")
    return {"lanes":lanes,"loads":loads,"stores":stores,"instructions_per_lane":n,"lane_steps":total,
            "min_lane_steps":minimum,"max_lane_steps":maximum,"shared_loads":shared_loads,
            "shared_stores":shared_stores,"barriers":barriers,"divergent_rounds":divergence}

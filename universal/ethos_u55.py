"""Host transport for the native Burhan Ethos-U55 command interpreter."""
import struct
from .rv32 import Trap
from .fabric import Fabric

def run(words,fabric,regions,actor="npu"):
    if type(words) is not bytes or not 4<=len(words)<=4096 or len(words)%4:
        raise Trap("Ethos-U55 command budget")
    if type(fabric) is not Fabric:
        raise Trap("Ethos-U55 fabric")
    import subprocess
    from pathlib import Path
    worker=Path(__file__).resolve().parents[1]/"build/tayf-ethos"
    if not worker.is_file():raise Trap("native Ethos worker missing: make build/tayf-ethos BURHAN_SEED=...")
    stream=struct.unpack("<"+"I"*(len(words)//4),words)
    windows=fabric._windows.get(actor,())
    image=fabric.snapshot()
    chunks=[(i,image[i:i+512]) for i in range(0,len(image),512) if any(image[i:i+512])]
    mappings=[(i,*regions[i]) for i in range(8) if i in regions]
    rows=[f"{fabric.size},{len(windows)},{len(chunks)},{len(mappings)},{len(stream)}"]
    rows.extend(f"{w.start},{w.size},{int(bool(w.read))},{int(bool(w.write))}" for w in windows)
    for addr,data in chunks:rows.extend((str(addr),data.hex()))
    rows.extend(",".join(map(str,m)) for m in mappings)
    rows.append(",".join(map(str,stream)))
    try:
        p=subprocess.run([worker],input="\n".join(rows)+"\n",text=True,capture_output=True,check=True,timeout=60)
        header,*writes=p.stdout.splitlines()
        ok,copies,count,pools,outputs,visits,dma=map(int,header.split(","))
        if ok not in (0,1) or count!=len(stream) or min(copies,pools,outputs,visits,dma)<0:
            raise ValueError("native Ethos report")
        pending=[]
        for line in writes:
            addr,data=line.split(",")
            a=int(addr);b=bytes.fromhex(data)
            fabric.check(actor,a,len(b),True)
            pending.append((a,b))
    except (OSError, subprocess.SubprocessError, ValueError) as e:
        raise Trap("native Ethos execution failed") from e
    for addr,data in pending:fabric.write(actor,addr,data)
    fabric.dma_bytes+=dma
    if not ok:raise Trap("native Ethos command rejected")
    return {"dma_commands":copies,"words":count,"pool_commands":pools,"pool_outputs":outputs,"pool_samples":visits}

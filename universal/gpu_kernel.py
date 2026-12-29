"""Bounded vendor-neutral SIMT kernel ISA, not CUDA/PTX or physical timing."""
from .rv32 import Trap
from .fabric import Fabric

MASK=0xFFFFFFFF
OPS={"gid":1,"imm":2,"add":3,"mul":3,"lt":3,"jz":2,"jmp":1,"ld":2,"st":2,"halt":0}


def dispatch(fabric,actor,program,work_items,lanes=32,budget=100000):
    if type(fabric) is not Fabric or type(program) is not tuple or not 1<=len(program)<=256:
        raise Trap("GPU kernel bounds")
    if any(type(x) is not int for x in (lanes,work_items,budget)) or not 1<=lanes<=64 or not 1<=work_items<=4096 or not 1<=budget<=100000:
        raise Trap("GPU launch bounds")
    for insn in program:
        if type(insn) is not tuple or not insn or type(insn[0]) is not str or insn[0] not in OPS or len(insn)!=1+OPS[insn[0]] or any(type(x) is not int for x in insn[1:]):
            raise Trap("invalid GPU opcode/operand")
        op,*args=insn
        use=args if op in ("add","mul","lt","ld","st","gid") else args[:1] if op in ("imm","jz") else []
        if any(not 0<=v<16 for v in use):
            raise Trap("GPU register index")
        if op in ("jz","jmp") and not 0<=args[-1]<len(program):
            raise Trap("GPU branch target")
        if op=="imm" and not -(1<<31)<=args[1]<=MASK:
            raise Trap("GPU immediate")
    # Transfer only: native code performs instruction execution, SIMT scheduling,
    # permission checks and the write set, including writes before a guest trap.
    import subprocess
    from pathlib import Path
    worker=Path(__file__).resolve().parents[1]/"build/tayf-simt"
    if not worker.is_file():
        raise Trap("native SIMT worker missing: make build/tayf-simt BURHAN_SEED=...")
    regions=fabric._windows.get(actor,())
    image=fabric.snapshot()
    chunks=[(i,image[i:i+512]) for i in range(0,len(image),512) if any(image[i:i+512])]
    opcodes={k:i for i,k in enumerate(OPS)}
    rows=[f"{fabric.size},{work_items},{lanes},{budget},{len(regions)},{len(chunks)},{len(program)}"]
    rows.extend(f"{w.start},{w.size},{int(bool(w.read))},{int(bool(w.write))}" for w in regions)
    for i,data in chunks:rows.extend((str(i),data.hex()))
    rows.extend(",".join(map(str,(opcodes[op],*args))) for op,*args in program)
    try:
        p=subprocess.run([worker],input="\n".join(rows)+"\n",text=True,capture_output=True,check=True,timeout=60)
        header,*writes=p.stdout.splitlines()
        status,issues,divergent,executed,n=map(int,header.split(","))
        if status not in (0,1) or n!=len(writes) or not 0<=issues<=budget or min(divergent,executed)<0:
            raise ValueError("invalid native report")
        pending={}
        for w in writes:
            addr,value=map(int,w.split(","))
            if addr in pending or addr%4 or not 0<=value<=MASK:
                raise ValueError("invalid native store")
            fabric.check(actor,addr,4,True)
            pending[addr]=value.to_bytes(4,"little")
    except (OSError, subprocess.SubprocessError, ValueError) as e:
        raise Trap("native SIMT execution failed") from e
    for addr,data in pending.items():fabric.write(actor,addr,data)
    if not status:raise Trap("native SIMT guest trap")
    return {"warp_issues":issues,"divergent_issues":divergent,"lane_instructions":executed}

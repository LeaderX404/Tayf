"""Bounded vendor-neutral SIMT kernel ISA, not CUDA/PTX or physical timing."""
from universal.rv32 import Trap, sx
from universal.fabric import Fabric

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
    issues=divergent=executed=0
    for base in range(0,work_items,lanes):
        active=min(lanes,work_items-base)
        regs=[[0]*16 for _ in range(active)]
        pcs=[0]*active
        while any(p is not None for p in pcs):
            eligible={p for p in pcs if p is not None}
            if len(eligible)>1: divergent+=1
            pc=min(eligible)
            if not 0<=pc<len(program) or issues>=budget:
                raise Trap("GPU PC/issue budget")
            op,*args=program[pc]
            for lane in range(active):
                if pcs[lane]!=pc:
                    continue
                r=regs[lane]
                nxt=pc+1
                if op=="gid": r[args[0]]=base+lane
                elif op=="imm": r[args[0]]=args[1]&MASK
                elif op in ("add","mul","lt"):
                    rd,a,b=args
                    r[rd]=((r[a]+r[b]) if op=="add" else r[a]*r[b] if op=="mul" else int(sx(r[a],32)<sx(r[b],32)))&MASK
                elif op=="ld":
                    rd,a=args
                    if r[a]&3: raise Trap("GPU misaligned load")
                    r[rd]=int.from_bytes(fabric.read(actor,r[a],4),"little")
                elif op=="st":
                    a,rs=args
                    if r[a]&3: raise Trap("GPU misaligned store")
                    fabric.write(actor,r[a],r[rs].to_bytes(4,"little"))
                elif op=="jmp": nxt=args[0]
                elif op=="jz" and not r[args[0]]: nxt=args[1]
                elif op=="halt": nxt=None
                pcs[lane]=nxt
                executed+=1
            issues+=1
    return {"warp_issues":issues,"divergent_issues":divergent,"lane_instructions":executed}

"""NVIDIA PTX virtual ISA witness, straight-line integer lanes, not SASS/CUDA.
Supported .version/.target/.address_size/.entry, registers, lane ID and
global load/store on bounded Fabric. No scheduler timing, barriers or branches.
"""
import re
from .rv32 import Trap
OPS={"mov.u32":(32,1),"mov.u64":(64,1),"add.u32":(32,2),"add.u64":(64,2),
     "mul.lo.u32":(32,2),"mul.lo.s32":(32,2),"add.s32":(32,2),"mul.wide.u32":(64,2),"ld.global.u32":(32,1),"ld.global.s8":(32,1),"st.global.u32":(0,2)}
def run(source,fabric,lanes,actor="gpu"):
    if type(source) is not str or len(source)>65536 or type(lanes) is not int or not 1<=lanes<=1024:raise Trap("PTX budget")
    source=re.sub(r"//[^\n]*","",source)
    m=re.fullmatch(r"\s*\.version\s+6\.0\s+\.target\s+sm_50\s+\.address_size\s+64\s+(?:\.visible\s+)?\.entry\s+[A-Za-z_][A-Za-z_0-9]*\s*\(\s*\)\s*\{([^{}]*)\}\s*",source)
    if not m:raise Trap("unsupported PTX module")
    regs={};code=[]
    for statement in m[1].split(";"):
        st=statement.strip()
        if not st:continue
        d=re.fullmatch(r"\.reg\s+\.u(32|64)\s+(%[a-zA-Z_]+)<([0-9]+)>",st)
        if d:
            if code or not 1<=int(d[3])<=64:raise Trap("PTX register declaration")
            for i in range(int(d[3])):
                name=d[2]+str(i)
                if name in regs:raise Trap("PTX duplicate register")
                regs[name]=int(d[1])
            continue
        if st=="ret":code.append(("ret",[]));continue
        op,sep,args=st.partition(" ")
        if not sep or op not in OPS:raise Trap("unsupported PTX opcode")
        parts=[a.strip() for a in args.split(",")]
        if len(parts)!= (2 if op=="st.global.u32" else OPS[op][1]+1):raise Trap("PTX operands")
        code.append((op,parts))
    if len(code)>1024 or not code or code[-1][0]!="ret" or any(op=="ret" for op,_ in code[:-1]):raise Trap("PTX control")
    stores=0;loads=0
    for lane in range(lanes):
        values={}
        def val(z,bits):
            if z in ("%tid.x","%ntid.x","%ctaid.x"):
                if bits!=32:raise Trap("PTX special register width")
                return {"%tid.x":lane,"%ntid.x":lanes,"%ctaid.x":0}[z]
            if z in regs:
                if regs[z]!=bits or z not in values:raise Trap("PTX register width/initialization")
                return values[z]
            if re.fullmatch(r"(?:0[xX][0-9a-fA-F]+|[0-9]+)",z):
                v=int(z,16 if z[:2].lower()=="0x" else 10)
                if v<1<<bits:return v
            raise Trap("PTX operand")
        def addr(z,align=4):
            if not z.startswith("[") or not z.endswith("]"):raise Trap("PTX address syntax")
            v=val(z[1:-1].strip(),64)
            if v%align:raise Trap("PTX alignment")
            return v
        for op,a in code:
            if op=="ret":break
            bits=OPS[op][0]
            if op=="st.global.u32":
                fabric.write(actor,addr(a[0]),val(a[1],32).to_bytes(4,"little"));stores+=1;continue
            if regs.get(a[0])!=bits:raise Trap("PTX destination")
            if op=="ld.global.u32":v=int.from_bytes(fabric.read(actor,addr(a[1]),4),"little");loads+=1
            elif op=="ld.global.s8":v=int.from_bytes(fabric.read(actor,addr(a[1],1),1),"little",signed=True);loads+=1
            elif op.startswith("mov."):v=val(a[1],bits)
            elif op.startswith("add."):v=val(a[1],bits)+val(a[2],bits)
            else:v=val(a[1],32)*val(a[2],32)
            values[a[0]]=v&((1<<bits)-1)
    return {"lanes":lanes,"loads":loads,"stores":stores,"instructions_per_lane":len(code)}

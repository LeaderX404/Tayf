"""Bounded PTX 6.0 integer CTA interpreter (virtual ISA, not NVIDIA SASS).
Deterministic lane scheduling, predication, branches, shared memory and bar.sync 0.
No GPU timing, atomics, floating point, warp voting or inter-CTA synchronization.
"""
import re
from universal.rv32 import Trap
OPS={"mov.u32":(32,1),"mov.u64":(64,1),"add.u32":(32,2),"add.u64":(64,2),
     "mul.lo.u32":(32,2),"mul.lo.s32":(32,2),"add.s32":(32,2),"mul.wide.u32":(64,2),
     "ld.global.u32":(32,1),"ld.global.s8":(32,1),"st.global.u32":(0,2),
     "ld.shared.u32":(32,1),"st.shared.u32":(0,2),
     "setp.lt.u32":(1,2),"setp.eq.u32":(1,2),"setp.ne.u32":(1,2)}
def run(source,fabric,lanes,actor="gpu"):
    if type(source) is not str or len(source)>65536 or type(lanes) is not int or not 1<=lanes<=1024:raise Trap("PTX budget")
    source=re.sub(r"//[^\n]*","",source)
    m=re.fullmatch(r"\s*\.version\s+6\.0\s+\.target\s+sm_50\s+\.address_size\s+64\s+(?:\.visible\s+)?\.entry\s+[A-Za-z_][A-Za-z_0-9]*\s*\(\s*\)\s*\{([^{}]*)\}\s*",source)
    if not m:raise Trap("unsupported PTX module")
    regs={};code=[];labels={};symbols={};shared=bytearray()
    for statement in m[1].split(";"):
        st=statement.strip()
        while True:
            lab=re.match(r"^([A-Za-z_][A-Za-z_0-9]*):\s*",st)
            if not lab:break
            if lab[1] in labels:raise Trap("PTX duplicate label")
            labels[lab[1]]=len(code);st=st[lab.end():]
        if not st:continue
        d=re.fullmatch(r"\.reg\s+\.(u32|u64|pred)\s+(%[a-zA-Z_]+)<([0-9]+)>",st)
        if d:
            if code or labels or not 1<=int(d[3])<=64:raise Trap("PTX register declaration")
            for i in range(int(d[3])):
                name=d[2]+str(i)
                if name in regs:raise Trap("PTX duplicate register")
                regs[name]={"u32":32,"u64":64,"pred":1}[d[1]]
            continue
        d=re.fullmatch(r"\.shared\s+\.align\s+4\s+\.b8\s+([A-Za-z_][A-Za-z_0-9]*)\[([0-9]+)\]",st)
        if d:
            n=int(d[2])
            if code or labels or d[1] in symbols or n%4 or not 4<=n<=49152-len(shared):raise Trap("PTX shared declaration")
            symbols[d[1]]=len(shared);shared.extend(bytes(n));continue
        pred=None
        guard=re.match(r"^@(!?)(%[A-Za-z_][A-Za-z_0-9]*)\s+",st)
        if guard:
            if regs.get(guard[2])!=1:raise Trap("PTX predicate")
            pred=(guard[2],not bool(guard[1]));st=st[guard.end():]
        if st=="ret":code.append(("ret",[],pred));continue
        if st=="bar.sync 0":
            if pred:raise Trap("predicated barrier unsupported")
            code.append(("bar",[],None));continue
        op,sep,args=st.partition(" ")
        if op=="bra" and sep:
            code.append((op,[args.strip()],pred));continue
        if not sep or op not in OPS:raise Trap("unsupported PTX opcode")
        parts=[a.strip() for a in args.split(",")]
        if len(parts)!=(2 if op.startswith("st.") else OPS[op][1]+1):raise Trap("PTX operands")
        code.append((op,parts,pred))
    if len(code)>1024 or not code or code[-1][0]!="ret" or code[-1][2] is not None:raise Trap("PTX control")
    if any(op=="bra" and (a[0] not in labels or labels[a[0]]>=len(code)) for op,a,_ in code):raise Trap("PTX branch target")
    pcs=[0]*lanes;values=[{} for _ in range(lanes)];counts=[0]*lanes;waiting={};finished=set()
    ready=bytearray(len(shared));stores=loads=shared_loads=shared_stores=barriers=divergent_rounds=0
    total=0
    while len(finished)<lanes:
        active=[i for i in range(lanes) if i not in finished and i not in waiting]
        if not active:
            # Deliberately require all CTA lanes at the same barrier.
            if len(waiting)!=lanes or len(set(waiting.values()))!=1:raise Trap("PTX divergent barrier")
            waiting.clear();barriers+=1;continue
        if len({pcs[i] for i in active})>1:divergent_rounds+=1
        for lane in active:
            pc=pcs[lane]
            if pc>=len(code) or total>=2_000_000:raise Trap("PTX instruction budget")
            op,a,pred=code[pc];pcs[lane]+=1;counts[lane]+=1;total+=1;vmap=values[lane]
            def val(z,bits):
                if z in ("%tid.x","%ntid.x","%ctaid.x"):
                    if bits!=32:raise Trap("PTX special register width")
                    return {"%tid.x":lane,"%ntid.x":lanes,"%ctaid.x":0}[z]
                if z in regs:
                    if regs[z]!=bits or z not in vmap:raise Trap("PTX register width/initialization")
                    return vmap[z]
                if z in symbols and bits==64:return symbols[z]
                if re.fullmatch(r"(?:0[xX][0-9a-fA-F]+|[0-9]+)",z):
                    v=int(z,16 if z[:2].lower()=="0x" else 10)
                    if v<1<<bits:return v
                raise Trap("PTX operand")
            def addr(z,align=4):
                if not z.startswith("[") or not z.endswith("]"):raise Trap("PTX address syntax")
                v=val(z[1:-1].strip(),64)
                if v%align:raise Trap("PTX alignment")
                return v
            if pred and bool(val(pred[0],1))!=pred[1]:continue
            if op=="ret":finished.add(lane);continue
            if op=="bar":waiting[lane]=pc;continue
            if op=="bra":pcs[lane]=labels[a[0]];continue
            if op=="st.global.u32":
                fabric.write(actor,addr(a[0]),val(a[1],32).to_bytes(4,"little"));stores+=1;continue
            if op=="st.shared.u32":
                pos=addr(a[0]);data=val(a[1],32).to_bytes(4,"little")
                if pos>len(shared)-4:raise Trap("PTX shared bounds")
                shared[pos:pos+4]=data;ready[pos:pos+4]=b"\1"*4;shared_stores+=1;continue
            bits=OPS[op][0]
            if regs.get(a[0])!=bits:raise Trap("PTX destination")
            if op=="ld.global.u32":v=int.from_bytes(fabric.read(actor,addr(a[1]),4),"little");loads+=1
            elif op=="ld.global.s8":v=int.from_bytes(fabric.read(actor,addr(a[1],1),1),"little",signed=True);loads+=1
            elif op=="ld.shared.u32":
                pos=addr(a[1])
                if pos>len(shared)-4 or not all(ready[pos:pos+4]):raise Trap("PTX shared bounds/initialized")
                v=int.from_bytes(shared[pos:pos+4],"little");shared_loads+=1
            elif op.startswith("mov."):v=val(a[1],bits)
            elif op.startswith("add."):v=val(a[1],bits)+val(a[2],bits)
            elif op.startswith("setp."):
                x,y=val(a[1],32),val(a[2],32);v=int({"lt":x<y,"eq":x==y,"ne":x!=y}[op.split(".")[1]])
            else:v=val(a[1],32)*val(a[2],32)
            vmap[a[0]]=v&((1<<bits)-1)
    if waiting:raise Trap("PTX unreleased barrier")
    return {"lanes":lanes,"loads":loads,"stores":stores,"instructions_per_lane":len(code),
            "lane_steps":total,"min_lane_steps":min(counts),"max_lane_steps":max(counts),
            "shared_loads":shared_loads,"shared_stores":shared_stores,"barriers":barriers,"divergent_rounds":divergent_rounds}

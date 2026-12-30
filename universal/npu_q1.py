"""Iksir Q1 contract: packed signs, groupwise abs-mean scale and FP32 output."""
import math
import struct
from .accelerators import MAX_DIM
from .rv32 import Trap

def f32(x):
    try:
        y=struct.unpack("<f",struct.pack("<f",x))[0]
    except (OverflowError,struct.error,TypeError) as exc:
        raise Trap("Q1 float range") from exc
    if not math.isfinite(y):
        raise Trap("Q1 nonfinite value")
    return y


def q1(packed,activations,scales,rows,cols,group=32):
    if any(type(x) is not int for x in (rows,cols,group)) or not 1<=rows<=MAX_DIM or not 8<=group<=cols<=MAX_DIM or group%8 or cols%group:
        raise Trap("Q1 group shape")
    groups=cols//group
    if type(packed) is not bytes or len(packed)!=rows*cols//8 or len(activations)!=cols or len(scales)!=rows*groups:
        raise Trap("Q1 operand shape")
    # Python only converts the public numeric API into IEEE-754 input words.
    # All arithmetic, rounding, and sign products execute in Burhan.
    import subprocess
    from pathlib import Path
    def word(x):
        return struct.unpack("<I",struct.pack("<f",f32(x)))[0]
    acts=tuple(map(word,activations))
    scale_words=tuple(map(word,scales))
    worker=Path(__file__).resolve().parents[1]/"build/tayf-q1"
    if not worker.is_file():
        raise Trap("native Q1 worker missing: make build/tayf-q1 BURHAN_SEED=...")
    # The pinned runtime uses an arena. Independent output rows can be
    # transferred in bounded batches without changing any computation.
    output,dots=[],[]
    popcount=0
    try:
        for base in range(0,rows,32):
            limit=min(base+32,rows)
            lines=[f"{limit-base},{cols},{group}",",".join(map(str,acts))]
            for row in range(base,limit):
                lines.append(",".join(map(str,packed[row*(cols//8):(row+1)*(cols//8)])))
                lines.append(",".join(map(str,scale_words[row*groups:(row+1)*groups])))
            p=subprocess.run([worker],input="\n".join(lines)+"\n",text=True,capture_output=True,check=True,timeout=60)
            counts,*result=p.stdout.splitlines()
            count=int(counts)
            if count!=(limit-base)*cols//8 or len(result)!=limit-base:
                raise ValueError("native Q1 report")
            popcount+=count
            for line in result:
                bits,*values=map(int,line.split(","))
                if not 0<=bits<=0xffffffff or bits>>23&255==255 or len(values)!=groups or any(abs(v)>group or (v-group)%2 for v in values):
                    raise ValueError("invalid Q1 output")
                output.append(struct.unpack("<f",struct.pack("<I",bits))[0])
                dots.append(tuple(values))
    except (OSError,subprocess.SubprocessError,ValueError,struct.error) as exc:
        raise Trap("native Q1 rejected input or failed") from exc
    return {"output":tuple(output),"dots":tuple(dots),"popcount_ops":popcount}


def iksir_fixture(rows=3,cols=64):
    if type(rows) is not int or type(cols) is not int or not 1<=rows<=MAX_DIM or not 32<=cols<=MAX_DIM or cols%32:
        raise Trap("Iksir Q1 fixture shape")
    import subprocess
    from pathlib import Path
    worker=Path(__file__).resolve().parents[1]/"build/tayf-q1"
    try:
        p=subprocess.run([worker],input=f"{rows},{cols},-1\n",text=True,
                         capture_output=True,check=True,timeout=60)
        lines=[tuple(map(int,line.split(","))) for line in p.stdout.splitlines()]
        if p.stderr or len(lines)!=1+rows*2 or len(lines[0])!=cols:
            raise ValueError("Q1 fixture shape")
        weights=bytearray()
        scales=[]
        def decode(word):
            if not 0<=word<=0xffffffff or word>>23&255==255:
                raise ValueError("Q1 fixture FP32")
            return struct.unpack("<f",struct.pack("<I",word))[0]
        for i in range(rows):
            w,s=lines[1+2*i:3+2*i]
            if len(w)!=cols//8 or len(s)!=cols//32:
                raise ValueError("Q1 fixture row shape")
            weights.extend(w)
            scales.extend(map(decode,s))
        return bytes(weights),tuple(map(decode,lines[0])),tuple(scales)
    except (OSError,subprocess.SubprocessError,ValueError,struct.error) as e:
        raise Trap("native Q1 fixture execution failed") from e


def dma_q1(fabric,actor,weights,acts,scales,output,rows,cols,group=32):
    if any(type(x) is not int for x in (rows,cols,group)) or not 1<=rows<=MAX_DIM or not 8<=group<=cols<=MAX_DIM or group%8 or cols%group:
        raise Trap("Q1 group shape")
    w=fabric.read(actor,weights,rows*cols//8)
    x=struct.unpack("<"+"f"*cols,fabric.read(actor,acts,cols*4))
    s=struct.unpack("<"+"f"*(rows*cols//group),fabric.read(actor,scales,rows*cols//group*4))
    fabric.check(actor,output,rows*4,True)
    result=q1(w,x,s,rows,cols,group)
    fabric.write(actor,output,struct.pack("<"+"f"*rows,*result["output"]))
    return result

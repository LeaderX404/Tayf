"""Iksir Q1 contract: packed signs, groupwise abs-mean scale and FP32 output."""
import math
import struct
from universal.accelerators import MAX_DIM
from universal.rv32 import Trap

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
    acts=tuple(f32(x) for x in activations)
    scales=tuple(f32(x) for x in scales)
    if any(s<0 for s in scales):
        raise Trap("Q1 negative scale")
    activation_bytes=bytearray()
    act_scales=[]
    for start in range(0,cols,group):
        total=0.0
        for a in acts[start:start+group]:
            total=f32(total+abs(a))
        act_scales.append(f32(total/group))
        for pos in range(start,start+group,8):
            bits=0
            for a in acts[pos:pos+8]:
                bits=(bits<<1)|int(a>=0)
            activation_bytes.append(bits)
    output,dots=[],[]
    for row in range(rows):
        row_sum=0.0
        row_dots=[]
        for g in range(groups):
            start=g*group//8
            dot=0
            for b in range(start,start+group//8):
                equal=(~(packed[row*cols//8+b]^activation_bytes[b]))&255
                dot+=2*equal.bit_count()-8
            row_dots.append(dot)
            row_sum=f32(row_sum+f32(f32(dot*scales[row*groups+g])*act_scales[g]))
        output.append(row_sum)
        dots.append(tuple(row_dots))
    return {"output":tuple(output),"dots":tuple(dots),"popcount_ops":rows*cols//8}


def iksir_fixture(rows=3,cols=64):
    if type(rows) is not int or type(cols) is not int or not 1<=rows<=MAX_DIM or not 32<=cols<=MAX_DIM or cols%32:
        raise Trap("Iksir Q1 fixture shape")
    weights=bytearray(rows*cols//8)
    for row in range(rows):
        for col in range(cols):
            if (row*19+col*7)%11>=5:
                weights[row*cols//8+col//8]|=1<<(7-col%8)
    acts=tuple(f32((i%101-50)/50.0) for i in range(cols))
    return bytes(weights),acts,(f32(0.05),)*(rows*cols//32)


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

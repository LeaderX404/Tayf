"""Arm Ethos-U55 public command-stream DMA and restricted MaxPool2D.
Synchronous functional model; no weight decoder, convolution or cycle timing.
Region bases are provisioned by the host and restricted by Fabric windows.
"""
import struct
from universal.rv32 import Trap

# TRM 102420_0200_02_en, command tables 4-112/4-113.
POOL0={0x100,0x101,0x102,0x103,0x104,0x105,0x107,0x109,0x10a,0x10b,0x10c,0x10f,
       0x111,0x112,0x113,0x114,0x118,0x11a,0x11b,0x11c,0x11f,0x120,0x121,0x122,0x125,0x126,0x127}
POOL1=set(range(0x4000,0x4007))|set(range(0x4010,0x4017))

def pool(params,fabric,regions,actor):
    required=POOL0-{0x10c,0x11c}|{0x4000,0x4004,0x4005,0x4006,0x4010,0x4014,0x4015,0x4016}
    if not required<=params.keys():raise Trap("Ethos-U55 pool missing parameters")
    # One NHWC UINT8 tile, padding zero, unit stride/dilation, identical quantization.
    if any(params[k] for k in (0x100,0x101,0x102,0x103,0x105,0x107,0x114,0x122,0x125)) or params[0x109]!=params[0x118] or params[0x109]>255:
        raise Trap("Ethos-U55 pool unsupported format")
    h,w,c=params[0x10b]+1,params[0x10a]+1,params[0x104]+1
    oh,ow,oc=params[0x112]+1,params[0x111]+1,params[0x113]+1
    kh,kw=params[0x121]+1,params[0x120]+1
    if not 1<=h<=64 or not 1<=w<=64 or not 1<=c<=64 or not 1<=kh<=8 or not 1<=kw<=8 or (oh,ow,oc)!=(h-kh+1,w-kw+1,c) or min(oh,ow)<1 or oh*ow*c*kh*kw>2_000_000:
        raise Trap("Ethos-U55 pool geometry")
    if (params[0x11a]+1,params[0x11b]+1)!=(ow,oh) or params.get(0x10c,h-1)!=h-1 or params.get(0x11c,oh-1)!=oh-1:
        raise Trap("Ethos-U55 pool tiling")
    if any(params.get(k,0) for k in (0x4001,0x4002,0x4003,0x4011,0x4012,0x4013)) or (params[0x4004],params[0x4005],params[0x4006])!=(c,w*c,1) or (params[0x4014],params[0x4015],params[0x4016])!=(c,ow*c,1):
        raise Trap("Ethos-U55 pool strides")
    lo,hi=params[0x126],params[0x127]
    if not 0<=lo<=hi<=255:raise Trap("Ethos-U55 activation")
    def address(region,offset,n):
        r,o=params[region],params[offset]
        if r>=8 or r not in regions:raise Trap("Ethos-U55 pool region")
        a,size=regions[r]
        if not 0<=o<=size-n:raise Trap("Ethos-U55 pool range")
        return a+o
    src=address(0x10f,0x4000,h*w*c);dst=address(0x11f,0x4010,oh*ow*c)
    data=fabric.read(actor,src,h*w*c);result=bytearray()
    for y in range(oh):
        for x in range(ow):
            for k in range(c):
                v=max(data[((y+dy)*w+x+dx)*c+k] for dy in range(kh) for dx in range(kw))
                result.append(min(hi,max(lo,v)))
    fabric.write(actor,dst,bytes(result))
    return len(result),oh*ow*c*kh*kw

def run(words,fabric,regions,actor="npu"):
    if type(words) is not bytes or not 4<=len(words)<=4096 or len(words)%4:raise Trap("Ethos-U55 command budget")
    stream=struct.unpack("<"+"I"*(len(words)//4),words)
    i=0;params={};copies=0;pools=outputs=visits=0
    while i<len(stream):
        w=stream[i];i+=1;op=w&65535;param=w>>16
        if op in (0x0130,0x0131):
            if param>=8 or param not in regions:raise Trap("Ethos-U55 DMA region")
            params[op]=param
        elif op in (0x4030,0x4031,0x4032):
            if param or i>=len(stream):raise Trap("Ethos-U55 CMD1 payload")
            params[op]=stream[i];i+=1
        elif op==0x0010:
            if param or not all(k in params for k in (0x0130,0x0131,0x4030,0x4031,0x4032)):raise Trap("Ethos-U55 DMA_START")
            n=params[0x4032]
            for r,a in ((0x0130,0x4030),(0x0131,0x4031)):
                base,length=regions[params[r]]
                if not 0<n<=length-params[a]:raise Trap("Ethos-U55 region bounds")
            fabric.dma(actor,regions[params[0x0130]][0]+params[0x4030],regions[params[0x0131]][0]+params[0x4031],n);copies+=1
        elif op in POOL0:params[op]=param
        elif op in POOL1:
            if param or i>=len(stream):raise Trap("Ethos-U55 pool CMD1 payload")
            params[op]=stream[i];i+=1
        elif op==0x0005 and param==0:
            a,b=pool(params,fabric,regions,actor);pools+=1;outputs+=a;visits+=b
        elif op==0x0011 and param==0: # DMA_WAIT, transfers complete synchronously
            pass
        elif op==0x0000 and param==0xffff and i==len(stream):
            return {"dma_commands":copies,"words":len(stream),"pool_commands":pools,"pool_outputs":outputs,"pool_samples":visits}
        else:raise Trap("unsupported Ethos-U55 command")
    raise Trap("Ethos-U55 STOP required")

"""Arm Ethos-U55 public command-stream DMA subset (CMD0/CMD1).
Synchronous functional DMA only; no MAC, tensor pipeline or cycle timing.
Region bases are provisioned by the host and restricted by Fabric windows.
"""
import struct
from .rv32 import Trap
def run(words,fabric,regions,actor="npu"):
    if type(words) is not bytes or not 4<=len(words)<=4096 or len(words)%4:raise Trap("Ethos-U55 command budget")
    stream=struct.unpack("<"+"I"*(len(words)//4),words)
    i=0;params={};copies=0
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
        elif op==0x0011 and param==0: # DMA_WAIT, transfers complete synchronously
            pass
        elif op==0x0000 and param==0xffff and i==len(stream):
            return {"dma_commands":copies,"words":len(stream)}
        else:raise Trap("unsupported Ethos-U55 command")
    raise Trap("Ethos-U55 STOP required")

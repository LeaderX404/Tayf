"""Ethos-U55 native DMA and restricted MaxPool command-stream differential."""
import random
import struct
from universal.fabric import Fabric, Window
from universal.rv32 import Trap
from universal.ethos_u55 import run
from ethos_u55_reference import run as reference
from u6_workload import pool_stream

def main():
    rng=random.Random(0x4554484f)
    count=0
    size=32768
    def words(*v):return struct.pack("<"+"I"*len(v),*v)
    def dma(n,src=0,dst=0):
        return words(0x0130,0x00010131,0x4030,src,0x4031,dst,0x4032,n,0x10,0x11,0xffff0000)
    def check(stream,regions,windows,initial):
        nonlocal count
        results=[];snap=[]
        for fn in (run,reference):
            f=Fabric(size,{"host":(Window(0,size,True,True),),"npu":windows})
            f.write("host",0,initial)
            try:results.append(fn(stream,f,regions))
            except Trap:results.append(None)
            snap.append((f.snapshot(),f.dma_bytes))
        assert results[0]==results[1] and snap[0]==snap[1],(stream.hex(),regions,results)
        count+=3
    for _ in range(100):
        h,w,ch=rng.randint(1,16),rng.randint(1,16),rng.randint(1,16)
        kh,kw=rng.randint(1,min(h,8)),rng.randint(1,min(w,8))
        data=rng.randbytes(h*w*ch);out=(h-kh+1)*(w-kw+1)*ch
        stream=pool_stream(h,w,ch,kh,kw);regions={0:(0,len(data)),1:(16384,out)}
        windows=(Window(0,len(data)),Window(16384,out,False,True))
        check(stream,regions,windows,data)
        # One random command mutant, missing STOP, or truncated payload.
        ws=list(struct.unpack("<"+"I"*(len(stream)//4),stream))
        j=rng.randrange(len(ws));ws[j]^=1<<rng.randrange(32)
        check(words(*ws),regions,windows,data)
        check(stream,regions,(windows[0],Window(16384,max(1,out-1),False,True)),data)
    for n in (0,1,4,64,512,1024,4096,4097):
        for src,dst in ((0,0),(3,5),(4095,0),(0,4095)):
            check(dma(n,src,dst),{0:(0,4096),1:(4096,4096)},(Window(0,4096),Window(4096,4096,False,True)),rng.randbytes(4096))
    # Overlapping DMA and failure after a successful command.
    for n in (1,7,255,1024):
        d=dma(n)
        check(d,{0:(0,4096),1:(4,4096)},(Window(0,8192,True,True),),rng.randbytes(4096))
        check(d[:-4]+words(0xdeadbeef),{0:(0,4096),1:(4096,4096)},(Window(0,4096),Window(4096,4096,False,True)),rng.randbytes(4096))
    # Provisioned region may be larger than physical memory; each transfer is
    # still checked against the actor's real windows.
    check(dma(8),{0:(0,1<<20),1:(4096,1<<20)},(Window(0,4096),Window(4096,4096,False,True)),rng.randbytes(4096))
    check(dma(8,32),{0:(-32,4096),1:(4096,4096)},(Window(0,4096),Window(4096,4096,False,True)),rng.randbytes(4096))
    print(f"TAYF_NATIVE_ETHOS={count}/{count} report/memory/DMA comparisons, {count//3} command streams")
if __name__=="__main__":main()

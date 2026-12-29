"""Native SIMT differential including permission faults and prior stores."""
import random
import struct
from universal.fabric import Fabric,Window,Trap
from universal.gpu_kernel import dispatch
from gpu_kernel_reference import dispatch as reference

def main():
    rng=random.Random(0x53494d54)
    count=0
    def check(program,work,lanes,budget,regions=None,initial=None):
        nonlocal count
        regions=regions if regions is not None else (Window(0,1024),Window(1024,1024,True,True))
        fs=[Fabric(2048,{"host":(Window(0,2048,True,True),),"gpu":regions}) for _ in (0,1)]
        if initial is None:initial=bytes(rng.randrange(256) for _ in range(1024))
        for f in fs:f.write("host",0,initial)
        results=[]
        for f,fn in zip(fs,(dispatch,reference)):
            try:results.append(fn(f,"gpu",program,work,lanes,budget))
            except Trap:results.append(None)
        assert results[0]==results[1],(program,work,lanes,budget,results)
        assert fs[0].snapshot()==fs[1].snapshot(),(program,work,lanes,budget)
        count+=2
    prologue=(("gid",0),("imm",1,4),("mul",2,0,1),("ld",3,2))
    epilogue=(("imm",6,1024),("add",2,2,6),("st",2,3),("halt",))
    for i in range(180):
        work=rng.randrange(1,257);lanes=rng.randrange(1,65)
        value=rng.choice((0,-1,-2147483648,4294967295,rng.randrange(1<<32)))
        program=prologue+(("imm",4,value),("lt",5,0,4),("jz",5,9),
                          ("mul",3,3,4),("jmp",10),("add",3,3,4))+epilogue
        check(program,work,lanes,100000)
        # overlapping destination operands and signed comparison
        check(prologue+(("imm",4,value),("lt",3,3,4))+epilogue,work,lanes,100000)
    for work,lanes in ((1,1),(64,64),(4096,64),(65,32)):
        check((("gid",1),("halt",)),work,lanes,100000)
    for budget in (1,2,3,7,1000):
        check((("imm",0,1024),("imm",1,42),("st",0,1),("jmp",3)),1,1,budget)
    check((("imm",0,1024),("imm",1,42),("st",0,1),("imm",0,0),("st",0,1),("halt",)),1,1,100)
    check((("imm",0,3),("ld",1,0),("halt",)),1,1,100)
    check((("imm",0,1025),("st",0,0),("halt",)),1,1,100)
    check((("imm",0,0),("ld",1,0),("halt",)),1,1,100,(Window(0,2),Window(2,2)))
    check((("imm",0,42),),1,1,100)
    for bad in ((),(("bad",),),(("gid",16),),(("jmp",1),),(("imm",0,4294967296),)):
        check(bad,1,1,100)
    print(f"TAYF_NATIVE_SIMT={count}/{count} execution+memory comparisons, {count//2} launches")
if __name__=="__main__":main()

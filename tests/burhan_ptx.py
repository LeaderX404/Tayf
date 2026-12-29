"""Native textual PTX and CTA scheduling differential, including trap effects."""
import random,struct
from universal.fabric import Fabric,Window
from universal.rv32 import Trap
from universal.ptx import run
from ptx_reference import run as reference
from u6_workload import PTX

def module(body,decl=".reg .u32 %r<8>; .reg .u64 %rd<4>; .reg .pred %p<3>;",name="witness"):
    return f".version 6.0\n.target sm_50\n.address_size 64\n.visible .entry {name}() {{\n{decl}\n{body}\n}}"
def main():
    rng=random.Random(0x505458)
    count=0
    def check(source,lanes,windows=None):
        nonlocal count
        if windows is None:windows=(Window(0,8192,True,True),)
        data=rng.randbytes(4096)
        outcomes=[];snap=[]
        for fn in (run,reference):
            f=Fabric(8192,{"host":(Window(0,8192,True,True),),"gpu":windows})
            f.write("host",4096,data)
            try:outcomes.append(fn(source,f,lanes))
            except Trap:outcomes.append(None)
            snap.append(f.snapshot())
        assert outcomes[0]==outcomes[1] and snap[0]==snap[1],(source,lanes,outcomes)
        count+=2
    check(PTX,8)
    check(PTX.replace("lower: add.u32 %r1, %r0, 10;","lower: ret;"),8)
    check(PTX.replace("bra lower","bra missing"),8)
    # Mixed integer operations with large immediate values, signed byte loads,
    # predication and unsigned comparison, including 64-bit address overflow.
    for i in range(150):
        x,y=rng.getrandbits(32),rng.getrandbits(32)
        src=module(f'''// comment with arbitrary text: {{bad}}
mov.u32 %r0, %tid.x;
mov.u32 %r1, 0x{x:x};
mov.u32 %r2, {y};
mul.lo.s32 %r3, %r1, %r2;
add.s32 %r4, %r3, %r0;
setp.lt.u32 %p0, %r1, %r2;
setp.eq.u32 %p1, %r1, %r2;
setp.ne.u32 %p2, %r1, %r2;
@!%p0 mul.lo.u32 %r4, %r4, %r2;
@%p1 add.u32 %r4, %r4, 7;
@%p2 mov.u32 %r3, %ntid.x;
mul.wide.u32 %rd0, %r0, 4;
mov.u64 %rd1, 0xffffffffffffffff;
add.u64 %rd1, %rd1, 4097;
add.u64 %rd2, %rd0, %rd1;
ld.global.s8 %r5, [%rd2];
ld.global.u32 %r6, [%rd2];
add.u32 %r4, %r4, %r5;
add.u32 %r4, %r4, %r6;
st.global.u32 [%rd0], %r4;
ret;''')
        check(src,rng.randint(1,32))
    for lanes in (1,2,64,1024):
        check(module("mov.u32 %r0, %tid.x; mul.wide.u32 %rd0, %r0, 4; st.global.u32 [%rd0], %r0; ret;"),lanes)
    # Separate shared objects and multi-round barriers.
    for lanes in (1,8,32,128):
        check(module(f'''mov.u32 %r0, %tid.x; mov.u64 %rd0, x; mov.u64 %rd1, y;
mul.wide.u32 %rd2, %r0, 4; add.u64 %rd0, %rd0, %rd2; add.u64 %rd1, %rd1, %rd2;
st.shared.u32 [%rd0], %r0; bar.sync 0; ld.shared.u32 %r1, [%rd0];
st.shared.u32 [%rd1], %r1; bar.sync 0; ld.shared.u32 %r2, [%rd1];
st.global.u32 [%rd2], %r2; ret;''',
             f".reg .u32 %r<3>; .reg .u64 %rd<3>; .shared .align 4 .b8 x[{lanes*4}]; .shared .align 4 .b8 y[{lanes*4}];"),lanes)
    malformed=[
        module("mov.u32 %r0, 4294967296; ret;"),
        module("mov.u32 %r0, %r1; ret;"),
        module("mov.u64 %rd0, 0x10000000000000000; ret;"),
        module("mov.u32 %rd0, 7; ret;"),
        module("mov.u32 %r0, %tid.x; mov.u64 %rd0, 1; st.global.u32 [%rd0], %r0; ret;"),
        module("mov.u64 %rd0, 0; ld.shared.u32 %r0,[%rd0]; ret;"),
        module("bar.sync 0; ret;",".reg .u32 %r<1>; .shared .align 4 .b8 a[3];"),
        module("ret;",".reg .u32 %r<0>;"),
        module("ret;",".reg .u32 %r<65>;"),
        module("ret;",".reg .u32 %r<1>; .reg .u32 %r<1>;"),
        module("ret; ret").replace("ret; ret","ret"),
        module("bra missing; ret;"),
        module("label: label: ret;"),
        module("mov.u32 %r0, 5; @%p0 bar.sync 0; ret;"),
        module("mov.u32 %r0, 5; @%p0 ret;"),
        module("mov.u32 %r0, 5; @%p0 mov.u32 %r0, 6; ret;"),
        module("mov.u32 %r0, 5; mov.u64 %rd0, 0; st.global.u32 [%rd0], %r0; mov.u64 %rd0, 8192; st.global.u32 [%rd0], %r0; ret;"),
        module("mov.u32 %r0, 5; mov.u64 %rd0, 1; ld.global.u32 %r0, [%rd0]; ret;"),
        module("mov.u32 %r0, 5; mov.u64 %rd0, 0; st.global.u32 [%rd0], %r0; ret;").replace(".version 6.0",".version 7.0")
    ]
    for source in malformed:check(source,4)
    check(module("mov.u32 %r0, 5; mov.u64 %rd0, 0; st.global.u32 [%rd0], %r0; ret;"),4,(Window(0,2,True,True),Window(2,2,True,True)))
    print(f"TAYF_NATIVE_PTX={count}/{count} exact report/memory comparisons, {count//2} launches")
if __name__=="__main__":main()

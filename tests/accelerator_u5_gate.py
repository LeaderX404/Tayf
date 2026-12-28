"""PTX integer GEMV on Iksir's pinned input, DMA via real Ethos-U55 commands.
The unchanged Burhan Q8 oracle independently checks all 33 output rows.
"""
import argparse,hashlib,json,struct,subprocess,tempfile
from pathlib import Path
from burhan_oracle import SEED_SHA256
from k1_gate import build,require
from universal.accelerators import iksir_q8_fixture
from universal.fabric import Fabric,Window
from universal.ethos_u55 import run as dma
from universal.ptx import run as ptx
def run():
    rows,cols=33,65;w,x=iksir_q8_fixture(rows,cols)
    f=Fabric(16384,{"host":(Window(0,16384,True,True),),"npu":(Window(0,2160),Window(4096,2160,False,True)),"gpu":(Window(4096,2160),Window(8192,65),Window(12288,132,False,True))})
    f.write("host",0,bytes(v&255 for v in w)+bytes(15))
    f.write("host",8192,bytes(v&255 for v in x))
    stream=struct.pack("<11I",0x0130,0x00010131,0x4030,0,0x4031,0,0x4032,2160,0x0010,0x0011,0xffff0000)
    npu=dma(stream,f,{0:(0,2160),1:(4096,2160)})
    code=[".version 6.0\n.target sm_50\n.address_size 64\n.visible .entry q8_gemv() {",
          ".reg .u32 %r<4>;",".reg .u64 %rd<3>;",
          "mov.u32 %r0, %tid.x;","mul.wide.u32 %rd0, %r0, 65;","add.u64 %rd0, %rd0, 4096;","mov.u64 %rd1, 8192;","mov.u32 %r1, 0;"]
    for k in range(cols):
        code+=["ld.global.s8 %r2, [%rd0];","ld.global.s8 %r3, [%rd1];","mul.lo.s32 %r2, %r2, %r3;","add.s32 %r1, %r1, %r2;","add.u64 %rd0, %rd0, 1;","add.u64 %rd1, %rd1, 1;"]
    code+=["mul.wide.u32 %rd2, %r0, 4;","add.u64 %rd2, %rd2, 12288;","st.global.u32 [%rd2], %r1;","ret;","}"]
    source="\n".join(code)
    gpu=ptx(source,f,rows);values=struct.unpack("<33i",f.read("host",12288,132))
    return values,{"ptx":gpu,"ethos_u55":npu,"dma_bytes":f.dma_bytes,"ptx_sha256":hashlib.sha256(source.encode()).hexdigest()}
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--seed",type=Path,required=True);a=p.parse_args()
    require(hashlib.sha256(a.seed.read_bytes()).hexdigest()==SEED_SHA256,"seed")
    values,report=run()
    with tempfile.TemporaryDirectory() as d:
        binary=Path(d)/"oracle";build(a.seed.resolve(),Path("tests/fixtures/iksir-q8-oracle.برهان").resolve(),binary)
        ref=tuple(map(int,subprocess.check_output((binary,),text=True,timeout=10).splitlines()))
    require(values==ref and len(ref)==33,"Q8 mismatch")
    print(json.dumps({"schema":"tayf.ptx.ethos.q8.v1",**report,"rows_match":33,"accumulators":values}))
if __name__=="__main__":main()

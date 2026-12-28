"""Differential VirtIO block acceptance against the prior device engine."""
import argparse
import hashlib
from pathlib import Path
import random
import struct
import subprocess
import tempfile

from burhan_devices import Cases, ROOT, pair
from burhan_oracle import SEED_SHA256
from universal.virtio_block import Block
from universal.virtio_net import Net
from universal.rv32 import Trap


def cases():
    c = Cases("VirtIO MMIO+Block")
    rng = random.Random(0x56495254)
    for base in (0, 0xFFFF800080000000):
        for readonly in (False, True):
            for scenario in ("normal", "cycle", "ring-alias", "outside", "badflags",
                             "direction", "badheader", "overrun", "badsector", "unknown", "flush"):
                b = Block(bytearray(65536), bytes(1024), readonly, ram_base=base)
                c.add([0, *pair(base), len(b.ram), len(b.disk), int(readonly)], [10])
                def wr(off, data):
                    b.ram[off:off+len(data)] = data
                    c.add([1, off, *data], [1])
                def reg(off, value=None):
                    try:
                        r = b.reg(off, value)
                        wanted = [1, 0 if r is None else r]
                    except Trap:
                        wanted = [0, 0]
                    c.add([3, off, int(value is not None), 0 if value is None else value], wanted)
                def check():
                    c.add([5], [b.read_ops,b.write_ops,b.flush_ops,b.total_reads,b.total_writes,
                                b.total_flushes,b.status,b.irq,b.queues[0]["last"]])
                    for p, n in ((0x1000,128),(0x1100,22),(0x1200,70),(0x2000,16),
                                 (0x2200,512),(0x2500,1)):
                        c.add([2,p,n], [n,*b.ram[p:p+n]])
                    c.add([4,0,len(b.disk)], [len(b.disk),*b.disk])
                for off in (0,4,8,12,0x10,0x34,0x70,0x100,0x104):
                    reg(off)
                # An invalid acknowledgement sequence must not advance device status.
                reg(0x70,2)
                for off,v in ((0x70,1),(0x70,3),(0x20,512|32 if readonly else 512),
                              (0x24,1),(0x20,1),(0x70,11),(0x38,8)):
                    reg(off,v)
                for regoff, addr in ((0x80,base+0x1000),(0x90,base+0x1100),(0xa0,base+0x1200)):
                    hi,lo=pair(addr)
                    reg(regoff,lo);reg(regoff+4,hi)
                reg(0x44,1);reg(0x70,15)
                def post(typ, index, sector=0, malformed=""):
                    head=0
                    wr(0x2000,struct.pack("<IIQ",typ,2<<13,sector))
                    wr(0x2200,rng.randbytes(512))
                    wr(0x2500,b"\xff")
                    descriptors = [(base+0x2000,16,1,1),
                                   (base+0x2200,512,3 if typ==0 else 1,2),
                                   (base+0x2500,1,2,0)]
                    if typ==4:
                        descriptors=[(base+0x2000,16,1,1),(base+0x2500,1,2,0)]
                    if malformed=="cycle": descriptors[0]=(base+0x2000,16,1,0)
                    if malformed=="ring-alias": descriptors[0]=(base+0x1008,16,1,1)
                    if malformed=="outside": descriptors[0]=(base+65528,16,1,1)
                    if malformed=="badflags": descriptors[0]=(base+0x2000,16,4,1)
                    if malformed=="direction": descriptors[1]=(base+0x2200,512,1,2)
                    if malformed=="badheader": descriptors[0]=(base+0x2000,8,1,1)
                    for i, desc in enumerate(descriptors):
                        wr(0x1000+16*i,struct.pack("<QIHH",*desc))
                    wr(0x1104+2*((index-1)%8),struct.pack("<H",head))
                    wr(0x1102,struct.pack("<H",index+8 if malformed=="overrun" else index))
                    reg(0x50,0)
                    check()
                    reg(0x64,1)
                if scenario=="normal":
                    post(0,1)
                    post(1,2,1)
                    post(0,3,1)
                    post(4,4)
                elif scenario=="flush": post(4,1,1)
                elif scenario=="unknown": post(99,1)
                elif scenario=="badsector": post(0,1,1<<63)
                else: post(0,1,malformed=scenario)
                reg(0x44,0);reg(0x50,0);reg(0x70,0);check()
    return c


def network_cases():
    c = Cases("VirtIO MMIO+Net")
    rng = random.Random(0x4e4554)
    for base in (0, 0xFFFF800080000000):
        for loop in (False, True):
            for fault in ("none","rx-range","tx-header","rx-small","tx-direction","queue-overlap","drop"):
                devices=[Net(bytearray(65536),ram_base=base,mac=bytes([82,84,0,18,52,86+i])) for i in range(2)]
                if not loop: devices[0].connect(devices[1])
                c.add([0,int(loop),*pair(base)],[2])
                def wr(i,off,data):
                    devices[i].ram[off:off+len(data)]=data
                    c.add([1,i,off,*data],[1])
                def reg(i,off,v=None):
                    try:
                        r=devices[i].reg(off,v)
                        expected=[1,0 if r is None else r]
                    except Trap:
                        expected=[0,0]
                    c.add([3,i,off,int(v is not None),0 if v is None else v],expected)
                def setup(i):
                    for off,v in ((0x70,1),(0x70,3),(0x20,32),(0x24,1),(0x20,1),(0x70,11)):
                        reg(i,off,v)
                    for q, start in ((0,0x1000),(1,0x1400)):
                        if q==1 and fault=="queue-overlap":start=0x1000
                        reg(i,0x30,q);reg(i,0x38,8)
                        for off,a in ((0x80,base+start),(0x90,base+start+0x100),(0xa0,base+start+0x200)):
                            hi,lo=pair(a);reg(i,off,lo);reg(i,off+4,hi)
                        reg(i,0x44,1)
                    reg(i,0x70,15)
                for i in (0,1):
                    for off,n in [(256,4),(260,2),(255,1),(261,2),(256,3)]:
                        try: e=[1,devices[i].config(off,n)]
                        except Trap: e=[0,0]
                        c.add([5,i,off,n,0],e)
                    setup(i)
                target=0 if loop else 1
                if fault=="drop":
                    for _ in range(20):
                        b=rng.randbytes(60)
                        devices[target].receive(b);c.add([6,target,*b],[1])
                else:
                    addr=base+0x5000
                    size=1600
                    if fault=="rx-range":addr=base+65500
                    if fault=="rx-small":size=20
                    wr(target,0x1000,struct.pack("<QIHH",addr,size,2,0))
                    wr(target,0x1104,b"\0\0");wr(target,0x1102,b"\x01\0")
                    reg(target,0x50,0)
                data=bytearray(12)+bytearray(rng.randbytes(60))
                data[10:12]=b"\x7f\x23"  # receive-only header tail
                if fault=="tx-header":data[0]=1
                wr(0,0x6000,data)
                wr(0,0x1400,struct.pack("<QIHH",base+0x6000,len(data),2 if fault=="tx-direction" else 0,0))
                wr(0,0x1504,b"\0\0");wr(0,0x1502,b"\x01\0")
                reg(0,0x50,1)
                for i,d in enumerate(devices):
                    c.add([4,i],[d.tx_count,d.rx_count,d.dropped_frames,d.total_tx,d.total_rx,
                                 d.status,d.irq,d.queues[0]["last"],d.queues[1]["last"],len(d.frames)])
                    for p,n in ((0x1200,70),(0x1600,70),(0x5000,128),(0x6000,72)):
                        c.add([2,i,p,n],[n,*d.ram[p:p+n]])
                    reg(i,0x64,3);reg(i,0x70,0)
                    c.add([4,i],[d.tx_count,d.rx_count,d.dropped_frames,d.total_tx,d.total_rx,
                                 d.status,d.irq,d.queues[0]["last"],d.queues[1]["last"],len(d.frames)])
    return c


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--seed",type=Path,required=True)
    a=p.parse_args()
    seed=a.seed.resolve(strict=True)
    if hashlib.sha256(seed.read_bytes()).hexdigest()!=SEED_SHA256:
        raise SystemExit("unpinned compiler")
    with tempfile.TemporaryDirectory(prefix="tayf-burhan-virtio-") as d:
        exe=Path(d)/"block"
        src=ROOT/"أصلي/اختبار-قرص.برهان"
        subprocess.run([seed,"--check",src],check=True,timeout=30)
        subprocess.run([seed,src,"-o",exe],check=True,timeout=30)
        count=cases().execute(exe)
        print(f"TAYF_BURHAN_BLOCK={count}/{count} (component-only)")
        exe=Path(d)/"net"
        src=ROOT/"أصلي/اختبار-شبكة.برهان"
        subprocess.run([seed,"--check",src],check=True,timeout=30)
        subprocess.run([seed,src,"-o",exe],check=True,timeout=30)
        count=network_cases().execute(exe)
        print(f"TAYF_BURHAN_NET={count}/{count} (component-only)")


if __name__=="__main__":
    main()

"""Tayf-owned direct Linux Image loader, device-tree builder and bounded runner.

Loading/retiring kernel code is not boot acceptance. A genuine Linux init
must execute at EL0/U, prove PID1 and shut down via the modeled firmware.
The full U6 device gate additionally requires the original C block/net init.
"""
import struct,hashlib,re
from collections import deque
from .rv32 import Trap
from .rv64_linux import Machine as RV
from .a64_linux import Machine as ARM

ARCH={"riscv64":(RV,0x80000000,243,b"RSC\x05"),"aarch64":(ARM,0x40000000,183,b"ARM\x64")}
def be(*values):return struct.pack(">"+"I"*len(values),*values)
def cells(v):return be(v>>32,v&0xffffffff)
def string(v):return v.encode("ascii")+b"\0"
def align(v,n):return (v+n-1)&-n

class FDT:
    def __init__(self):self.data=bytearray();self.strings=bytearray();self.names={};self.depth=0
    def token(self,n):self.data+=be(n)
    def node(self,name):
        self.token(1);s=string(name);self.data+=s+bytes(-len(s)%4);self.depth+=1
    def end(self):
        if not self.depth:raise ValueError("unbalanced FDT")
        self.token(2);self.depth-=1
    def prop(self,name,val=b""):
        if not self.depth:raise ValueError("orphan FDT property")
        if name not in self.names:
            self.names[name]=len(self.strings);self.strings+=string(name)
        self.token(3);self.data+=be(len(val),self.names[name])+val+bytes(-len(val)%4)
    def finish(self,reserved=()):
        if self.depth:raise ValueError("unclosed FDT")
        self.token(9)
        reserve=b"".join(struct.pack(">QQ",a,n) for a,n in reserved)+bytes(16)
        off=40+len(reserve);st=off+len(self.data);size=st+len(self.strings)
        return be(0xd00dfeed,size,off,st,40,17,16,0,len(self.strings),len(self.data))+reserve+self.data+self.strings

def device_tree(arch,base,ram_size,initrd,initrd_size,cmdline,has_disk):
    f=FDT();f.node("");f.prop("compatible",string("tayf,native-"+arch));f.prop("model",string("Tayf native prototype"))
    f.prop("#address-cells",be(2));f.prop("#size-cells",be(2))
    r=arch=="riscv64"
    if not r:f.prop("interrupt-parent",be(1))
    f.node("chosen");f.prop("bootargs",string(cmdline));f.prop("stdout-path",string("/soc/serial@10000000" if r else "/soc/serial@9000000"))
    f.prop("linux,initrd-start",cells(initrd));f.prop("linux,initrd-end",cells(initrd+initrd_size));f.end()
    f.node(f"memory@{base:x}");f.prop("device_type",string("memory"));f.prop("reg",cells(base)+cells(ram_size));f.end()
    f.node("cpus");f.prop("#address-cells",be(1));f.prop("#size-cells",be(0))
    if r:f.prop("timebase-frequency",be(10_000_000))
    f.node("cpu@0");f.prop("device_type",string("cpu"));f.prop("reg",be(0));f.prop("status",string("okay"))
    if r:
        f.prop("compatible",string("riscv"));f.prop("riscv,isa",string("rv64imac_zicsr_zifencei"));f.prop("mmu-type",string("riscv,sv39"))
        f.node("interrupt-controller");f.prop("interrupt-controller");f.prop("#interrupt-cells",be(1));f.prop("#address-cells",be(0));f.prop("compatible",string("riscv,cpu-intc"));f.prop("phandle",be(2));f.end()
    else:
        f.prop("compatible",string("arm,armv8"));f.prop("enable-method",string("psci"))
    f.end();f.end()
    if not r:
        f.node("psci");f.prop("compatible",string("arm,psci-0.2"));f.prop("method",string("hvc"));f.end()
        f.node("timer");f.prop("compatible",string("arm,armv8-timer"));f.prop("interrupts",be(1,13,4,1,14,4,1,11,4,1,10,4));f.prop("always-on");f.end()
        f.node("apb-pclk");f.prop("compatible",string("fixed-clock"));f.prop("#clock-cells",be(0));f.prop("clock-frequency",be(24000000));f.prop("phandle",be(3));f.end()
    f.node("soc");f.prop("compatible",string("simple-bus"));f.prop("#address-cells",be(2));f.prop("#size-cells",be(2));f.prop("ranges")
    if r:
        f.node("plic@c000000");f.prop("compatible",string("sifive,plic-1.0.0")+string("riscv,plic0"));f.prop("interrupt-controller");f.prop("#interrupt-cells",be(1));f.prop("#address-cells",be(0));f.prop("phandle",be(1))
        f.prop("riscv,ndev",be(2));f.prop("reg",cells(0xc000000)+cells(0x400000));f.prop("interrupts-extended",be(2,11,2,9));f.end()
    else:
        f.node("interrupt-controller@8000000");f.prop("compatible",string("arm,cortex-a15-gic"));f.prop("interrupt-controller");f.prop("#interrupt-cells",be(3));f.prop("#address-cells",be(0));f.prop("phandle",be(1));f.prop("reg",cells(0x8000000)+cells(0x1000)+cells(0x8010000)+cells(0x2000));f.end()
    uart=0x10000000 if r else 0x09000000
    f.node(f"serial@{uart:x}");f.prop("compatible",string("ns16550a") if r else string("arm,pl011")+string("arm,primecell"));f.prop("reg",cells(uart)+cells(0x100 if r else 0x1000))
    if r:f.prop("clock-frequency",be(1843200))
    else:f.prop("clocks",be(3,3));f.prop("clock-names",string("uartclk")+string("apb_pclk"))
    f.end()
    for addr,irq in [(0x10001000,1),(0x10002000,2)]:
        if irq==2 and not has_disk:continue
        f.node(f"virtio_mmio@{addr:x}");f.prop("compatible",string("virtio,mmio"));f.prop("reg",cells(addr)+cells(0x1000));f.prop("interrupt-parent",be(1));f.prop("interrupts",be(irq) if r else be(0,15+irq,4));f.prop("dma-coherent");f.end()
    f.end();f.end()
    return f.finish()

def image_info(arch,kernel):
    if arch not in ARCH or type(kernel) is not bytes or not 64<=len(kernel)<=256<<20 or kernel[56:60]!=ARCH[arch][3]:raise ValueError("expected matching uncompressed Linux Image header")
    offset,size,flags=struct.unpack_from("<QQQ",kernel,8)
    if flags&1 or not size or size<len(kernel) or size>512<<20:raise ValueError("unsupported Linux image size/endianness")
    if arch=="riscv64":
        if offset%0x200000 or offset>0x10000000 or flags&~1:raise ValueError("unsupported RV64 image offset/flags")
    elif offset%4096 or offset>0x10000000 or flags>>1&3 not in (0,1):raise ValueError("unsupported ARM64 Image offset/page size")
    return offset,size

def prepare(arch,kernel,initramfs,*,ram_size=128<<20,disk=None,cmdline=None,budget=10_000_000):
    if arch not in ARCH or not isinstance(initramfs,bytes) or not initramfs or len(initramfs)>32<<20:raise ValueError("native boot inputs")
    cls,base,_,_=ARCH[arch];offset,size=image_info(arch,kernel);entry=base+offset
    # RV64 standard kernel placement is 2 MiB aligned; a 0 offset image is
    # accepted because this machine does not reserve M-mode firmware RAM.
    rd=align(entry+size,0x200000);dt=align(rd+len(initramfs),0x200000)
    if dt+0x200000>base+ram_size:raise ValueError("kernel, initramfs and DTB do not fit RAM")
    if cmdline is None:cmdline="console="+("ttyS0" if arch=="riscv64" else "ttyAMA0")+(" earlycon=uart8250,mmio,0x10000000" if arch=="riscv64" else " earlycon=pl011,mmio32,0x09000000")+" rdinit=/init panic=0 nokaslr maxcpus=1"
    if len(cmdline)>4096 or "\0" in cmdline:raise ValueError("boot arguments")
    dtb=device_tree(arch,base,ram_size,rd,len(initramfs),cmdline,disk is not None)
    m=cls(ram_base=base,ram_size=ram_size,disk=disk,budget=budget)
    m.mem.load(entry,kernel);m.mem.load(rd,initramfs);m.mem.load(dt,dtb);m.pc=entry
    if arch=="riscv64":m.regs[10]=0;m.regs[11]=dt
    else:m.x[0]=dt;m.x[1:4]=[0,0,0]
    return m,{"entry":entry,"initramfs_address":rd,"dtb_address":dt,"dtb_sha256":hashlib.sha256(dtb).hexdigest(),"kernel_effective_size":size,"ram_bytes":ram_size,"cmdline":cmdline},dtb

def serial_marker_count(serial,marker):
    # A kept early console and the normal console can emit the exact same
    # timestamped printk record twice. Deduplicate only adjacent identical
    # timestamped copies, never different events or bare repeated markers.
    count=0;last=None
    for line in serial.splitlines():
        if line==marker:count+=1
        elif re.match(rb"^\[ *[0-9]+\.[0-9]+\] ",line) and line.endswith(b"] "+marker):
            if line!=last:count+=1
        last=line
    return count

def run(m,arch,*,require_marker=None,pid1_marker=None,progress=None,service=None,
        resume=None,checkpoint=None,checkpoint_interval=0):
    if checkpoint is not None and not 1<=checkpoint_interval<=500_000_000:
        raise ValueError("checkpoint interval")
    state=resume or {"recent_pc":[],"user_steps":0,"last_serial_size":0}
    recent=deque(state["recent_pc"],maxlen=32);reason=None
    user_steps=state["user_steps"];last_serial_size=state["last_serial_size"]
    def save():
        checkpoint(m,{"recent_pc":list(recent),"user_steps":user_steps,"last_serial_size":last_serial_size})
    last_checkpoint=-1
    try:
        while not m.stopped:
            pc=m.pc
            was_user=int((m.mode if arch=="riscv64" else m.el)==0)
            m.step()
            recent.append(pc);user_steps+=was_user
            if service is not None:service()
            # Do not count millions of post-panic spins as boot progress.
            if progress is not None and m.steps%131072==0:progress(m)
            if m.steps%4096==0 and len(m.uart.output)!=last_serial_size:
                last_serial_size=len(m.uart.output)
                if b"Kernel panic - not syncing:" in m.uart.output:
                    reason="Linux kernel panic observed";break
            if checkpoint is not None and not m.stopped and m.steps%checkpoint_interval==0:
                save();last_checkpoint=m.steps
    except Trap as exc:reason=str(exc)
    # A step-budget trap happens before any machine mutation. Keep that safe
    # boundary even when it does not coincide with the periodic interval.
    if (checkpoint is not None and not m.stopped and reason in
            ("A64 native step budget","RV64 native step budget") and m.steps!=last_checkpoint):
        save()
    serial=bytes(m.uart.output);traps=(m.traps if arch=="riscv64" else m.exceptions)
    marker_count=serial_marker_count(serial,require_marker) if require_marker else 0
    # A stop or serial string alone is insufficient. Require a userspace
    # transition plus actual guest shutdown and Linux serial identification.
    base=bool(user_steps>0 and m.stopped and m.stop_reason in ("sbi-shutdown","sbi-legacy-shutdown","psci-system-off") and b"reboot: Power down" in serial and b"Kernel panic - not syncing:" not in serial and b"Linux version " in serial and b"Run /init as init process" in serial)
    pid1_count=serial_marker_count(serial,pid1_marker) if pid1_marker else marker_count
    pid1_pass=base and pid1_count==1
    passed=bool(require_marker and marker_count==1 and pid1_pass and b"TAYF_NATIVE_FAIL" not in serial)
    return {"status":"pass" if passed else "failed","backend":"tayf-native-independent","steps":m.steps,"requested_budget":m.budget,"user_steps":user_steps,"last_pc":hex(m.pc),"recent_pc":[hex(x) for x in recent],"trap_count":len(traps),"recent_traps":traps[-8:],"device_faults":m.device_faults,"serial_bytes":len(serial),"serial_sha256":hashlib.sha256(serial).hexdigest(),"marker_count":marker_count,"pid1_marker_count":pid1_count,"pid1_status":"pass" if pid1_pass else "failed","shutdown":m.stop_reason,"reason":reason or (None if passed else "Linux/PID1/shutdown evidence incomplete")}

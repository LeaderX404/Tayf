"""Tayf-owned direct Linux Image loader, device-tree builder and bounded runner.

Loading/retiring kernel code is not boot acceptance. A genuine Linux init
must execute at EL0/U, prove PID1 and shut down via the modeled firmware.
The full U6 device gate additionally requires the original C block/net init.
"""
import hashlib,re
from collections import deque
from .rv32 import Trap
from .rv64_linux import Machine as RV
from .a64_linux import Machine as ARM

ARCH={"riscv64":(RV,0x80000000,243,b"RSC\x05"),"aarch64":(ARM,0x40000000,183,b"ARM\x64")}
from .linux_plan import image_info, plan as boot_plan

def prepare(arch,kernel,initramfs,*,ram_size=128<<20,disk=None,cmdline=None,budget=10_000_000):
    entry,rd,dt,size,cmdline,dtb=boot_plan(arch,kernel,initramfs,ram_size,disk,cmdline)
    cls,base,_,_=ARCH[arch]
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

"""Native ARM Linux-shaped synthetic guest. Not a Linux kernel/PID1 proof."""
import struct,subprocess
from pathlib import Path
from universal.a64_linux import SYS,Trap
from universal.native_boot import prepare

ROOT=Path(__file__).resolve().parents[1]
BASE=0x40000000
ENC={v:k for k,v in SYS.items()}
def mov(d,v):return 0xd2800000|((v&65535)<<5)|d
def movk(d,v):return 0xf2a00000|(((v>>16)&65535)<<5)|d
def set_(d,v):return [mov(d,v),movk(d,v)]
def msr(name,d):return ENC[name]|d
def make_image():
    b=bytearray(0x1500)
    struct.pack_into("<I",b,0,0x14000010)
    struct.pack_into("<QQQ",b,8,0,len(b),0)
    b[56:60]=b"ARM\x64"
    def emit(off,w):struct.pack_into("<"+"I"*len(w),b,off,*w)
    emit(64,[*set_(3,BASE+0x1000),msr("vbar",3),*set_(3,BASE+0x200),msr("elr",3),msr("spsr",31),0xd69f03e0])
    emit(0x200,[mov(1,0x53),0x91000421,0xf101503f,0x54000041,0xd4000001,0x14000000])
    emit(0x1400,[*set_(2,0x9000000),0x39000041,*set_(0,0x84000008),0xd4000002])
    return bytes(b)
def native(kernel,budget):
    initrd=b"synthetic initrd, not Linux"
    m,layout,dtb=prepare("aarch64",kernel,initrd,ram_size=8<<20,budget=budget)
    parts=[]
    for addr,data in ((layout["entry"],kernel),(layout["initramfs_address"],initrd),(layout["dtb_address"],dtb)):
        for i in range(0,len(data),512):
            parts.append((addr+i,data[i:i+512]))
    lines=[f"0,{BASE}","8388608",str(budget),f"0,{layout['entry']}",f"0,{layout['dtb_address']}","0",str(len(parts))]
    for addr,data in parts:lines.extend(["0",f"0,{addr}",data.hex()])
    r=subprocess.run([ROOT/"build/tayf-arm64-linux"],input="\n".join(lines)+"\n",text=True,capture_output=True,check=True,timeout=30)
    reason,state,serial=r.stdout.splitlines()
    expected_reason="unsupported-or-trap"
    users=0
    try:
        while not m.stopped:
            el=m.el;m.step();users+=el==0
    except Trap as exc:
        if "step budget" in str(exc):expected_reason="step-budget"
    if m.stopped:expected_reason=m.stop_reason
    expected=(expected_reason,[m.steps,users,m.pc>>32,m.pc&0xffffffff,len(m.exceptions)],bytes(m.uart.output))
    got=(reason,list(map(int,state.split(","))),bytes.fromhex(serial))
    assert got==expected,(got,expected)
    return got
def main():
    k=make_image();result=native(k,100)
    assert result==("psci-system-off",[20,5,0,BASE+0x1418,1],b"T"),result
    assert native(k,3)[0]=="step-budget"
    b=bytearray(k);struct.pack_into("<I",b,64,0xffffffff)
    assert native(bytes(b),100)[0]=="unsupported-or-trap"
    print("TAYF_NATIVE_ARM_GUEST=3/3 (EL0, SVC, PL011, PSCI; budget and unsupported rejection)")
if __name__=="__main__":main()

"""Generate a fixed ELF64 /init from real RV64 or A64 Linux syscall code.
No host syscall shim. The guest must return PID 1 before writing its nonce.
This only exercises PID1, not Linux device-level block/network acceptance.
"""
import struct
def build(arch,nonce):
    if arch not in ("riscv64","aarch64") or len(nonce)!=32 or any(c not in "0123456789abcdef" for c in nonce):raise ValueError("native PID1 nonce")
    msg=f"TAYF_NATIVE_PID1 {arch} {nonce}\n".encode()
    text=0x10000;data=0x11000
    if arch=="riscv64":
        def i(rd,rs,v):return (v&4095)<<20|rs<<15|rd<<7|0x13
        def lui(rd,v):return (v&0xfffff)<<12|rd<<7|0x37
        # getpid; bne a0,t0,halt; write; reboot(0xfee1dead,672274793,0x4321fedc,0)
        w=[i(17,0,172),0x73,i(5,0,1),0, i(10,0,1),lui(11,data>>12),i(12,0,len(msg)),i(17,0,64),0x73]
        for reg,v in ((10,0xfee1dead),(11,672274793),(12,0x4321fedc)):
            w.extend([lui(reg,(v+2048)>>12),i(reg,reg,(v&4095))])
        w.extend([i(13,0,0),i(17,0,142),0x73,0x6f]);off=(len(w)-1-3)*4
        w[3]=((off>>12)&1)<<31|((off>>5)&63)<<25|5<<20|10<<15|1<<12|((off>>1)&15)<<8|((off>>11)&1)<<7|0x63
        machine=243
    else:
        def mov(rd,v):return 0xd2800000|(v&65535)<<5|rd
        def movk(rd,v):return 0xf2a00000|((v>>16)&65535)<<5|rd
        w=[mov(8,172),0xd4000001,0xf100041f,0,mov(0,1),mov(1,data),movk(1,data),mov(2,len(msg)),mov(8,64),0xd4000001]
        for reg,v in ((0,0xfee1dead),(1,672274793),(2,0x4321fedc)):w.extend([mov(reg,v),movk(reg,v)])
        w.extend([mov(3,0),mov(8,142),0xd4000001,0x14000000]);w[3]=0x54000001|((len(w)-1-3)&0x7ffff)<<5;machine=183
    code=struct.pack("<"+"I"*len(w),*w)
    head=struct.pack("<16sHHIQQQIHHHHHH",b"\x7fELF\x02\x01\x01"+bytes(9),2,machine,1,text,64,0,0,64,56,2,0,0,0)
    def ph(o,a,n):return struct.pack("<IIQQQQQQ",1,5 if a==text else 4,o,a,a,n,n,4096)
    return (head+ph(4096,text,len(code))+ph(8192,data,len(msg))).ljust(4096,b"\0")+code.ljust(4096,b"\0")+msg

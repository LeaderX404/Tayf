"""Differential test: original Burhan receipt policy against the legacy reference."""
import random,subprocess,tempfile
from pathlib import Path
from unittest.mock import patch
from tools.linux_burhan import accept
from linux_evidence_reference import serial_marker_count
from universal.linux_evidence import serial_marker_count as native_count, boot_evidence

ROOT=Path(__file__).resolve().parents[1]
WORKER=ROOT/"build"/"tayf-linux-evidence"
GOOD=b"Linux version witness\nRun /init as init process\n"
END=b"\nreboot: Power down\n"
MARK=b"TAYF_NATIVE_PID1 aarch64 "+b"a"*32
def oracle(arch,report,serial,marker):
    count=serial_marker_count(serial,marker)
    valid=(report["user_steps"]>0 and report["shutdown"] in
           (("sbi-shutdown","sbi-legacy-shutdown") if arch=="riscv64" else ("psci-system-off",))
           and count==1 and all(x in serial for x in (b"Linux version ",b"Run /init as init process",b"reboot: Power down"))
           and b"Kernel panic - not syncing:" not in serial and b"TAYF_NATIVE_FAIL" not in serial)
    return {"status":"pass" if valid else "failed","pid1_status":"pass" if valid else "failed",
            "marker_count":count,"reason":None if valid else "Linux/PID1/shutdown evidence incomplete"}

def compat_oracle(arch,user,stopped,shutdown,serial,marker=None,pid1_marker=None):
    # Independent pre-migration compatibility runner policy, including the
    # historical broad shutdown set and independent PID1 vs final FAIL.
    count=serial_marker_count(serial,marker) if marker else 0
    pc=serial_marker_count(serial,pid1_marker) if pid1_marker else count
    base=bool(user>0 and stopped and shutdown in ("sbi-shutdown","sbi-legacy-shutdown","psci-system-off")
              and all(x in serial for x in (b"Linux version ",b"Run /init as init process",b"reboot: Power down"))
              and b"Kernel panic - not syncing:" not in serial)
    pid=base and pc==1
    final=bool(marker and count==1 and pid and b"TAYF_NATIVE_FAIL" not in serial)
    return {"status":"pass" if final else "failed","pid1_status":"pass" if pid else "failed",
            "marker_count":count,"pid1_marker_count":pc}

def test_compat(cases):
    second=b"TAYF_DEVICE_STAGE mount"
    checks=0
    for arch,r,serial,mark in cases:
        args=(arch,r["user_steps"],True,r["shutdown"],serial,mark,second if checks%2 else None)
        assert boot_evidence(*args)==compat_oracle(*args),args
        checks+=1
    # Explicitly exercise the independence of PID1 evidence, the final
    # device marker, stopped state, architecture and missing markers.
    for arch in ("aarch64","riscv64"):
        for user in (0,1):
            for stopped in (False,True):
                for shutdown in (None,"sbi-shutdown","psci-system-off","step-budget"):
                    for marker,pid in ((MARK,None),(MARK,second),(None,second),(None,None),(MARK,MARK),(b"",b"")):
                        serial=GOOD+MARK+b"\n"+second+END+(b"TAYF_NATIVE_FAIL" if checks%3==0 else b"")
                        args=(arch,user,stopped,shutdown,serial,marker,pid)
                        assert boot_evidence(*args)==compat_oracle(*args),args
                        checks+=1
    # Both markers may straddle chunk boundaries and the duplicate
    # printk lines must be independently deduplicated for each marker.
    for off in (0,510,511,512,513):
        serial=b"x"*off+b"\r\n"+GOOD+b"[ 1.00] "+MARK+b"\r\n[ 1.00] "+MARK+b"\n[ 1.01] "+second+b"\r\n[ 1.01] "+second+END
        args=("aarch64",1,True,"psci-system-off",serial,MARK,second)
        assert boot_evidence(*args)==compat_oracle(*args),args
        checks+=1
    serial=GOOD+MARK+b"\n"+second+END
    serial+=b"x"*(2097152-len(serial))
    args=("aarch64",1,True,"psci-system-off",serial,MARK,second)
    assert boot_evidence(*args)==compat_oracle(*args)
    checks+=1
    req=("aarch64",1,True,"psci-system-off",GOOD+MARK+END,MARK,None)
    for reply in ("1,0,1,1\n","1,1,2,1\n","0,1,1,0\n","0,0,01,1\n","1,1,1,1\nextra\n"):
        with patch("tools.linux_burhan.subprocess.run",return_value=subprocess.CompletedProcess([],0,reply,"")):
            try:boot_evidence(*req)
            except ValueError:pass
            else:raise AssertionError("invalid compatibility receipt accepted")
    with patch("tools.linux_burhan.subprocess.run",side_effect=subprocess.TimeoutExpired("gate",120)):
        try:boot_evidence(*req)
        except ValueError:pass
        else:raise AssertionError("compatibility fallback on timeout")
    for wire in ("1,1,0,2\npsci-system-off\n50\n51\n","1,1,0,1\npsci-system-off\n50\n",
                 "1,1,0,1\npsci-system-off\n50\nzz\n"):
        r=subprocess.run([str(WORKER)],input=wire,text=True,capture_output=True,timeout=10)
        assert r.returncode!=0 and not r.stdout,(wire,r)
    print(f"TAYF_COMPAT_NATIVE_POLICY={checks}/{checks} exact dual-marker decisions; 9/9 fail-closed")

def main():
    rng=random.Random(0x54415946)
    cases=[]
    def case(serial,marker=MARK,arch="aarch64",user=1,shutdown="psci-system-off"):
        cases.append((arch,{"user_steps":user,"shutdown":shutdown},serial,marker))
    line=b"[    0.123456] "+MARK
    for raw in (b"",MARK,GOOD+MARK+END,GOOD+MARK+b"\n"+MARK+END,GOOD+line+b"\n"+line+END,
                GOOD+line+b"\nignored\n"+line+END,GOOD+line+b"\n[ 0.123457] "+MARK+END,
                GOOD+b"[0.1] extra ] "+MARK+END,GOOD+b"[.1] "+MARK+END,GOOD+b"[1.] "+MARK+END,
                GOOD+b"[1.2] "+MARK+b"\r\n"+b"[1.2] "+MARK+END,
                GOOD+b"[1.2] "+MARK+b"\r"+b"[1.2] "+MARK+END,GOOD+MARK+b"\x00"+END,
                GOOD+MARK+END+b"Kernel panic - not syncing: witness",GOOD+MARK+END+b"TAYF_NATIVE_FAIL"):
        case(raw)
    for arch,shutdown in (("riscv64","sbi-shutdown"),("riscv64","sbi-legacy-shutdown"),
                          ("aarch64","psci-system-off"),("aarch64","sbi-shutdown"),("riscv64","psci-system-off"),
                          ("riscv64","step-budget")):
        for user in (0,1,500000000):
            case(GOOD+MARK+END,arch=arch,user=user,shutdown=shutdown)
    for split in (0,1,2,15,30,510,511,512,513,1023,1024):
        prefix=b"x"*split+b"\r\n"
        case(prefix+GOOD+line+b"\r\n"+line+END)
        case(prefix+GOOD+MARK+END+b"Kernel panic - not syncing:")
    # Very long timestamp and exact adjacent comparison across multiple chunks.
    long_line=b"["+b" "*600+b"123456789.0123456] "+b"x"*1100+b"] "+MARK
    case(GOOD+long_line+b"\r\n"+long_line+END)
    case(GOOD+long_line+b"\n"+long_line.replace(b"x",b"y",1)+END)
    for marker in (b"",b"\x00",bytes(range(1,256)),b"x"*1024,b"\r",b"\n",b"aba"):
        case(GOOD+marker+END,marker)
    # A hex search must not accept an odd-nibble match, including when
    # an aligned occurrence follows a misleading nibble occurrence.
    def shifted(b):return bytes.fromhex("0"+b.hex()+"0")
    for pat in (b"Linux version ",b"Run /init as init process",b"reboot: Power down"):
        valid=GOOD+MARK+END
        case(valid.replace(pat,shifted(pat)))
        case(shifted(pat)+b"\n"+valid)
    for pat in (b"Kernel panic - not syncing:",b"TAYF_NATIVE_FAIL"):
        case(GOOD+MARK+END+shifted(pat))
        case(GOOD+MARK+END+shifted(pat)+pat)
    for i in range(180):
        sep=rng.choice((b"\r",b"\n",b"\r\n"))
        prefix=rng.choice((b"",b"[0.1] ",b"[ 012.000] ",b"[.1] ",b"[x.1] ",b"[1.2] text ] "))
        rec=prefix+MARK
        records=[rng.choice((rec,MARK,b"noise",rng.randbytes(rng.randrange(0,40)))) for _ in range(rng.randrange(0,12))]
        serial=(GOOD if i%3 else b"")+sep.join(records)+(END if i%5 else b"")
        if i%7==0: serial+=rng.choice((b"Kernel panic - not syncing:",b"TAYF_NATIVE_FAIL"))
        case(serial,arch=rng.choice(("riscv64","aarch64")),user=rng.randrange(2),shutdown=rng.choice(("psci-system-off","sbi-shutdown","step-budget")))
    for i,args in enumerate(cases):
        actual=accept(*args);expected=oracle(*args)
        assert actual==expected,(i,args[0],args[1],args[2][-180:],actual,expected)
    test_compat(cases)
    # The compatibility API must count on the native worker, not on the oracle.
    for i,args in enumerate(cases[:60]):
        _,_,serial,marker=args
        assert native_count(serial,marker)==serial_marker_count(serial,marker),i
    with patch("tools.linux_burhan.subprocess.run",side_effect=subprocess.TimeoutExpired("gate",120)):
        try:native_count(GOOD+MARK+END,MARK)
        except ValueError:pass
        else:raise AssertionError("counter fell back on native worker timeout")
    print("TAYF_LEGACY_SERIAL_NATIVE_COUNT=60/60 exact comparisons; timeout failed closed")
    # Large stream (includes patterns and markers spanning chunk boundaries).
    serial=b"x"*65535+b"\r\n"+GOOD+line+b"\n"+line+END
    args=("aarch64",{"user_steps":1,"shutdown":"psci-system-off"},serial,MARK)
    assert accept(*args)==oracle(*args)
    # Maximum possible UART payload under the native worker's output bound.
    base=GOOD+MARK+END
    serial=base+b"x"*(2097152-len(base))
    args=("aarch64",{"user_steps":1,"shutdown":"psci-system-off"},serial,MARK)
    assert accept(*args)==oracle(*args)
    invalid=("2,1,0\npsci-system-off\n50\n","1,01,0\npsci-system-off\n50\n",
             "1,1,2097153\npsci-system-off\n50\n","1,1,1\npsci-system-off\n50\n",
             "1,1,1\npsci-system-off\n50\nzz\n","1,1,1\npsci-system-off\n50\n5050\n",
             "1,1,0\npsci-system-off\n50\nextra\n","1,-1,0\npsci-system-off\n50\n")
    serial=GOOD+MARK+END+b"Kernel panic - not syncing:"
    invalid=(*invalid,f"1,1,{len(serial)}\npsci-system-off\n{MARK.hex()}\n"+(GOOD+MARK+END).hex()+b"Kernel panic - not syncing:".hex().upper()+"\n")
    for wire in invalid:
        r=subprocess.run([str(WORKER)],input=wire,text=True,capture_output=True,timeout=10)
        assert r.returncode!=0 and not r.stdout,(wire,r)
    # A missing, crashed, timed-out or malformed gate must not fall back.
    checks=0
    req=("aarch64",{"user_steps":1,"shutdown":"psci-system-off"},GOOD+MARK+END,MARK)
    with tempfile.TemporaryDirectory() as empty:
        with patch("tools.linux_burhan.ROOT",Path(empty)):
            try:accept(*req)
            except ValueError:checks+=1
            else:raise AssertionError("missing native gate accepted")
    for response in (subprocess.CompletedProcess([],1,stdout="",stderr="failure"),
                     subprocess.CompletedProcess([],0,stdout="1,2\n",stderr=""),
                     subprocess.CompletedProcess([],0,stdout="pass\n",stderr="")):
        with patch("tools.linux_burhan.subprocess.run",return_value=response):
            try:accept(*req)
            except ValueError:checks+=1
            else:raise AssertionError("malformed native gate accepted")
    with patch("tools.linux_burhan.subprocess.run",side_effect=subprocess.TimeoutExpired("gate",120)):
        try:accept(*req)
        except ValueError:checks+=1
        else:raise AssertionError("timeout accepted")
    print(f"TAYF_NATIVE_LINUX_EVIDENCE_FAIL_CLOSED={checks}/{checks}")
    print(f"TAYF_NATIVE_LINUX_EVIDENCE={len(cases)+2}/{len(cases)+2} exact policy comparisons; {len(invalid)}/{len(invalid)} malformed transports rejected")
if __name__=="__main__":main()

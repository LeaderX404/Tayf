"""Host transport for the native Burhan Image validator and FDT boot planner."""
from pathlib import Path
import subprocess

_WORKER=Path(__file__).resolve().parents[1]/"build/tayf-linux-plan"

def _arch(arch):
    if arch not in ("riscv64","aarch64"):
        raise ValueError("native boot architecture")
    return int(arch=="riscv64")

def _header(kernel):
    # Host only supplies length + fixed header; the native planner validates the image.
    if type(kernel) is not bytes:
        raise ValueError("expected Linux Image bytes")
    return kernel[:64].hex()

def _request(fields,header,chunks=()):
    if not _WORKER.is_file():
        raise ValueError("native Linux plan worker missing: make build/tayf-linux-plan BURHAN_SEED=...")
    wire=",".join(map(str,fields))+"\n"+header+"\n"+"".join(c.hex()+"\n" for c in chunks)
    try:
        proc=subprocess.run([str(_WORKER)],input=wire,text=True,capture_output=True,timeout=30)
    except (OSError,subprocess.TimeoutExpired) as exc:
        raise ValueError("native Linux planner unavailable") from exc
    if proc.returncode:
        raise ValueError("native Linux plan rejected: "+proc.stderr.strip()[:256])
    return proc.stdout.splitlines()

def image_info(arch,kernel):
    report=_request((0,_arch(arch),len(kernel) if type(kernel) is bytes else 0,0,0,0,0),_header(kernel))
    if len(report)!=1:
        raise ValueError("invalid native Image report")
    result=tuple(map(int,report[0].split(",")))
    if len(result)!=2:
        raise ValueError("invalid native Image report")
    return result

def plan(arch,kernel,initramfs,ram_size,disk,cmdline):
    if not isinstance(initramfs,bytes) or type(ram_size) is not int:
        raise ValueError("native boot inputs")
    if cmdline is not None and (not isinstance(cmdline,str) or len(cmdline)>4096):
        raise ValueError("boot arguments")
    chunks=[]
    if cmdline is not None:
        raw=cmdline.encode("ascii")
        chunks=[raw[i:i+512] for i in range(0,len(raw),512)]
    report=_request((1,_arch(arch),len(kernel) if type(kernel) is bytes else 0,ram_size,len(initramfs),int(disk is not None),-1 if cmdline is None else len(chunks)),_header(kernel),chunks)
    if len(report)!=3:
        raise ValueError("invalid native Linux plan report")
    fields=tuple(map(int,report[0].split(",")))
    if len(fields)!=4:
        raise ValueError("invalid native Linux plan report")
    bootargs=bytes.fromhex(report[1])
    if not bootargs or bootargs[-1]!=0:
        raise ValueError("invalid native boot arguments")
    return (*fields,bootargs[:-1].decode("ascii"),bytes.fromhex(report[2]))

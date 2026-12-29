"""Transport for the native Burhan Linux /init and device-probe generator."""
from pathlib import Path
import subprocess

_WORKER=Path(__file__).resolve().parents[1]/"build/tayf-native-guest"


def _request(*fields):
    if not _WORKER.is_file():
        raise ValueError("native guest worker missing: make build/tayf-native-guest BURHAN_SEED=...")
    if any(not isinstance(x,str) or not x.isascii() or "\r" in x or "\n" in x or len(x)>8192 for x in fields):
        raise ValueError("native guest transport")
    try:
        p=subprocess.run([str(_WORKER)],input="\n".join(fields)+"\n",capture_output=True,text=True,timeout=30)
    except (OSError,subprocess.TimeoutExpired) as exc:
        raise ValueError("native guest worker unavailable") from exc
    if p.returncode or p.stderr or not p.stdout.endswith("\n"):
        raise ValueError("native guest worker rejected")
    return p.stdout.splitlines()


def _bytes(fields,minimum,maximum):
    report=_request(*fields)
    if not report or len(report)>(maximum+511)//512:
        raise ValueError("native guest response count")
    for i,chunk in enumerate(report):
        if not chunk or len(chunk)%2 or len(chunk)>1024 or (i+1<len(report) and len(chunk)!=1024) or any(c not in "0123456789abcdef" for c in chunk):
            raise ValueError("native guest response format")
    payload=bytes.fromhex("".join(report))
    if not minimum<=len(payload)<=maximum:
        raise ValueError("native guest response length")
    return payload


def _elf(fields):
    image=_bytes(fields,8192,32768)
    if image[:7]!=b"\x7fELF\x02\x01\x01":
        raise ValueError("native guest ELF header")
    return image


def build(arch,nonce,devices=False):
    if not isinstance(nonce,str) or len(nonce)>256:
        raise ValueError("native guest nonce transport")
    return _elf(("build",arch,nonce.encode("utf-8").hex(),str(int(bool(devices)))))


def open_probe(arch,path,flags):
    if not isinstance(path,bytes) or len(path)>4096 or type(flags) is not int:
        raise ValueError("native guest open transport")
    return _elf(("open",arch,path.hex(),str(flags)))


def frame(nonce,reply=False):
    if not isinstance(nonce,str):
        raise ValueError("native guest frame transport")
    raw=nonce.encode("utf-8")
    if len(raw)>4096:
        raise ValueError("native guest frame transport")
    return _bytes(("frame",raw.hex(),str(int(bool(reply)))),len(raw)+28,len(raw)+28)


def direct_open_flags(arch):
    report=_request("flags",arch)
    if len(report)!=1 or not report[0].isascii() or not report[0].isdigit():
        raise ValueError("native guest flags response")
    value=int(report[0])
    if not 0<=value<1<<32 or str(value)!=report[0]:
        raise ValueError("native guest flags response")
    return value


def initial_disk():
    return _bytes(("disk",),1<<20,1<<20)


def written_sector():
    return _bytes(("sector",),512,512)

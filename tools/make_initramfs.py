#!/usr/bin/env python3
"""Build a deterministic native Burhan Linux newc fixture from a static init ELF."""
import argparse
from pathlib import Path
import subprocess


_WORKER=Path(__file__).resolve().parents[1]/"build/tayf-initramfs"

def _request(fields,lines,expected):
    if not _WORKER.is_file():
        raise ValueError("native archive worker missing: make build/tayf-initramfs BURHAN_SEED=...")
    wire=",".join(map(str,fields))+"\n"+"".join(b.hex()+"\n" for b in lines)
    try:
        proc=subprocess.run([str(_WORKER)],input=wire,text=True,capture_output=True,timeout=30)
    except (OSError,subprocess.TimeoutExpired) as exc:
        raise ValueError("native archive worker unavailable") from exc
    if proc.returncode:
        raise ValueError("native archive rejected: "+proc.stderr.strip()[:256])
    report=proc.stdout.splitlines()
    if len(report)!=expected:
        raise ValueError("invalid native archive report")
    return report

def _chunks(raw):
    return [raw[i:i+512] for i in range(0,len(raw),512)]

def entry(name,ino,mode,payload=b"",rdev=(0,0)):
    raw=name.encode("ascii")
    chunks=_chunks(raw)
    # Burhan builds the header and both alignments. The payload is unchanged.
    before,after=_request((2,ino,mode,len(payload),*rdev,len(chunks)),chunks,2)
    return bytes.fromhex(before)+payload+bytes.fromhex(after)

def build(init,machine=183):
    length=len(init);header=bytes(init[:64])
    report=_request((0,length,machine,0,0,0,0),[header],1)
    offset,count=map(int,report[0].split(","))
    # Transport only: deliver the program type bytes from the validated table.
    types=b"".join(init[i:i+4] for i in range(offset,offset+56*count,56))
    chunks=_chunks(types)
    before,after=_request((1,length,machine,0,0,0,len(chunks)),[header,*chunks],2)
    return bytes.fromhex(before)+init+bytes.fromhex(after)

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--init", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    try:
        archive = build(args.init.read_bytes())
        with args.out.open("xb") as stream:
            stream.write(archive)
    except (OSError, ValueError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()

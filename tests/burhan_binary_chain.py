"""Exercise the entire native binary chain (synthetic host-independent Image)."""
import argparse,subprocess,tempfile
from pathlib import Path
from native_guest_reference import build as guest_reference
from initramfs_reference import build as archive_reference
from board_reference import build as board_reference
from test_boot_plan import header

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--bin",type=Path,required=True)
    a=p.parse_args()
    root=a.bin.resolve()
    def run(worker,*args):
        r=subprocess.run([root/worker,*args],capture_output=True,timeout=30)
        assert r.returncode==0 and not r.stderr,(worker,r.stderr)
        return r.stdout
    with tempfile.TemporaryDirectory() as t:
        d=Path(t);init=d/"init";archive=d/"initrd";board=d/"board";image=d/"Image"
        image.write_bytes(header()+b"\x00\xff" * 800)
        nonce="a"*32
        init.write_bytes(run("tayf-guest-binary","build","aarch64",nonce,"0"))
        assert init.read_bytes()==guest_reference("aarch64",nonce,False)
        archive.write_bytes(run("tayf-initramfs-file",init,"183"))
        assert archive.read_bytes()==archive_reference(init.read_bytes(),183)
        board.write_bytes(run("tayf-board-files",image,archive))
        assert board.read_bytes()==board_reference((0x40600000,0x40600000+archive.stat().st_size))
        plan=dict(x.split("=",1) for x in run("tayf-plan-files",image,board,archive).decode().splitlines())
        assert plan["image_pc"]=="0x40080000" and plan["x0_dtb"]=="0x40400000"
        assert plan["initrd_start"]=="0x40600000" and int(plan["initrd_end"],16)==0x40600000+archive.stat().st_size
        assert run("tayf-stage-files",image,board,archive)==b"TAYF_FILES_STAGED\n"
    print("TAYF_NATIVE_BINARY_CHAIN=guest → CPIO → DTB → plan → staged RAM; no hex transport")
if __name__=="__main__":main()

"""Temporary host transport for the native Burhan IA-32 session (no emulator)."""
import json,selectors,subprocess
from pathlib import Path
from universal.rv32 import Trap

def disk_transport(blob):
    if type(blob) is not bytes or not 512<=len(blob)<=16<<20:
        raise Trap("invalid IA32 guest image")
    sectors=[(i//512,blob[i:i+512]) for i in range(0,len(blob),512) if i==0 or any(blob[i:i+512])]
    return f"{len(blob)}\n{len(sectors)}\n"+"".join(f"{i}\n{v.hex()}\n" for i,v in sectors)

class NativeIA32:
    def __init__(self,image,binary=None):
        data=disk_transport(image)
        binary=Path(binary or Path(__file__).resolve().parents[1]/"build/tayf-x86-live").resolve()
        if not binary.is_file():
            raise ValueError("build/tayf-x86-live is required (compile with the pinned Burhan seed)")
        self.proc=subprocess.Popen([binary],stdin=subprocess.PIPE,stdout=subprocess.PIPE,
                                   stderr=subprocess.DEVNULL,text=True,bufsize=1)
        try:
            self.proc.stdin.write(data);self.proc.stdin.flush()
            self._read()
        except Exception:
            self.close();raise

    def _read(self):
        with selectors.DefaultSelector() as select:
            select.register(self.proc.stdout,selectors.EVENT_READ)
            if not select.select(12):
                self.close();raise Trap("native IA32 reply timeout")
        line=self.proc.stdout.readline()
        try:state=json.loads(line)
        except (ValueError,TypeError) as e:
            self.close();raise Trap("invalid native IA32 reply") from e
        if not isinstance(state,dict) or set(state)!={"ok","eip","cpl","cr3","steps","halted","serial_hex"}:
            self.close();raise Trap("invalid native IA32 state")
        success=state.pop("ok")
        self.snapshot=state
        if success is not True:raise Trap("native IA32 rejected guest instruction")

    @property
    def ip(self):return self.snapshot["eip"]
    @property
    def steps(self):return self.snapshot["steps"]
    @property
    def halted(self):return self.snapshot["halted"]

    def _command(self,cmd):
        if self.proc.poll() is not None:raise Trap("native IA32 stopped")
        try:self.proc.stdin.write(cmd+"\n");self.proc.stdin.flush()
        except OSError as e:raise Trap("native IA32 closed") from e
        self._read()

    def step(self):self._command("step")
    def run(self,budget):
        if budget!=200000-self.steps:raise ValueError("live budget")
        self._command("run")
    def close(self):
        if self.proc.poll() is None:
            try:self.proc.stdin.write("quit\n");self.proc.stdin.flush()
            except OSError:pass
            try:self.proc.wait(timeout=1)
            except subprocess.TimeoutExpired:
                self.proc.kill();self.proc.wait()
        self.proc.stdin.close();self.proc.stdout.close()

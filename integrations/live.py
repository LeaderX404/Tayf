"""Local DAP and authenticated read-only Raqim session bridge to actual IA-32 steps.
Single client, bounded requests, no launch paths, eval, memory edits or host calls.
"""
import json,secrets,socketserver,threading,time,hmac
from datetime import datetime,timezone
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from universal.x86_pm import Machine
from universal.rv32 import Trap
def now():return datetime.now(timezone.utc).isoformat()
class Session:
    program='rukn';thread_name='IA-32'
    def instruction_pointer(self):return self.machine.ip
    def __init__(self,image):
        self.machine=Machine(image);self.token=secrets.token_urlsafe(24);self.lock=threading.Lock()
        stamp=now();self.data={"id":"tayf-"+secrets.token_hex(8),"title":"Tayf / Rukn live","createdAt":stamp,"updatedAt":stamp,"model":"tayf.x86.pm.v1","events":[]}
        self.record("entry",0)
    def state(self):
        m=self.machine
        return {"eip":m.ip,"cpl":m.cpl,"cr3":m.cr3,"steps":m.steps,"halted":m.halted,"serial_hex":bytes(m.uart.output).hex()}
    def record(self,why,elapsed):
        st=now();self.data["updatedAt"]=st
        self.data["events"].append({"id":self.data["id"]+"-"+str(len(self.data["events"])),"timestamp":st,"type":"tool_call","agent":"Tayf","model":self.data["model"],"input":why,"output":json.dumps(self.state()),"duration":elapsed,"status":"completed"})
    def publish_workload(self,report):
        """Host-only evidence event; not a remote write endpoint."""
        if not isinstance(report,dict) or report.get("schema")!="tayf.u6.workload.v1":raise ValueError("U6 workload schema")
        payload=json.dumps(report,sort_keys=True)
        if len(payload)>16384:raise ValueError("U6 workload budget")
        with self.lock:
            if not self.machine.halted or len(self.data["events"])>=128:raise ValueError("workload state")
            stamp=now();self.data["updatedAt"]=stamp
            self.data["events"].append({"id":self.data["id"]+"-"+str(len(self.data["events"])),"timestamp":stamp,
                "type":"tool_call","agent":"Tayf","model":"tayf.u6.workload.v1","input":"native device/accelerator workload","output":payload,"duration":0,"status":"completed"})
    def step(self):
        if self.machine.halted or self.machine.steps>=200000 or len(self.data["events"])>=128:raise ValueError("live budget/halt")
        t=time.monotonic_ns();self.machine.step();self.record("next",(time.monotonic_ns()-t)/1e6)
    def finish(self):
        if self.machine.halted or len(self.data["events"])>=128:raise ValueError("live budget/halt")
        t=time.monotonic_ns();self.machine.run(200000-self.machine.steps);self.record("continue",(time.monotonic_ns()-t)/1e6)
class NativeSession(Session):
    """Observe the actual pinned native kernel entry, with a small DAP step budget."""
    program="native-linux"
    def __init__(self,machine,arch):
        if arch not in ("riscv64","aarch64"):raise ValueError("native architecture")
        self.machine=machine;self.arch=arch;self.thread_name=arch;self.token=secrets.token_urlsafe(24);self.lock=threading.Lock()
        stamp=now();self.data={"id":"tayf-"+secrets.token_hex(8),"title":"Tayf / native Linux entry","createdAt":stamp,"updatedAt":stamp,"model":"tayf.native."+arch+".v1","events":[]}
        self.record("entry",0)
    def instruction_pointer(self):return self.machine.pc
    def state(self):
        m=self.machine
        return {"pc":m.pc,"privilege":m.mode if self.arch=="riscv64" else m.el,"arch":self.arch,"steps":m.steps,"halted":m.stopped,"serial_hex":bytes(m.uart.output).hex()}
    def step(self):
        if self.machine.stopped or self.machine.steps>=64 or len(self.data["events"])>=65:raise ValueError("native live budget")
        t=time.monotonic_ns();self.machine.step();self.record("next",(time.monotonic_ns()-t)/1e6)
    def finish(self):raise ValueError("native DAP continue disabled; use explicit bounded native loader")
    def publish_workload(self,report):raise ValueError("not a Rukn workload session")
class CheckpointSession(NativeSession):
    """Bounded local debug of an isolated, validated restored Linux machine."""
    def __init__(self,machine,arch):
        if machine.steps<=0 or machine.stopped:raise ValueError("expected live restored checkpoint")
        self.origin_steps=machine.steps
        super().__init__(machine,arch)
        self.data["title"]="Tayf / native Linux checkpoint"
    def state(self):
        m=self.machine
        # DAP must not export the full historical UART transcript or RAM.
        # Hex string preserves all 64 bits across JavaScript's JSON Number.
        return {"pc":hex(m.pc),"privilege":m.mode if self.arch=="riscv64" else m.el,
                "arch":self.arch,"steps":m.steps,"halted":m.stopped,
                "serial_hex":bytes(m.uart.output[-256:]).hex(),"serial_bytes":len(m.uart.output)}
    def step(self):
        if self.machine.stopped or self.machine.steps-self.origin_steps>=64 or len(self.data["events"])>=65:
            raise ValueError("checkpoint live budget")
        t=time.monotonic_ns();self.machine.step();self.record("next",(time.monotonic_ns()-t)/1e6)
class DAP(socketserver.StreamRequestHandler):
    def handle(self):
        self.request.settimeout(15);s=self.server.session;seq=0;phase=0
        def send(message):
            nonlocal seq
            seq+=1;message["seq"]=seq
            data=json.dumps(message,separators=(",",":")).encode()
            self.wfile.write(b"Content-Length: "+str(len(data)).encode()+b"\r\n\r\n"+data)
        def event(name,body={}):send({"type":"event","event":name,"body":body})
        for _ in range(128):
            try:
                header=self.rfile.readline(80)
                if not header.startswith(b"Content-Length: ") or not header.endswith(b"\r\n"):return
                n=int(header[16:]); 
                if not 1<=n<=65536 or self.rfile.readline(3)!=b"\r\n":return
                req=json.loads(self.rfile.read(n))
                if req.get("type")!="request" or type(req.get("seq")) is not int or type(req.get("command")) is not str:return
            except (ValueError,OSError):return
            cmd=req["command"];args=req.get("arguments",{});body={};after=None;ok=True
            if not isinstance(args,dict):return
            with s.lock:
                if cmd=="initialize" and phase==0:phase=1;body={"supportsConfigurationDoneRequest":True}
                elif cmd=="launch" and phase==1 and args=={"program":s.program,"token":s.token}:phase=2;after=("initialized",{})
                elif cmd=="configurationDone" and phase==2:phase=3;after=("stopped",{"reason":"entry","threadId":1,"allThreadsStopped":True})
                elif cmd=="threads" and phase==3:body={"threads":[{"id":1,"name":s.thread_name}]}
                elif cmd=="stackTrace" and phase==3 and args.get("threadId")==1:body={"stackFrames":[{"id":1,"name":"guest","line":1,"column":1,"instructionPointerReference":hex(s.instruction_pointer())}],"totalFrames":1}
                elif cmd=="scopes" and phase==3 and args.get("frameId")==1:body={"scopes":[{"name":"CPU","variablesReference":1,"expensive":False}]}
                elif cmd=="variables" and phase==3 and args.get("variablesReference")==1:body={"variables":[{"name":k,"value":str(v),"variablesReference":0} for k,v in s.state().items()]}
                elif cmd in ("next","stepIn") and phase==3 and args.get("threadId")==1:
                    try:s.step();after=("stopped",{"reason":"step","threadId":1,"allThreadsStopped":True})
                    except (ValueError,RuntimeError,Trap):ok=False
                elif cmd=="continue" and phase==3 and args.get("threadId")==1:
                    try:s.finish();phase=4;body={"allThreadsContinued":True};after=("terminated",{})
                    except (ValueError,Trap):ok=False
                elif cmd=="disconnect":pass
                else:ok=False
            send({"type":"response","request_seq":req["seq"],"command":cmd,"success":ok,**({"body":body} if ok else {"message":"unsupported request/state"})})
            if after:event(*after)
            if cmd=="disconnect":return
class ReadOnly(BaseHTTPRequestHandler):
    def setup(self):
        self.request.settimeout(5);super().setup()
    def do_GET(self):
        s=self.server.session
        if self.path!="/session" or not hmac.compare_digest(self.headers.get("Authorization",""),"Bearer "+s.token):
            self.send_error(403);return
        with s.lock:data=json.dumps(s.data).encode()
        self.send_response(200);self.send_header("Content-Type","application/json");self.send_header("Content-Length",str(len(data)));self.send_header("Cache-Control","no-store");self.end_headers();self.wfile.write(data)
    def log_message(self,*args):pass
def servers(session):
    a=socketserver.TCPServer(("127.0.0.1",0),DAP);b=ThreadingHTTPServer(("127.0.0.1",0),ReadOnly)
    for srv in (a,b):
        srv.session=session;threading.Thread(target=srv.serve_forever,daemon=True).start()
    return a,b

def main():
    import argparse
    from pathlib import Path
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("image",type=Path);p.add_argument("--seconds",type=int,default=300)
    a=p.parse_args()
    if not 1<=a.seconds<=3600:p.error("seconds must be 1..3600")
    with a.image.open("rb") as f:s=Session(f.read((16<<20)+1))
    dap,http=servers(s)
    print(json.dumps({"dap_port":dap.server_address[1],"raqim_url":f"http://127.0.0.1:{http.server_address[1]}/session","token":s.token}),flush=True)
    try:time.sleep(a.seconds)
    except KeyboardInterrupt:pass
    finally:
        for srv in (dap,http):srv.shutdown();srv.server_close()
if __name__=="__main__":main()

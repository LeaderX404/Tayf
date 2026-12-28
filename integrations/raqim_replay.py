"""Translate a verified K1 report into the pinned Raqim StudioSession contract.

No network, credentials, writes to Raqim, fabricated wall-clock measurements,
or remote execution. The source report stays separate and hash-addressed.
"""
import hashlib
import json
from datetime import datetime,timezone

def canonical(report):
    return json.dumps(report,sort_keys=True,separators=(",",":"),ensure_ascii=False).encode()

def export(report,observed_at=None):
    if report.get("schema")!="tayf.rukn.k1.gate.v1" or report.get("original_verifier")!="pass" or report.get("shared_page_negative")!="pass":
        raise ValueError("verified K1 gate report required")
    if set(report.get("modes",{}))!={"fault","normal"}:
        raise ValueError("both modes required")
    stamp=observed_at or datetime.now(timezone.utc).isoformat()
    datetime.fromisoformat(stamp.replace("Z","+00:00"))
    digest=hashlib.sha256(canonical(report)).hexdigest()
    prefix="tayf-"+digest[:20]
    events=[]
    for mode in ("fault","normal"):
        m=report["modes"][mode]
        for label,payload in (("edd",m["disk_reads"]),("cr3",m["cr3_history"]),
                              ("ring3",m["ring3_entries"]),("page_faults",m["page_faults"]),
                              ("private_data",m["private_data_values"]),("serial",m["serial_hex"])):
            events.append({"id":prefix+"-"+str(len(events)),"timestamp":stamp,
                           "type":"tool_call","agent":"Tayf","model":"tayf.x86.pm.v1",
                           "input":mode+":"+label+" evidence sha256:"+digest,
                           "output":json.dumps({"payload":payload,"durationMeasured":False},ensure_ascii=False),
                           "duration":0,"status":"completed"})
    return {"id":prefix,"title":"Tayf / Rukn K1 (verified replay)","createdAt":stamp,
            "updatedAt":stamp,"model":"tayf.x86.pm.v1","events":events}

"""Independent disk/counter oracle, not proof of a physical device or Linux boot."""
import subprocess
import hashlib
import json
import tempfile
from types import SimpleNamespace
import unittest
from pathlib import Path
from unittest.mock import patch
from tools.native_device_evidence import prove, WORKER, COUNTERS
from tools.native_guest import initial_disk,written_sector

class NativeDeviceEvidence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Independent fixed formula; do not derive the oracle from the worker.
        cls.expected=bytes((i*73+31)%256 for i in range(512))+bytes((i*17+93)%256 for i in range(512))+bytes((1<<20)-1024)
        cls.good=dict(zip(COUNTERS,(2,1,1,1,1,1)))

    def compare(self,disk,counters):
        want_match=disk==self.expected
        want_accepted=want_match and all(counters[k]>=v for k,v in zip(COUNTERS,(2,1,1,1,1,1)))
        self.assertEqual(prove(disk,counters),{"disk_match":want_match,"accepted":want_accepted})

    def test_actual_guest_generators_and_pinned_disk(self):
        self.assertEqual(initial_disk()[:512]+written_sector()+initial_disk()[1024:],self.expected)
        self.compare(self.expected,self.good)
        self.compare(bytearray(self.expected),self.good)

    def test_each_counter_is_required(self):
        for k in COUNTERS:
            with self.subTest(counter=k):
                self.compare(self.expected,{**self.good,k:self.good[k]-1})
        self.compare(self.expected,{k:500_000_000 for k in COUNTERS})
        self.compare(self.expected,{k:2**63-1 for k in COUNTERS})

    def test_corruption_and_size(self):
        for off in (0,511,512,1023,1024,(1<<20)-1):
            with self.subTest(offset=off):
                disk=bytearray(self.expected);disk[off]^=255
                self.compare(disk,self.good)
        for disk in (b"",self.expected[:511],self.expected[:-1],self.expected+b"x",bytes(2<<20)):
            self.compare(disk,self.good)

    def test_reject_invalid_requests(self):
        for wire in ("0,2,1,1,1,1\n","0,-1,1,1,1,1,1\n","0,02,1,1,1,1,1\n",
                     "2097153,2,1,1,1,1,1\n","1,2,1,1,1,1,1\n",
                     "1,2,1,1,1,1,1\nzz\n","1,2,1,1,1,1,1\nFF\n",
                     "0,2,1,1,1,1,1\nextra\n","0,9223372036854775808,1,1,1,1,1\n"):
            p=subprocess.run([str(WORKER)],input=wire,text=True,capture_output=True,timeout=10)
            self.assertNotEqual(p.returncode,0,wire);self.assertFalse(p.stdout,wire)

    def test_launcher_receipt_fails_closed_after_serial_success(self):
        from tools import linux_native
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);kernel=root/"Image";kernel.write_bytes(b"synthetic")
            digest=hashlib.sha256(kernel.read_bytes()).hexdigest()
            machine=SimpleNamespace(
                mem=SimpleNamespace(cache=SimpleNamespace(enabled=True)),
                block=SimpleNamespace(disk=bytearray(self.expected),total_reads=2,total_writes=1,total_flushes=1),
                net=SimpleNamespace(connect=lambda peer:None,total_tx=1,total_rx=1),
                uart=SimpleNamespace(output=bytearray(b"synthetic")))
            for part in ("rejected","unavailable"):
                out=root/part
                argv=["linux_native","--arch","aarch64","--kernel",str(kernel),"--kernel-sha256",digest,
                      "--out",str(out),"--devices","--nonce","0"*32]
                with patch("sys.argv",argv), patch("builtins.print"), \
                     patch.object(linux_native,"pid1",return_value=b"init"), \
                     patch.object(linux_native,"build",return_value=b"archive"), \
                     patch.object(linux_native,"initial_disk",return_value=self.expected), \
                     patch.object(linux_native,"frame",return_value=b"frame"), \
                     patch.object(linux_native,"prepare",return_value=(machine,{},b"dtb")), \
                     patch.object(linux_native,"run",return_value={"status":"pass","pid1_status":"pass","reason":None}):
                    # Real worker sees zero peer matches. Missing worker must
                    # also never leave the prior pass status in the receipt.
                    if part=="unavailable":
                        with patch("tools.native_device_evidence.WORKER",Path("/nonexistent-tayf-device-worker")):
                            rc=linux_native.main()
                    else:
                        rc=linux_native.main()
                receipt=json.loads((out/"receipt.json").read_text())
                self.assertEqual((rc,receipt["status"],receipt["pid1_status"]),(1,"failed","pass"))
                if part=="rejected":self.assertTrue(receipt["device_proof"]["disk_match"])

    def test_transport_fails_closed(self):
        for counters in ({}, {**self.good,"read_ops":-1},{**self.good,"net_tx":True},{**self.good,"net_rx":2**63}):
            with self.assertRaises(ValueError):prove(self.expected,counters)
        with patch("tools.native_device_evidence.WORKER",Path("/nonexistent-tayf-device-worker")):
            with self.assertRaises(ValueError):prove(self.expected,self.good)
        for reply in ("0,1\n","1,1\nextra\n","pass\n",""):
            with patch("tools.native_device_evidence.subprocess.run",return_value=subprocess.CompletedProcess([],0,reply,"")):
                with self.assertRaises(ValueError):prove(self.expected,self.good)
        with patch("tools.native_device_evidence.subprocess.run",side_effect=subprocess.TimeoutExpired("worker",120)):
            with self.assertRaises(ValueError):prove(self.expected,self.good)

if __name__=="__main__":unittest.main()

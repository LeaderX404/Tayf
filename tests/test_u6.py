import random,struct,unittest
from u6_workload import run,PTX,pool_stream,Guest,BLK,NET
from universal.platforms import RiscV,Arm64,MIDELEG,SIE,SEIP
from universal.rv64_supervisor import STVEC,SEPC,SCAUSE,MSTATUS
from universal.plic import BASE as PLIC
from universal.ptx import run as ptx
from universal.ethos_u55 import run as ethos
from universal.fabric import Fabric,Window
from universal.virtio_block import Block
from universal.rv32 import Trap
class U6(unittest.TestCase):
    def test_workload(self):
        r=run();self.assertEqual(r["npu"]["outputs"],876);self.assertEqual(r["network"]["packets"],2)
    def test_plic_irq(self):
        g=Guest(RiscV,bytes(1024));m=g.m
        # MMIO instructions configure PLIC; CSR writes execute on the guest.
        g.mmio(PLIC+4,2);g.mmio(PLIC+8,5);g.mmio(PLIC+0x2080,6)
        def wr(c,value):
            m.regs[5]=value;struct.pack_into("<I",m.ram,m.pc,c<<20|5<<15|1<<12|0x73);m.step()
        wr(MIDELEG,SEIP)
        m.mode=1;wr(SIE,SEIP);wr(STVEC,0x3000);wr(0x100,2)
        m.net.irq=m.block.irq=1;resume=m.pc;m.step()
        self.assertEqual((m.pc,m.csrs[SCAUSE],m.csrs[SEPC]),(0x3000,(1<<63)|9,resume))
        self.assertEqual(g.mmio(PLIC+0x201004),2);g.mmio(BLK+0x64,1);g.mmio(PLIC+0x201004,2)
        self.assertEqual(g.mmio(PLIC+0x201004),1);g.mmio(NET+0x64,1);g.mmio(PLIC+0x201004,1)
        struct.pack_into("<I",m.ram,m.pc,0x10200073);m.step()
        self.assertEqual(m.pc,resume);self.assertFalse(m.plic.candidate())
    def test_bad_ptx_barrier_and_branch(self):
        f=Fabric(128,{"gpu":(Window(0,32,False,True),)})
        with self.assertRaises(Trap):ptx(PTX.replace("lower: add.u32 %r1, %r0, 10;","lower: ret;"),f,8)
        with self.assertRaises(Trap):ptx(PTX.replace("bra lower","bra missing"),f,8)
    def test_npu_invalid_region(self):
        f=Fabric(128,{"host":(Window(0,128,True,True),),"npu":(Window(0,16),Window(64,9,False,True))})
        before=f.snapshot()
        with self.assertRaises(Trap):ethos(pool_stream(4,4,1,2,2),f,{0:(0,16),1:(64,8)})
        self.assertEqual(before,f.snapshot())
    def test_block_malformed_fuzz(self):
        # Deterministic malformed descriptors must not alter disk; test 128
        # separate devices so one failed chain cannot poison later cases.
        rng=random.Random(601)
        for i in range(128):
            ram=bytearray(65536);b=Block(ram,bytes(1024));q=0x1000
            b.reg(0x70,1);b.reg(0x70,3);b.reg(0x24,1);b.reg(0x20,1);b.reg(0x70,11)
            for off,v in ((0x30,0),(0x38,8),(0x80,q),(0x90,q+0x100),(0xa0,q+0x200),(0x44,1),(0x70,15)):b.reg(off,v)
            # One invalid variant per request: ring alias, cyclic chain,
            # out-of-range DMA or reserved descriptor flags.
            case=i%4
            addr=[q+8,0x2000,65536+rng.randrange(256),0x2000][case]
            flags=[1,1,1,4][case]
            struct.pack_into("<QIHH",ram,q,addr,16,flags,0)
            struct.pack_into("<H",ram,q+0x102,1)
            with self.assertRaises(Trap):b.reg(0x50,0)
            self.assertEqual(b.disk,bytes(1024))
            self.assertEqual(b.get(q+0x202,2),0)
    def test_block_readonly(self):
        b=Block(bytearray(65536),bytes(1024),True)
        b.reg(0x14,0);self.assertEqual(b.reg(0x10),(1<<5)|(1<<9))
        self.assertEqual(b.reg(0x100),2)
    def test_peer_fault_isolation(self):
        from universal.platforms import Arm64
        from universal.virtio_net import HDR
        from u6_workload import ip_frames
        a,b=Guest(RiscV),Guest(Arm64);a.m.net.connect(b.m.net)
        for g in (a,b):g.setup(NET,1,[0x4000,0x5000])
        b.desc(0x4000,0,len(b.m.ram),1500,2);b.post(0x4000)
        data=bytes(HDR)+ip_frames()[0];a.m.ram[0x7000:0x7000+len(data)]=data
        a.desc(0x5000,0,0x7000,len(data),0);a.post(0x5000)
        a.mmio(NET+0x50,1)
        self.assertEqual(a.m.net.tx_count,1);self.assertEqual(a.m.net.irq,1)
        self.assertEqual(b.m.net.status&64,64);self.assertEqual(b.m.net.irq&2,2)
    def test_block_linux_ioprio_hint(self):
        ram=bytearray(65536);data=bytes([123])*512+bytes(512);b=Block(ram,data);q=0x1000
        b.reg(0x70,1);b.reg(0x70,3);b.reg(0x24,1);b.reg(0x20,1);b.reg(0x70,11)
        for off,v in ((0x30,0),(0x38,8),(0x80,q),(0x90,q+0x100),(0xa0,q+0x200),(0x44,1),(0x70,15)):b.reg(off,v)
        struct.pack_into("<IIQ",ram,0x2000,0,2<<13,0)
        for i,(a,n,flags,nxt) in enumerate(((0x2000,16,1,1),(0x2200,512,3,2),(0x2500,1,2,0))):struct.pack_into("<QIHH",ram,q+16*i,a,n,flags,nxt)
        struct.pack_into("<H",ram,q+0x102,1);b.reg(0x50,0)
        self.assertEqual(bytes(ram[0x2200:0x2400]),data[:512]);self.assertEqual(ram[0x2500],0);self.assertEqual(b.read_ops,1)
    def test_block_readonly_write_rejected(self):
        ram=bytearray(65536);b=Block(ram,bytes(1024),True);q=0x1000
        b.reg(0x70,1);b.reg(0x70,3);b.reg(0x24,1);b.reg(0x20,1);b.reg(0x24,0);b.reg(0x20,1<<5);b.reg(0x70,11)
        for off,v in ((0x30,0),(0x38,8),(0x80,q),(0x90,q+0x100),(0xa0,q+0x200),(0x44,1),(0x70,15)):b.reg(off,v)
        struct.pack_into("<IIQ",ram,0x2000,1,0,0);ram[0x2200:0x2400]=bytes([7])*512
        for i,(a,n,flags,nxt) in enumerate(((0x2000,16,1,1),(0x2200,512,1,2),(0x2500,1,2,0))):struct.pack_into("<QIHH",ram,q+16*i,a,n,flags,nxt)
        struct.pack_into("<H",ram,q+0x102,1);b.reg(0x50,0)
        self.assertEqual(b.disk,bytes(1024));self.assertEqual(ram[0x2500],1);self.assertEqual(b.write_ops,0)
    def test_linux_gate_peer(self):
        import socket,threading
        from tools.linux_u6 import ethernet,frame
        h,g=socket.socketpair();state={"received":0};nonce="0123456789abcdef"*2
        t=threading.Thread(target=ethernet,args=(h,nonce,state));t.start()
        with g:
            data=frame(nonce);g.sendall(struct.pack(">I",len(data))+data)
            response=g.recv(4,socket.MSG_WAITALL)
            self.assertEqual(struct.unpack(">I",response)[0],60)
            self.assertEqual(g.recv(60,socket.MSG_WAITALL),frame(nonce,True))
        t.join(2);self.assertFalse(t.is_alive());self.assertEqual(state["received"],1)
    def test_closure_diagnostic_bootargs(self):
        from u6_closure_gate import diagnostic_args
        receipt={"layout":{"cmdline":"console=hvc0 rdinit=/init initcall_debug maxcpus=1"}}
        self.assertEqual(diagnostic_args(receipt),[])
        receipt["layout"]["cmdline"]+=" initcall_blacklist=jent_mod_init cryptomgr.notests=1"
        self.assertEqual(diagnostic_args(receipt),["initcall_blacklist=jent_mod_init","cryptomgr.notests=1"])
    def test_modern_net_header_num_buffers(self):
        from universal.virtio_net import HDR
        from u6_workload import ip_frames
        tx,rx=Guest(RiscV),Guest(Arm64);tx.m.net.connect(rx.m.net)
        for g in (tx,rx):g.setup(NET,1,[0x4000,0x5000])
        packet=ip_frames()[0]
        rx.desc(0x4000,0,0x6000,2048,2);rx.post(0x4000)
        # Linux VERSION_1 header tail may be unspecified in TX.
        data=bytes(HDR-2)+b"\x7f\x23"+packet
        tx.m.ram[0x7000:0x7000+len(data)]=data
        tx.desc(0x5000,0,0x7000,len(data),0);tx.post(0x5000);tx.mmio(NET+0x50,1)
        self.assertEqual(bytes(rx.m.ram[0x6000:0x6000+HDR]),bytes(HDR-2)+b"\x01\x00")
        self.assertEqual(bytes(rx.m.ram[0x6000+HDR:0x6000+HDR+len(packet)]),packet)
        self.assertEqual((tx.m.net.tx_count,rx.m.net.rx_count),(1,1))
    def test_queue_stop_synchronizes_no_dma(self):
        b=Block(bytearray(65536),bytes(1024));q=0x1000
        b.reg(0x70,1);b.reg(0x70,3);b.reg(0x24,1);b.reg(0x20,1);b.reg(0x70,11)
        for off,v in ((0x30,0),(0x38,8),(0x80,q),(0x90,q+0x100),(0xa0,q+0x200),(0x44,1),(0x70,15)):b.reg(off,v)
        b.reg(0x44,0);self.assertEqual(b.reg(0x44),0)
        before=bytes(b.ram)
        with self.assertRaises(Trap):b.reg(0x50,0)
        with self.assertRaises(Trap):b.process(0)
        self.assertEqual(bytes(b.ram),before)
    def test_queue_negotiation(self):
        b=Block(bytearray(65536),bytes(1024))
        b.reg(0x70,1);b.reg(0x70,3);b.reg(0x24,0);b.reg(0x20,1<<31);b.reg(0x70,11)
        self.assertEqual(b.status,3)
if __name__=="__main__":unittest.main()

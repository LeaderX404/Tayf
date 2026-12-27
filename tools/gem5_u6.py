"""gem5 SE-mode configuration for the exact U6 static ELF corpus.
Invoke using an architecture-enabled gem5 binary, NOT ordinary Python.
"""
import sys
import m5
from m5.objects import (System,SrcClockDomain,VoltageDomain,AddrRange,SystemXBar,
                        MemCtrl,DDR3_1600_8x8,SEWorkload,Process,Root)
if len(sys.argv)!=4:raise SystemExit("gem5_u6.py ARCH ELF GUEST_STDOUT")
arch,elf,output=sys.argv[1:]
if arch=="riscv64":
    from m5.objects import RiscvTimingSimpleCPU as CPU
elif arch=="aarch64":
    from m5.objects import ArmTimingSimpleCPU as CPU
else:raise SystemExit("unsupported arch")
system=System();system.clk_domain=SrcClockDomain(clock="1GHz",voltage_domain=VoltageDomain())
system.mem_mode="timing";system.mem_ranges=[AddrRange("32MiB")]
system.cpu=CPU();system.membus=SystemXBar()
system.cpu.icache_port=system.membus.cpu_side_ports;system.cpu.dcache_port=system.membus.cpu_side_ports
system.cpu.createInterruptController();system.system_port=system.membus.cpu_side_ports
system.mem_ctrl=MemCtrl(dram=DDR3_1600_8x8(range=system.mem_ranges[0]));system.mem_ctrl.port=system.membus.mem_side_ports
system.workload=SEWorkload.init_compatible(elf)
proc=Process(cmd=[elf],output=output);system.cpu.workload=proc;system.cpu.createThreads()
root=Root(full_system=False,system=system);m5.instantiate()
event=m5.simulate(1_000_000_000)
print("TAYF_GEM5_EVENT",event.getCause(),event.getCode())
sys.exit(0 if event.getCause()=="exiting with last active thread context" and event.getCode()==0 else 1)

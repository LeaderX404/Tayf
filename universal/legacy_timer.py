"""Restricted 8259A/8254 setup and logical IRQ0 for the Rukn timer witness.

Only cascading initialization, masks, non-specific EOI, and channel 0 mode 2.
A chosen ratio maps guest dispatch steps to PIT input clocks; not physical time.
"""
from .rv32 import Trap

STEPS_PER_PIT_CLOCK=64

class Timer:
    def __init__(self):
        self.init=[0,0]
        self.base=[8,0x70]
        self.mask=[255,255]
        self.control=False
        self.low=None
        self.period=0
        self.next_tick=None
        self.pending=False
        self.in_service=False
        self.delivered=0

    def write(self,port,value,steps):
        if port in (0x20,0xA0):
            n=int(port==0xA0)
            if value==0x11:
                self.init[n]=1
                self.mask[n]=255
                if n==0:
                    self.pending=self.in_service=False
            elif port==0x20 and value==0x20 and self.in_service:
                self.in_service=False
            else:
                raise Trap("unsupported 8259 command")
        elif port in (0x21,0xA1):
            n=int(port==0xA1)
            state=self.init[n]
            if state==1:
                if value&7: raise Trap("invalid 8259 vector base")
                self.base[n]=value
                self.init[n]=2
            elif state==2:
                if value!=(2 if n else 4): raise Trap("unsupported PIC cascade")
                self.init[n]=3
            elif state==3:
                if value!=1: raise Trap("unsupported PIC mode")
                self.init[n]=0
            else:
                if value not in ((255,) if n else (254,255)):
                    raise Trap("only IRQ0 modeled")
                self.mask[n]=value
        elif port==0x43:
            if value!=0x34:
                raise Trap("only PIT channel 0, lo/hi mode 2")
            self.control=True
            self.low=None
        elif port==0x40:
            if not self.control:
                raise Trap("PIT mode not programmed")
            if self.low is None:
                self.low=value
            else:
                self.period=((self.low | value<<8) or 65536)*STEPS_PER_PIT_CLOCK
                self.next_tick=steps+self.period
                self.low=None
        else:
            raise Trap("unsupported legacy I/O")

    def update(self,steps):
        if self.next_tick is not None and steps>=self.next_tick:
            self.pending=True
            self.next_tick+=((steps-self.next_tick)//self.period+1)*self.period

    def ready(self):
        return self.pending and not self.in_service and not self.mask[0]&1

    def accept(self):
        if not self.ready():
            raise Trap("IRQ0 not pending")
        self.pending=False
        self.in_service=True
        self.delivered+=1
        return self.base[0]

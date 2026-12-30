"""Host-side receipt checks, independent of any guest engine."""
import re

def serial_marker_count(serial,marker):
    # A kept early console and the normal console can emit the exact same
    # timestamped printk record twice. Deduplicate only adjacent identical
    # timestamped copies, never different events or bare repeated markers.
    count=0;last=None
    for line in serial.splitlines():
        if line==marker:count+=1
        elif re.match(rb"^\[ *[0-9]+\.[0-9]+\] ",line) and line.endswith(b"] "+marker):
            if line!=last:count+=1
        last=line
    return count


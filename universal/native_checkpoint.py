"""Bounded, versioned local snapshots at native guest instruction boundaries.

No pickle or executable serialization. Hashes detect corruption and bind a
snapshot to the exact boot inputs; they are not signatures or authorization.
The page-walk memoization cache is derived state and is rebuilt on resume.
"""
import hashlib
import json
import os
import tempfile
import zipfile
from pathlib import Path
from .rv32 import Trap

SCHEMA = "tayf.native-checkpoint.v1"
MAX_META = 32 << 20
MAX_RAM = 512 << 20
NET_FIELDS = ("status", "irq", "sel", "dsel", "fsel", "features", "tx_count",
              "rx_count", "dropped_frames", "total_tx", "total_rx")
BLOCK_FIELDS = ("read_ops", "write_ops", "flush_ops", "total_reads",
                "total_writes", "total_flushes")
QUEUE_FIELDS = {"n", "ready", "desc", "avail", "used", "last"}
CPU_FIELDS = {
    "aarch64": ("pc", "sp", "steps", "el", "sp_el1", "nzcv", "daif"),
    "riscv64": ("pc", "steps", "mode", "mtime", "mtimecmp", "soft_pending", "word"),
}


def digest(data):
    return hashlib.sha256(data).hexdigest()


def canonical(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()


def fingerprint(root):
    """Reject resume across even an accidental edit to the native engine."""
    h = hashlib.sha256()
    paths = sorted(Path(root).glob("universal/*.py"))
    paths += [Path(root) / "tools" / x for x in
              ("linux_native.py", "native_guest.py", "make_initramfs.py", "linux_burhan.py", "native_device_evidence.py")]
    # The boot planner now executes native code. Bind both the compiled worker
    # and its source to checkpoint identity, not merely the Python transport.
    paths += [Path(root) / "أصلي" / x for x in
              ("شجرة-أجهزة-لينكس.برهان", "خطة-إقلاع-لينكس.برهان",
               "تشغيل-خطة-لينكس.برهان", "نقل-سداسي.برهان",
               "أرشيف-إقلاع.برهان", "تشغيل-أرشيف-إقلاع.برهان", "بوابة-دليل-لينكس.برهان", "بوابة-دليل-أجهزة-لينكس.برهان", "قطاع-ضيف-لينكس.برهان")]
    paths += [Path(root) / "build" / x for x in ("tayf-linux-plan", "tayf-initramfs", "tayf-linux-evidence", "tayf-linux-device-evidence")]
    for p in paths:
        h.update(str(p.relative_to(root)).encode() + b"\0" + hashlib.sha256(p.read_bytes()).digest())
    return h.hexdigest()


def fields(obj, keys):
    return {k: getattr(obj, k) for k in keys}


def net_state(d, block=False):
    return {**fields(d, NET_FIELDS + (BLOCK_FIELDS if block else ())),
            "queues": d.queues, "frames": [x.hex() for x in d.frames]}


def machine_state(m, arch, run, peer_matches):
    if m.stopped:
        raise ValueError("cannot checkpoint a stopped guest")
    r = {"cpu": fields(m, CPU_FIELDS[arch]),
         "registers": m.x if arch == "aarch64" else m.regs,
         "system": sorted((m.sys if arch == "aarch64" else m.csrs).items()),
         "trace": m.exceptions if arch == "aarch64" else m.traps,
         "reservation": m.reservation, "device_faults": m.device_faults,
         "uart": {"output": m.uart.output.hex(), "regs": sorted(m.uart.regs.items())},
         "net": net_state(m.net),
         "block": net_state(m.block, True) if m.block is not None else None,
         "peer": net_state(m.net.peer) if m.net.peer is not None else None,
         "run": run, "peer_matches": peer_matches}
    if arch == "aarch64":
        r["interrupt"] = {**fields(m.gic, ("enabled", "software", "dist", "cpu", "pmr",
                                            "bpr", "priorities", "config", "group")),
                          "active": sorted(m.gic.active)}
    else:
        r["interrupt"] = {"priority": sorted(m.plic.priority.items()),
                          **fields(m.plic, ("enable", "threshold")),
                          "active": sorted(m.plic.active)}
    # This runner's isolated peer has no guest CPU or active DMA queues.
    # Reject any other topology rather than silently dropping its RAM/state.
    if m.net.peer is not None:
        p = m.net.peer
        if (p.peer is not m.net or len(p.ram) != 4096 or any(p.ram)
                or any(q["ready"] for q in p.queues)):
            raise ValueError("unsupported checkpoint peer topology")
    return r


def write_checkpoint(path, m, arch, identity, run, peer_matches=0):
    path = Path(path)
    disk = m.block.disk if m.block is not None else b""
    state = machine_state(m, arch, run, peer_matches)
    meta = canonical({"schema": SCHEMA, "arch": arch, "identity": identity,
                      "ram_base": m.mem.base, "ram_size": len(m.ram),
                      "ram_sha256": digest(m.ram), "disk_size": len(disk),
                      "disk_sha256": digest(disk), "state": state})
    if len(meta) > MAX_META:
        raise ValueError("checkpoint metadata budget")
    fd, tmp = tempfile.mkstemp(prefix=".native-checkpoint-", dir=path.parent)
    os.close(fd)
    try:
        with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_DEFLATED,
                             compresslevel=1) as z:
            z.writestr("state.json", meta)
            z.writestr("state.sha256", digest(meta))
            z.writestr("ram.bin", m.ram)
            z.writestr("disk.bin", disk)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def exact(obj, keys, label):
    if not isinstance(obj, dict) or set(obj) != set(keys):
        raise ValueError("checkpoint " + label + " shape")
    return obj


def uint(v, bits=64):
    if type(v) is not int or not 0 <= v < 1 << bits:
        raise ValueError("checkpoint unsigned integer")
    return v


def vector(v, size=None, maximum=None):
    if not isinstance(v, list) or (size is not None and len(v) != size) or (maximum is not None and len(v) > maximum):
        raise ValueError("checkpoint vector shape")
    return v


def integers(v, size=None, bits=64, maximum=None):
    return [uint(n, bits) for n in vector(v, size, maximum)]


def pairs(v, expected=None):
    out = {}
    for pair in vector(v, maximum=4096):
        k, n = vector(pair, 2)
        if expected is None:
            k = uint(k)
        elif k not in expected:
            raise ValueError("checkpoint register name")
        if k in out:
            raise ValueError("checkpoint duplicate register")
        out[k] = uint(n)
    if expected is not None and set(out) != set(expected):
        raise ValueError("checkpoint register set")
    return out


def restore_net(d, s, block=False):
    keys = NET_FIELDS + (BLOCK_FIELDS if block else ())
    exact(s, (*keys, "queues", "frames"), "VirtIO")
    for k in keys:
        setattr(d, k, uint(s[k]))
    d.queues = []
    for q in vector(s["queues"], d.queue_count):
        exact(q, QUEUE_FIELDS, "queue")
        q = {k: uint(v) for k, v in q.items()}
        if q["ready"] not in (0, 1) or q["n"] > 16 or q["n"] & (q["n"]-1) or q["last"] >= 65536:
            raise ValueError("checkpoint invalid queue")
        if q["ready"]:
            if not q["n"]:
                raise ValueError("checkpoint empty ready queue")
            for k, size, align in (("desc", 16*q["n"], 16), ("avail", 6+2*q["n"], 2), ("used", 6+8*q["n"], 4)):
                if q[k] % align:
                    raise ValueError("checkpoint ring alignment")
                d.range(q[k], size)
        d.queues.append(q)
    d.frames = [bytes.fromhex(x) for x in vector(s["frames"], maximum=16)]
    if any(not 14 <= len(f) <= 1514 for f in d.frames):
        raise ValueError("checkpoint frame size")


def read_checkpoint(path, m, arch, identity):
    """Restore only a newly prepared machine, never deserialize live objects."""
    try:
        return _read_checkpoint(path, m, arch, identity)
    except (TypeError, KeyError, Trap, OverflowError, IndexError) as e:
        raise ValueError("invalid checkpoint state") from e


def _read_checkpoint(path, m, arch, identity):
    try:
        with zipfile.ZipFile(path) as z:
            names = z.namelist()
            if len(names) != 4 or set(names) != {"state.json", "state.sha256", "ram.bin", "disk.bin"}:
                raise ValueError("checkpoint archive members")
            if z.getinfo("state.json").file_size > MAX_META or z.getinfo("state.sha256").file_size != 64:
                raise ValueError("checkpoint metadata size")
            data = z.read("state.json")
            if z.read("state.sha256").decode("ascii") != digest(data):
                raise ValueError("checkpoint metadata digest")
            meta = json.loads(data)
            exact(meta, ("schema", "arch", "identity", "ram_base", "ram_size", "ram_sha256",
                         "disk_size", "disk_sha256", "state"), "metadata")
            disk_size = len(m.block.disk) if m.block is not None else 0
            if (meta["schema"] != SCHEMA or meta["arch"] != arch or meta["identity"] != identity
                    or meta["ram_base"] != m.mem.base or meta["ram_size"] != len(m.ram)
                    or meta["disk_size"] != disk_size or len(m.ram) > MAX_RAM):
                raise ValueError("checkpoint boot identity mismatch")
            if z.getinfo("ram.bin").file_size != len(m.ram) or z.getinfo("disk.bin").file_size != disk_size:
                raise ValueError("checkpoint memory size")
            ram, disk = z.read("ram.bin"), z.read("disk.bin")
            if digest(ram) != meta["ram_sha256"] or digest(disk) != meta["disk_sha256"]:
                raise ValueError("checkpoint memory digest")
    except (zipfile.BadZipFile, KeyError, UnicodeError, TypeError, OSError) as e:
        raise ValueError("invalid checkpoint archive") from e
    s = exact(meta["state"], ("cpu", "registers", "system", "trace", "reservation",
                              "device_faults", "uart", "net", "block", "peer", "run",
                              "peer_matches", "interrupt"), "machine")
    cpu = exact(s["cpu"], CPU_FIELDS[arch], "CPU")
    if not 0 <= uint(cpu["steps"]) < m.budget:
        raise ValueError("checkpoint requires a larger step budget")
    if (arch == "aarch64" and cpu["el"] not in (0, 1)
            or arch == "riscv64" and cpu["mode"] not in (0, 1, 3)):
        raise ValueError("checkpoint privilege level")
    for k in CPU_FIELDS[arch]:
        setattr(m, k, uint(cpu[k]))
    if arch == "aarch64":
        m.x = integers(s["registers"], 31)
        m.sys = pairs(s["system"], m.sys)
        m.exceptions = []
        for row in vector(s["trace"], maximum=65536):
            origin, pc, esr, far, irq = vector(row, 5)
            if type(irq) is not bool or origin not in (0, 1):
                raise ValueError("checkpoint exception trace")
            m.exceptions.append((uint(origin), uint(pc), uint(esr),
                                 None if far is None else uint(far), irq))
        irq = exact(s["interrupt"], ("enabled", "software", "dist", "cpu", "pmr", "bpr",
                                      "priorities", "config", "group", "active"), "GIC")
        for k in ("enabled", "software", "dist", "cpu", "pmr", "bpr"):
            setattr(m.gic, k, uint(irq[k]))
        for k, n in (("priorities", 64), ("config", 4), ("group", 2)):
            setattr(m.gic, k, integers(irq[k], n, 32))
        m.gic.active = set(integers(irq["active"], maximum=64, bits=6))
    else:
        m.regs = integers(s["registers"], 32)
        m.csrs = pairs(s["system"], m.csrs)
        m.traps = [tuple(integers(row, 4)) for row in vector(s["trace"], maximum=65536)]
        irq = exact(s["interrupt"], ("priority", "enable", "threshold", "active"), "PLIC")
        m.plic.priority = pairs(irq["priority"], m.plic.priority)
        m.plic.enable, m.plic.threshold = uint(irq["enable"]), uint(irq["threshold"])
        m.plic.active = set(integers(irq["active"], maximum=2, bits=2))
    m.reservation = None if s["reservation"] is None else tuple(integers(s["reservation"], 2))
    m.device_faults = vector(s["device_faults"], maximum=64)
    uart = exact(s["uart"], ("output", "regs"), "UART")
    m.uart.output = bytearray.fromhex(uart["output"])
    if len(m.uart.output) > m.uart.limit:
        raise ValueError("checkpoint UART budget")
    m.uart.regs = pairs(uart["regs"])
    m.ram[:] = ram
    m.mem.cache.clear()
    restore_net(m.net, s["net"])
    if (m.block is None) != (s["block"] is None) or (m.net.peer is None) != (s["peer"] is None):
        raise ValueError("checkpoint device topology")
    if m.block is not None:
        m.block.disk[:] = disk
        restore_net(m.block, s["block"], True)
    if m.net.peer is not None:
        restore_net(m.net.peer, s["peer"])
        if any(q["ready"] for q in m.net.peer.queues):
            raise ValueError("checkpoint peer DMA unsupported")
    run = exact(s["run"], ("user_steps", "recent_pc", "last_serial_size"), "runner")
    run = {"user_steps": uint(run["user_steps"]),
           "recent_pc": integers(run["recent_pc"], maximum=32),
           "last_serial_size": uint(run["last_serial_size"])}
    if run["user_steps"] > m.steps or run["last_serial_size"] > len(m.uart.output):
        raise ValueError("checkpoint runner counters")
    return run, uint(s["peer_matches"])

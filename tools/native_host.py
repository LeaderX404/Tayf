"""Read-only host readiness checks; signals are not hardware attestation."""
import os
from pathlib import Path
import platform
import stat
import subprocess

SYS = Path("/sys")
KVM = Path("/dev/kvm")
KVM_GET_API_VERSION = 0xAE00
KVM_API_VERSION = 12
VIRTUAL_MACHINES = {
    "acrn", "apple", "bhyve", "bochs", "hyperv", "kvm", "microsoft", "oracle",
    "parallels", "powervm", "qemu", "qnx", "uml", "vmware", "xen", "zvm",
}


def host_field(path):
    try:
        with path.open("rb") as stream:
            data = stream.read(256)
        return data.rstrip(b"\0\n").decode("utf-8", "replace") or None
    except OSError:
        return None


def detect_vm():
    try:
        result = subprocess.run(("systemd-detect-virt", "--vm"), text=True,
                                capture_output=True, timeout=2, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return None
    value = result.stdout.strip()
    return value if len(value) <= 40 and value.isascii() else None


def assess():
    host = {"machine": platform.machine(), "kernel": platform.release(),
            "system": platform.system()}
    if host["system"] != "Linux" or host["machine"] != "aarch64":
        return host, "requires a native Linux aarch64 host"

    host["board_model"] = host_field(SYS / "firmware/devicetree/base/model")
    host["product_name"] = host_field(SYS / "class/dmi/id/product_name")
    host["virtual_machine"] = detect_vm()
    model = (host["board_model"] or "").lower()
    product = (host["product_name"] or "").lower()
    known_virtual = (
        host["virtual_machine"] in VIRTUAL_MACHINES
        or model in ("linux,dummy-virt", "tayf,arm64-v1")
        or "qemu" in model or "qemu" in product
    )
    if known_virtual:
        return host, "detected a virtual or emulated ARM64 host; use the separate software lab"

    # Open and ask the KVM driver itself. A character device with this name
    # can exist even when the current account or container cannot use KVM.
    import fcntl

    try:
        # Refuse ordinary files before opening; recheck the opened descriptor.
        if not stat.S_ISCHR(KVM.stat().st_mode):
            return host, "/dev/kvm is not a character device"
        fd = os.open(KVM, os.O_RDWR | os.O_CLOEXEC | os.O_NONBLOCK)
        try:
            if not stat.S_ISCHR(os.fstat(fd).st_mode):
                return host, "/dev/kvm is not a character device"
            host["kvm_api_version"] = fcntl.ioctl(fd, KVM_GET_API_VERSION, 0)
        finally:
            os.close(fd)
    except OSError as error:
        return host, f"/dev/kvm unavailable: {error.strerror}"

    if host["kvm_api_version"] != KVM_API_VERSION:
        return host, f"unsupported KVM API version: {host['kvm_api_version']}"
    return host, None

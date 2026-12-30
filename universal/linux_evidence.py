"""Transport for the original Burhan serial evidence counter."""
def serial_marker_count(serial,marker):
    # Zero user steps ensures this request can never constitute an acceptance
    # receipt. Only the native counter is consumed by this compatibility API.
    from tools.linux_burhan import accept
    return accept("aarch64",{"user_steps":0,"shutdown":"step-budget"},serial,marker)["marker_count"]


def boot_evidence(arch,user,stopped,shutdown,serial,marker=None,pid1_marker=None):
    from tools.linux_burhan import compat_accept
    return compat_accept(arch,user,stopped,shutdown,serial,marker,pid1_marker)

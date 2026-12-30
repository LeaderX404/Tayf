"""Exercise the actual ARM64-hosted Burhan Linux workers, not guest boot."""
import json
from burhan_linux_load import attempt

if __name__ == "__main__":
    # Every chunk is nonzero, so the transport exceeds the old 4 MiB arena.
    data = bytes(range(256)) * (6 * 1024 * 1024 // 256)
    result = attempt(data)
    print(json.dumps(result, sort_keys=True), flush=True)
    assert result["status"] == "pass", result
    assert result["nonzero_chunks"] == 12288, result
    assert result["last_completed_report"] == "loaded,6291456", result
    print("TAYF_LINUX_DENSE_LOAD=6MiB; guest boot not tested")

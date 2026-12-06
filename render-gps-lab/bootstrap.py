"""Capacity-only bootstrap. No GPS acquisition, reconstruction or data transfer."""
import json
import os
import signal
import threading
from datetime import datetime, timezone
from pathlib import Path

stop = threading.Event()
for sig in (signal.SIGTERM, signal.SIGINT):
    signal.signal(sig, lambda *_: stop.set())

root = Path("/var/data")
if not root.is_dir():
    raise RuntimeError("Persistent disk /var/data is missing")
minimum_free = 20 * 1024**3
def status():
    disk = os.statvfs(root)
    total = disk.f_blocks * disk.f_frsize
    free = disk.f_bavail * disk.f_frsize
    if total < 80 * 1024**3:
        raise RuntimeError("Disk capacity below the authorized minimum of 80 GiB")
    return {
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "phase": "CAPACITY_READY_RESTORE_PENDING",
        "disk_total_bytes": total,
        "disk_available_bytes": free,
        "minimum_free_bytes": minimum_free,
        "capacity_ok": free >= minimum_free,
        "gps_controller_enabled": False,
        "private_archives_imported": False,
        "backup_restore_tested": False,
    }

while not stop.is_set():
    payload = status()
    temp = root / "capacity-status.json.tmp"
    with temp.open("w") as out:
        json.dump(payload, out, sort_keys=True)
        out.flush()
        os.fsync(out.fileno())
    temp.replace(root / "capacity-status.json")
    print(json.dumps(payload, sort_keys=True), flush=True)
    stop.wait(300)
print("Capacity bootstrap stopped safely", flush=True)

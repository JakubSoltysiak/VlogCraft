"""Exercise scratch recovery after a real commit denial inside one disposable Windows job."""
import argparse
import ctypes
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

import psutil

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from benchmarks.owned_process import ProcessScope
import export_scratch

LIMIT = 80 * 1024**2
REQUEST = 128 * 1024**2


def worker(root):
    # Inject exactly between the catalog staging flush and its publication.
    replace = os.replace
    def before_publication(src, dst):
        if Path(dst).suffix != ".json":
            return replace(src, dst)
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.VirtualAlloc.argtypes = [ctypes.c_void_p, ctypes.c_size_t, ctypes.c_ulong, ctypes.c_ulong]
        kernel.VirtualAlloc.restype = ctypes.c_void_p
        memory = psutil.Process().memory_info()
        allocation = kernel.VirtualAlloc(None, REQUEST, 0x3000, 0x04)
        error = ctypes.get_last_error()
        print(json.dumps({"allocation_denied": allocation is None, "win32_error": error,
                          "private_bytes_before_request": memory.private}), flush=True)
        # Abrupt loss bypasses Python cleanup. Windows releases the job member's
        # address space even if an unexpected allocation succeeded.
        os._exit(73 if not allocation and error in (8, 1455, 1816) else 74)
    os.replace = before_publication
    with export_scratch.create(root / "catalog", root / "master.mp4"):
        raise AssertionError("The injected catalog interruption was missed")


def exercise():
    with tempfile.TemporaryDirectory(prefix="vc-pressure-") as directory:
        root = Path(directory)
        master = root / "master.mp4"
        master.write_bytes(b"already verified fixture delivery")
        pinned = hashlib.sha256(master.read_bytes()).hexdigest()
        with ProcessScope(process_memory_bytes=LIMIT) as scope:
            child = scope.launch([sys.executable, __file__, "--worker", str(root)], stdout=subprocess.PIPE)
            data, _ = child.communicate(timeout=20)
            assert child.returncode == 73, (child.returncode, data)
            exited = time.monotonic()
            members_at_exit = len(scope.members())
            while scope.members() and time.monotonic() - exited < 3:
                time.sleep(.025)
            drain_ms = round((time.monotonic() - exited) * 1000, 3)
        record = json.loads(data)
        assert record["allocation_denied"] and 0 < record["private_bytes_before_request"] < LIMIT
        assert scope.report["remaining_owned_processes"] == scope.report["job_members_at_cleanup"] == 0, scope.report
        [scratch] = root.glob(".vlogcraft_*")
        work = root / "catalog"
        assert export_scratch.clear(work, [scratch / "referenced"]) == 0
        assert export_scratch.clear(work, []) == 1 and not scratch.exists()
        with export_scratch.create(work, master) as retry:
            (retry / "master.partial.mp4").write_bytes(b"retry")
        assert not retry.exists() and not list(export_scratch.catalog(work).iterdir())
        assert hashlib.sha256(master.read_bytes()).hexdigest() == pinned
        return {**record, "process_limit_bytes": LIMIT, "requested_commit_bytes": REQUEST, "child_exit": child.returncode,
                "old_master_sha256": pinned, "reclaimed": 1, "retry_clean": True, "survivors": 0,
                "job_members_at_child_exit": members_at_exit, "natural_drain_ms": drain_ms}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--worker", type=Path)
    args = parser.parse_args()
    if args.worker:
        worker(args.worker)
    else:
        print(json.dumps(exercise()))

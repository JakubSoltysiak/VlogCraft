"""Measure parent Python allocations while an owned export subprocess emits diagnostics."""
import json
from pathlib import Path
import sys
import tempfile
import time
import tracemalloc
from types import SimpleNamespace

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from native_project_render import ProjectVideo


def measure():
    command = [sys.executable, "-c", (
        "import sys\n"
        "block = bytes(65536)\n"
        "for _ in range(512): sys.stderr.buffer.write(block)\n"
        "sys.stderr.buffer.flush()"
    )]
    with tempfile.TemporaryDirectory() as directory:
        work = Path(directory)
        with ProjectVideo(SimpleNamespace(spans=[]), work, Path(sys.executable), None, 20,
                          lambda: False, "measure", None) as video:
            tracemalloc.start()
            try:
                start = time.perf_counter()
                video.run(command, work)
                current, peak = tracemalloc.get_traced_memory()
                elapsed = time.perf_counter() - start
            finally:
                tracemalloc.stop()
            return {"stderr_bytes_written": 512 * 65536, "parent_traced_peak_bytes": peak,
                    "parent_traced_current_bytes": current, "elapsed_seconds": elapsed,
                    "reaped": video.active is None}


if __name__ == "__main__":
    print(json.dumps(measure()))

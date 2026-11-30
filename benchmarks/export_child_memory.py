"""Measure Python allocations for discarded export diagnostics or native receipt parsing."""
import argparse
import json
from pathlib import Path
import sys
import tempfile
import time
import tracemalloc
from types import SimpleNamespace

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from native_project_render import collect, ProjectVideo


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


def measure_native_receipt():
    receipt = b'{"wall_ms":16.5,"samples":[{"work_ms":10},{"work_ms":20}]}'
    with tempfile.TemporaryDirectory() as directory:
        log = Path(directory) / "native.log"
        with log.open("wb") as stream:
            block = bytes(65536)
            for _ in range(512):
                stream.write(block)
            # The first JSON prefix continues the diagnostic; only the second starts a record.
            stream.write(receipt + b"\r\n" + receipt + b"\r\n")
        tracemalloc.start()
        try:
            start = time.perf_counter()
            result = collect(log)
            _, peak = tracemalloc.get_traced_memory()
            elapsed = time.perf_counter() - start
        finally:
            tracemalloc.stop()
        return {"diagnostic_bytes": len(block) * 512, "exact_receipt": result,
                "parent_peak_traced_bytes": peak, "elapsed_seconds": elapsed}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--native-receipt", action="store_true", help="Measure the native log reader")
    args = parser.parse_args()
    print(json.dumps(measure_native_receipt() if args.native_receipt else measure()))

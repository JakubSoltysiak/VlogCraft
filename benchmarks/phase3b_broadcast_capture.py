"""Collect an opt-in 12-second DxgKrnl fence/context diagnostic on a prepared playback image."""
import argparse
import os
from pathlib import Path
import subprocess
import sys
import uuid

from phase3b_stall_campaign import (BASELINES, CONTROLLED_ENV_KEYS, PROTECTED_FIXTURE_SHA256,
                                    ROOT, conditions, digest, read, save, verify)

DXG = "Microsoft-Windows-DxgKrnl"
KEYWORDS = "0xc043"


def capture(image, results):
    exe = Path(image["diagnostic_executable"])
    host = BASELINES[image["diagnostic_host_baseline"]]["host_sha256"]
    worker = image["diagnostic_worker_sha256"]
    media = Path(image["media"])
    def check_inputs():
        verify(exe, host, worker)
        if [digest(media / f"h264-4k60-{i}.mp4") for i in range(3)] != PROTECTED_FIXTURE_SHA256:
            raise ValueError("Protected composition fixtures differ")
    check_inputs()
    condition = conditions()
    if condition["ac"] is not True:
        raise ValueError("The capture requires AC power")
    results.mkdir(parents=True, exist_ok=False)
    logger = "VlogCraft-Picture-" + uuid.uuid4().hex
    etl = results / "gpu.private.etl"
    def collect(*args):
        with (results / "collector.private.log").open("ab") as log:
            return subprocess.run(args, stdout=log, stderr=subprocess.STDOUT).returncode
    env = {k:v for k,v in os.environ.items() if k not in CONTROLLED_ENV_KEYS}
    env.update(PYTHONUTF8="1", VLOGCRAFT_OFFLINE_TEST="1", VLOGCRAFT_QA_KEEP_VISIBLE="1",
               VLOGCRAFT_EXPERIMENTAL_PICTURE_HANDOFF="1",
               VLOGCRAFT_HANDOFF_TRACE_FILE=str(results / "slots.private.csv"),
               VLOGCRAFT_STALL_CAPTURE=str(results / "stall.private.jsonl"))
    options = ["--seconds", "12", "--width", "3840", "--rate", "60/1", "--cut", ".5",
               "--layers", "3", "--window-mode", "visible", "--trace", "--actual-display"]
    record = {"conditions": condition, "provider": DXG, "keywords": KEYWORDS, "host_sha256": host, "worker_sha256": worker,
              "media_sha256": PROTECTED_FIXTURE_SHA256, "options": options, "instrumented": True}
    try:
        record["start"] = collect("logman", "start", logger, "-p", DXG, KEYWORDS, "5", "-bs", "256",
                                  "-nb", "32", "128", "-o", str(etl), "-f", "bin", "-max", "768", "-ets")
        if record["start"]:
            raise RuntimeError("Unable to start private graphics collector; see collector log")
        try:
            record["rundown_before"] = collect("xperf", "-capturestate", logger, DXG + ":" + KEYWORDS)
            with (results / "supervisor.log").open("xb") as log:
                record["playback"] = subprocess.run(
                    [sys.executable, "benchmarks/run_qa.py", "--results", str(results / "supervisor"),
                     "--status", str(results / "status.json"), "--timeout", "140", "--", sys.executable,
                     "benchmarks/native_playback.py", str(exe), str(media), str(results / "playback"), *options],
                    cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT, timeout=180).returncode
            record["rundown_after"] = collect("xperf", "-capturestate", logger, DXG + ":" + KEYWORDS)
        finally:
            record["stop"] = collect("logman", "stop", logger, "-ets")
        check_inputs()
        if any(record[key] for key in ("rundown_before", "playback", "rundown_after", "stop")):
            raise RuntimeError("Incomplete diagnostic; see the retained collector and playback logs")
    finally:
        save(results / "conditions.private.json", record)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image", type=Path, help="Prepared refill-image.private.json with the QPC handoff trace worker")
    parser.add_argument("results", type=Path)
    args = parser.parse_args()
    capture(read(args.image), args.results.resolve())

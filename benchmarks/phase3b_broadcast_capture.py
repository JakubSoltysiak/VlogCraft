"""Collect a playback incident or GPU scheduler diagnostic on a prepared image."""
import argparse
import os
from pathlib import Path
import subprocess
import sys
import uuid

from phase3b_stall_campaign import (BASELINES, CONTROLLED_ENV_KEYS, EDITOR_PREVIEW, ORDINARY_TRACE_BASE,
                                    ORDINARY_TRACE_KEY, ORDINARY_TRACE_PATCH, LATE_TRACE_BASE, LATE_TRACE_PATCH,
                                    INCIDENT_TRACE_PATCH, STARTUP_UI, WORKER,
                                    PROTECTED_FIXTURE_SHA256, ROOT, conditions, digest, read, save, serial, verify)

DXG = "Microsoft-Windows-DxgKrnl"
KEYWORDS = "0xc043"
D3D11 = "Microsoft-Windows-Direct3D11"


def capture(image, results, *, ordinary=False, seconds=12, incident=None, with_etw=False):
    exe = Path(image["diagnostic_executable"])
    host = BASELINES[image["diagnostic_host_baseline"]]["host_sha256"]
    worker = image["diagnostic_worker_sha256"]
    media = Path(image["media"])
    etw = incident is None or with_etw
    trace = ordinary and incident != "control"
    startup = image.get("startup_readiness")
    if ordinary:
        build = image["diagnostic_build"]
        base, patch = (LATE_TRACE_BASE, LATE_TRACE_PATCH) if seconds == 60 else (ORDINARY_TRACE_BASE, ORDINARY_TRACE_PATCH)
        if (build["head_at_build"] != base or build["patch_sha256"] != digest(patch)
                or build["worker"]["sha256"] != worker):
            raise ValueError("The ordinary diagnostic requires the isolated trace build")
        if incident and build.get("incident_patch_sha256") != digest(INCIDENT_TRACE_PATCH):
            raise ValueError("The incident diagnostic requires the isolated incident-history build")
    def check_inputs():
        verify(exe, host, worker)
        if startup and digest(exe.parent / STARTUP_UI) != startup["browser_resource_sha256"]:
            raise ValueError("The prepared native preview resource changed")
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
               VLOGCRAFT_STALL_CAPTURE=str(results / "stall.private.jsonl"))
    providers = ["-p", DXG, KEYWORDS, "5"]
    if ordinary:
        if trace:
            env[ORDINARY_TRACE_KEY] = str(results / "ordinary.private.csv")
        provider_file = results / "providers.private.txt"
        providers_text = f'"{DXG}" {KEYWORDS} 5\n"{D3D11}" 0xffffffffffffffff 5\n'
        if seconds == 60:
            providers_text += '"Microsoft-Windows-DXGI" 0xffffffffffffffff 5\n'
        if etw:
            provider_file.write_text(providers_text, encoding="ascii")
        providers = ["-pf", str(provider_file)]
    else:
        env.update(VLOGCRAFT_EXPERIMENTAL_PICTURE_HANDOFF="1",
                   VLOGCRAFT_HANDOFF_TRACE_FILE=str(results / "slots.private.csv"))
    options = ["--seconds", str(seconds), "--width", "3840", "--rate", "60/1", "--cut", ".5",
               "--layers", "3", "--window-mode", "visible", "--trace", "--actual-display"]
    record = {"conditions": condition, "provider": DXG, "keywords": KEYWORDS, "host_sha256": host, "worker_sha256": worker,
              "media_sha256": PROTECTED_FIXTURE_SHA256, "options": options, "instrumented": True,
              "ordinary_shared_device": ordinary, "incident_mode": incident, "etw": etw}
    if incident:
        record["build"] = build
        record["package_sha256"] = image["packages"][image["diagnostic_host_baseline"]]["msi_sha256"]
        record["browser_resource_sha256"] = digest(exe.parent / STARTUP_UI)
        runtime = (exe.parent / WORKER).parent
        record["runtime_sha256"] = {p.name: digest(p) for p in sorted(runtime.glob("*.dll"))}
    try:
        if etw:
            record["start"] = collect("logman", "start", logger, *providers, "-bs", "256",
                                      "-nb", "32", "128", "-o", str(etl), "-f", "bin",
                                      "-max", "2048" if seconds == 60 else "768", "-ets")
            if record["start"]:
                raise RuntimeError("Unable to start private graphics collector; see collector log")
        try:
            if etw:
                record["rundown_before"] = collect("xperf", "-capturestate", logger, DXG + ":" + KEYWORDS)
            with (results / "supervisor.log").open("xb") as log:
                record["playback"] = subprocess.run(
                    [sys.executable, "benchmarks/run_qa.py", "--results", str(results / "supervisor"),
                     "--status", str(results / "status.json"), "--timeout", "140", "--", sys.executable,
                     "benchmarks/native_playback.py", str(exe), str(media), str(results / "playback"), *options],
                    cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT, timeout=180).returncode
            if etw:
                record["rundown_after"] = collect("xperf", "-capturestate", logger, DXG + ":" + KEYWORDS)
        finally:
            if etw:
                record["stop"] = collect("logman", "stop", logger, "-ets")
        check_inputs()
        if any(record.get(key) for key in ("rundown_before", "playback", "rundown_after", "stop")):
            raise RuntimeError("Incomplete diagnostic; see the retained collector and playback logs")
        if ordinary:
            playback = read(results / "playback/native-playback.json")
            last = playback["last"]
            if ([last["surface_width"], last["surface_height"]] != EDITOR_PREVIEW or last["picture_handoff"]
                    or not last["stall_recording"] or (results / "ordinary.private.csv").is_file() != trace):
                raise ValueError("The diagnostic surface, transport or trace mode differs from the requested configuration")
            record["surface_px"] = EDITOR_PREVIEW
            if incident:
                drained = playback.get("drained_last") or last
                power = playback.get("conditions", {}).get("samples", [])
                owned = read(results / "status.json").get("process_ownership", {})
                record["controls"] = {
                    "visible_foreground": playback["window_condition"]["condition_held"],
                    "ac_observed": bool(power) and all(row.get("ac_power") is True for row in power),
                    "exact_endpoints": (drained.get("completed_sequence_frame") == 3599 and playback["reached_end"]
                                        and playback["samples"] == 2_880_000 and playback["underruns"] == 0),
                    "zero_owned_survivors": owned.get("remaining_owned_processes") == 0,
                }
                if not all(record["controls"].values()):
                    raise ValueError("One or more incident workload controls failed")
    finally:
        save(results / "conditions.private.json", record)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image", type=Path, help="Prepared refill-image.private.json with the selected QPC trace worker")
    parser.add_argument("results", type=Path)
    parser.add_argument("--ordinary", action="store_true", help="Trace shared-device playback and D3D11 decoder calls")
    parser.add_argument("--seconds", type=int, choices=(12, 18, 60), default=12)
    parser.add_argument("--incident", choices=("record", "control"), help="Run the incident worker with or without its event buffer")
    parser.add_argument("--with-etw", action="store_true", help="Collect ETW during a follow-up incident diagnostic")
    args = parser.parse_args()
    if not args.ordinary and args.seconds != 12:
        parser.error("The handoff trace uses the original 12-second workload")
    if args.incident and not (args.ordinary and args.seconds == 60):
        parser.error("Incident diagnostics require --ordinary --seconds 60")
    if args.with_etw and not args.incident:
        parser.error("The older capture modes already use ETW")
    with serial():
        capture(read(args.image), args.results.resolve(), ordinary=args.ordinary, seconds=args.seconds,
                incident=args.incident, with_etw=args.with_etw)

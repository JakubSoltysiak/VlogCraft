"""Run a serial, fail-closed cross-phase smoke suite and retain private logs per stage."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time

import psutil

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from benchmarks.owned_process import ProcessScope
from tools.performance_record import fingerprint

PHASES = {
    "export": ["test_hdr10plus_master", "test_original_timeline_audio", "test_mixed_reference_quality", "test_segment_resume",
               "test_checkpoint_export","test_phase3a_checkpoint_job","test_export_still_hold",
               "test_original_project_plan", "test_export_child_lifetime", "test_phase3a_quality_context",
               "test_native_project_render.NativeReceiptTests", "test_phase3a_quality_join",
               "test_mixed_export.MixedExportTests.test_upright_audit_keeps_black_at_source_exhaustion",
               "test_mixed_export.MixedExportTests.test_parallel_audit_preserves_vfr_prefix_and_terminal_hold"],
    "playback": ["test_proxy_clock", "test_native_source_seek", "test_preview_dependencies", "test_native_transport",
                 "test_native_pcm_lock", "test_native_lifecycle", "test_phase3b_copy_timing",
                 "test_phase3b_broadcast_fences", "test_phase3b_ordinary_evidence", "test_phase3b_late_gap"],
    "recovery": ["test_export_jobs", "test_export_publication", "test_shutdown_ownership", "test_desktop_recovery", "test_preview_persistence",
                 "test_cache_recovery.CacheRecoveryTests.test_long_project_recovers_previous_valid_revision",
                 "test_preview_cache_faults", "test_export_scratch", "test_pcm_disconnect"],
}
if os.name == "nt":
    PHASES["recovery"].append("test_owned_export_process")

def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()

def suite(results, worker=None):
    results = results.resolve()
    results.mkdir(parents=True, exist_ok=False)
    env = dict(os.environ, PYTHONUTF8="1", VLOGCRAFT_OFFLINE_TEST="1")
    env["PYTHONPATH"] = os.pathsep.join(map(str, (ROOT / "tests/offline_guard", ROOT / "tests", ROOT)))
    report = {
        "commit": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
        "source_diff_sha256": hashlib.sha256(subprocess.check_output(
            ["git", "diff", "--binary", "HEAD"], cwd=ROOT)).hexdigest(),
        "application_fingerprint": fingerprint(), "python": sys.version.split()[0], "worker_sha256": sha(worker) if worker else None, "harness_sha256": sha(Path(__file__)), "stages": [],
    }
    # unittest normally reports success on skipped tests. The selected fixtures are mandatory.
    run_tests = ("import sys,unittest; s=unittest.defaultTestLoader.loadTestsFromNames(sys.argv[1:]); "
                 "r=unittest.TextTestRunner(verbosity=2).run(s); "
                 "sys.exit(not (r.wasSuccessful() and r.testsRun and not r.skipped))")
    stages = [(name, [sys.executable, "-c", run_tests, *modules]) for name, modules in PHASES.items()]
    if os.name == "nt":
        stages.append(("limited-commit-recovery", [sys.executable, "tests/windows_export_pressure.py"]))
    stages.append(("transport-and-ui", ["node", "--test", "tests/native_clock.test.js",
        "tests/native_audio_worklet.test.js", "tests/timeline_commands.test.js", "tests/recovery.test.js"]))
    if os.environ.get("VLOGCRAFT_PROJECT_TEST_WORKER"):
        report["export_worker_sha256"] = sha(Path(os.environ["VLOGCRAFT_PROJECT_TEST_WORKER"]))
        stages.append(("warp-export-device-loss", [sys.executable, "-c", run_tests,
                      "test_native_project_render.ProjectRenderTests.test_warp_fractional_export_and_injected_removal"]))
    if worker:
        stages.extend((name, [sys.executable, f"tests/{name}.py", str(worker.resolve()), str(results / name)])
                      for name in ("native_source_rewind", "native_source_timebase"))
    for name, command in stages:
        start = time.perf_counter()
        print(name, flush=True)
        with (results / (name + ".log")).open("wb") as stream, ProcessScope() as owner:
            child = owner.launch(command, cwd=ROOT, env=env, stdout=stream, stderr=subprocess.STDOUT)
            try:
                status = child.wait(timeout=180)
            except subprocess.TimeoutExpired:
                status = "timeout"
            members = owner.members()
            at_exit = []
            for pid in members:
                try:
                    at_exit.append(psutil.Process(pid).name())
                except psutil.NoSuchProcess:
                    at_exit.append("already exited")
            # Use the same natural child-exit window as the desktop session.
            drain = time.monotonic()
            while members and status != "timeout" and time.monotonic() - drain < 3:
                time.sleep(.025)
                members = owner.members()
            drain_ms = round((time.monotonic() - drain) * 1000, 3)
        cleanup = owner.report
        report["stages"].append(dict(name=name, exit=status, seconds=round(time.perf_counter()-start, 3),
                                     roles_at_command_exit=at_exit, drain_ms=drain_ms,
                                     children_at_cleanup=cleanup["job_members_at_cleanup"],
                                     survivors=cleanup["remaining_owned_processes"]))
        (results / "matrix.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        if status != 0 or cleanup["job_members_at_cleanup"] or cleanup["remaining_owned_processes"]:
            raise SystemExit(f"{name} exit {status}, {cleanup['job_members_at_cleanup']} processes at cleanup. See the stage log.")
    return report

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("results", type=Path)
    parser.add_argument("--worker", type=Path, help="Local D3D11 test worker with the matching DLLs on PATH")
    args = parser.parse_args()
    suite(args.results, args.worker)

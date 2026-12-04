"""Verify ordinary Windows editor startup and close with a disposable empty project."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import sys
from urllib.request import urlopen


ROOT = Path(__file__).resolve().parents[1]


def json_file(path):
    return json.loads(path.read_text(encoding="utf-8"))


def main(executable, results):
    results = results.resolve()
    results.mkdir(parents=True, exist_ok=False)
    os.environ["VLOGCRAFT_PREFERENCES_DIR"] = str(results / "preferences")
    os.environ["VLOGCRAFT_OFFLINE_TEST"] = "1"
    sys.path.insert(0, str(ROOT / "benchmarks"))
    from windows_session import session

    receipt = {}
    with executable.open("rb") as binary:
        receipt["launch_executable_sha256"] = hashlib.file_digest(binary, "sha256").hexdigest()

    try:
        with session(executable, results, offline=True) as (page, _, project, errors):
            page.wait_for_function(
                "async () => (await request('desktop/recovery')).phase === 'ready'", timeout=5000)
            live = page.evaluate("""async () => {
                const backend = await request('desktop/recovery');
                return {
                    editor_epoch: recoveryEpoch,
                    backend_epoch: backend.epoch,
                    backend_phase: backend.phase,
                    sent_sequence: recoverySequence,
                    acknowledged_sequence: recoveryAckSequence,
                    checkpoint_api: typeof window.pywebview?.api?.checkpoint === 'function',
                    media_assets: state.assets.length
                }
            }""")
            receipt.update(live)
            with urlopen(page.url.rstrip("/") + "/recovery.js", timeout=3) as script:
                receipt["served_recovery_js_sha256"] = hashlib.sha256(script.read()).hexdigest()
            journal_path = project.parent / (project.name + ".data") / "recovery-checkpoint.json"
            journal = json_file(journal_path)
            receipt.update(checkpoint_epoch=journal["epoch"], checkpoint_sequence=journal["sequence"],
                           frontend_error_count=len(errors), editor_launch_seconds=page._vlogcraft_launch_seconds)
            assert receipt["checkpoint_api"]
            assert receipt["sent_sequence"] == receipt["acknowledged_sequence"] > 0
            assert receipt["checkpoint_sequence"] == receipt["acknowledged_sequence"]
            assert receipt["backend_phase"] == "ready"
            assert receipt["backend_epoch"] == receipt["editor_epoch"] == receipt["checkpoint_epoch"]
            assert receipt["media_assets"] == 0 and not errors
    finally:
        lifecycle_path = results / "lifecycle.jsonl"
        lifecycle = [json.loads(line) for line in lifecycle_path.read_text(encoding="utf-8").splitlines()
                     ] if lifecycle_path.is_file() else []
        events = {name: next((row for row in lifecycle if row["event"] == name), {})
                  for name in ("controller_attached", "view_ready", "webview_disposed_before_exit", "host_close")}
        session_path = results / "session-lifecycle.json"
        observed = json_file(session_path) if session_path.is_file() else {}
        ownership_path = results / "process-ownership.json"
        ownership = json_file(ownership_path) if ownership_path.is_file() else {}
        receipt.update(
            controller_attached_seconds=events["controller_attached"].get("monotonic_seconds"),
            view_ready_seconds=events["view_ready"].get("monotonic_seconds"),
            webview_runtime=events["controller_attached"].get("runtime_version"),
            browser_released=events["webview_disposed_before_exit"].get("browser_released"),
            host_close_recorded=bool(events["host_close"]),
            host_exit_code=observed.get("final_returncode"),
            forced_members=ownership.get("job_members_at_cleanup"),
            surviving_owned_members=ownership.get("remaining_owned_processes"),
            startup_or_close_failure=observed.get("test_failure"),
        )
        (results / "startup-summary.json").write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(receipt), flush=True)

    assert receipt["view_ready_seconds"] is not None and receipt["controller_attached_seconds"] is not None
    assert receipt["browser_released"] and receipt["host_close_recorded"]
    assert receipt["host_exit_code"] == receipt["forced_members"] == receipt["surviving_owned_members"] == 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("executable", type=Path)
    parser.add_argument("results", type=Path)
    args = parser.parse_args()
    main(args.executable, args.results)

"""Race two real desktop start requests at a controlled plan-compilation barrier."""
import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import runpy
import sys
import time
from unittest.mock import patch

import psutil

ROOT = Path(__file__).resolve().parents[1]
DELAYED_WIDTH = 640


def desktop():
    sys.path.insert(0, str(ROOT))
    import native_plan
    barrier = Path(os.environ["VLOGCRAFT_QA_PLAN_BARRIER"])
    frozen = os.environ.get("VLOGCRAFT_QA_PREVIEW_CONTROLLER")
    if frozen:
        spec = importlib.util.spec_from_file_location("native_playback", frozen)
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
        # Both controller revisions resolve the same runtime beside the source host.
        module.__file__ = str(ROOT / "native_playback.py")
    compile_plan = native_plan.compile_plan

    def delayed_plan(state, width):
        if width == DELAYED_WIDTH:
            (barrier / "entered").touch()
            until = time.monotonic() + 40
            while not (barrier / "resume").exists():
                if time.monotonic() >= until:
                    raise TimeoutError("Controlled native start barrier timed out")
                time.sleep(.025)
        return compile_plan(state, width)

    with patch.object(native_plan, "compile_plan", delayed_plan):
        runpy.run_path(str(ROOT / "desktop.py"), run_name="__main__")


def check(media, worker, results, frozen=None):
    results = results.resolve()
    results.mkdir(parents=True, exist_ok=False)
    sys.path.insert(0, str(ROOT / "benchmarks"))
    from native_playback import SETUP
    from windows_session import session
    worker = worker.resolve(strict=True)
    env = {"VLOGCRAFT_QA_PLAN_BARRIER":str(results), "VLOGCRAFT_NATIVE_BINARY":str(worker),
           "VLOGCRAFT_QA_KEEP_VISIBLE":"1", "VLOGCRAFT_OFFLINE_TEST":"1"}
    if frozen:
        env["VLOGCRAFT_QA_PREVIEW_CONTROLLER"] = str(frozen.resolve(strict=True))
    receipt = {"controller_sha256":hashlib.sha256((frozen or ROOT / "native_playback.py").read_bytes()).hexdigest(),
               "worker_sha256":hashlib.sha256(worker.read_bytes()).hexdigest()}
    with patch.dict(os.environ, env), session(Path(sys.executable), results / "host", offline=True,
                                               entrypoint=Path(__file__).resolve()) as (page, host, _, errors):
        source = (media / "h264-4k60-0.mp4").resolve(strict=True)
        data = page.evaluate("p=>request('import','POST',{paths:[p],autoProxy:false})", str(source))
        assert not data["errors"]
        page.evaluate(SETUP, {"assets":data["assets"], "seconds":8, "cut":.5})
        page.evaluate("""width=>{
            window.delayedStart=request('native/start','POST',{rect:nativeRect(),width,microseconds:0})
                .then(r=>({accepted:true,generation:r.generation}),e=>({accepted:false,reason:e.message}));
        }""", DELAYED_WIDTH)
        deadline = time.monotonic() + 8
        while not (results / "entered").exists() and time.monotonic() < deadline:
            time.sleep(.025)
        assert (results / "entered").exists()
        try:
            page.select_option("#playbackEngine", "native")
            page.wait_for_function("nativeState.prepared && nativeState.metrics?.completed_frames>0 && nativeState.ack?.queued>=12000",
                                   timeout=30000)
            live = page.evaluate("nativeState.generation")
        finally:
            (results / "resume").touch()
        reply = page.evaluate("window.delayedStart")
        status = page.evaluate("request('native/status')")
        def worker_count():
            count = 0
            for child in psutil.Process(host.pid).children(recursive=True):
                try:
                    if Path(child.exe()) == worker:
                        count += 1
                except psutil.NoSuchProcess:
                    pass
            return count
        receipt.update(delayed_start_accepted=reply["accepted"], obsolete_preparation=reply.get("reason") == "Obsolete native preview preparation", front_end_generation=live,
                       backend_generation=status["generation"], workers_after_overlap=worker_count())
        if not reply["accepted"] and live == status["generation"]:
            page.evaluate("nativePlayPause()")
            page.wait_for_function("nativeState.metrics?.completed_sequence_frame>=30 && nativeState.ack?.samples>=24000", timeout=15000)
            receipt["replacement"] = page.evaluate("""()=>({frame:nativeState.metrics.completed_sequence_frame,
                picture_generation:nativeState.metrics.completed_generation, samples:nativeState.ack.samples,
                audio_generation:nativeState.ack.generation, underruns:nativeState.ack.underruns})""")
        page.evaluate("async()=>{stopPlayback();await nativeStop();}")
        receipt.update(workers_after_stop=worker_count(), frontend_errors=len(errors))
        # Preserve the overlap result even when the session rejects forced job cleanup.
        (results / "overlap.json").write_text(json.dumps(receipt, indent=2)+"\n", encoding="utf-8")
    receipt["cleanup"] = json.loads((results / "host/process-ownership.json").read_text())
    (results / "ownership.json").write_text(json.dumps(receipt, indent=2)+"\n", encoding="utf-8")
    print(json.dumps(receipt))
    assert receipt["obsolete_preparation"] and not reply["accepted"] and live == status["generation"] and receipt["workers_after_overlap"] == 1
    assert receipt["workers_after_stop"] == receipt["frontend_errors"] == receipt["cleanup"]["job_members_at_cleanup"] == 0
    assert receipt["cleanup"]["remaining_owned_processes"] == 0
    assert receipt["replacement"]["picture_generation"] == receipt["replacement"]["audio_generation"] == live
    assert receipt["replacement"]["underruns"] == 0


if __name__ == "__main__":
    if "--project" in sys.argv[1:]:
        desktop()
    else:
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("media", type=Path)
        parser.add_argument("worker", type=Path)
        parser.add_argument("results", type=Path)
        parser.add_argument("--frozen-controller", type=Path)
        args = parser.parse_args()
        check(args.media, args.worker, args.results, args.frozen_controller)

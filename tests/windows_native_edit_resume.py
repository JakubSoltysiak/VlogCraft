"""Check the real PCM and picture generations after a paused seek is superseded by an edit."""
import argparse
import json
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "benchmarks"))
from native_playback import SETUP
from windows_session import session

STATUS = """() => ({
    native: nativeSelected(), playing: isPlaying, generation: nativeState.generation,
    serial: nativeState.serial, activeSeek: nativeState.activeSeek, seeking: nativeState.seeking,
    frame: nativeState.metrics?.completed_sequence_frame, pictureGeneration: nativeState.metrics?.completed_generation,
    samples: nativeState.ack?.samples, audioGeneration: nativeState.ack?.generation,
    underruns: nativeState.ack?.underruns, queued: nativeState.ack?.queued
})"""


def check(executable, media, results, entrypoint=None):
    results = results.resolve()
    results.mkdir(parents=True, exist_ok=False)
    sources = [str((media / f"h264-4k60-{i}.mp4").resolve()) for i in range(3)]
    with session(executable, results / "host", offline=True, entrypoint=entrypoint) as (page, _, __, errors):
        data = page.evaluate("paths=>request('import','POST',{paths,autoProxy:false})", sources)
        assert not data["errors"]
        page.evaluate(SETUP, {"assets": data["assets"], "seconds": 125, "cut": .5})
        page.select_option("#playbackEngine", "native")
        page.wait_for_function("nativeState.prepared && nativeState.metrics?.completed_frames>0 && !nativeState.metrics.waiting")
        page.evaluate("nativePlayPause()")
        page.wait_for_function("nativeState.ack?.samples>=48000 && nativeState.metrics?.completed_sequence_frame>=55")
        before = page.evaluate(STATUS)
        page.evaluate("""async () => {
            stopPlayback(); seek(7);
            const clip = state.tracks.find(track => track.type === 'video').clips[1];
            selectedId=clip.id; renderInspector(); snapshot(); clip.opacity=.95;
            redraw(); save(); await flushSave();
            window.resumeFinished=false;
            void nativePlayPause().finally(()=>{window.resumeFinished=true;});
        }""")
        observations = []
        deadline = time.monotonic() + 40
        while time.monotonic() < deadline:
            state = page.evaluate(STATUS)
            observations.append(state)
            advanced = (state.get("samples") or 0) >= 24000 and (state.get("frame") or 0) >= 444
            if (state["native"] and state["playing"] and advanced) or not state["native"]:
                break
            page.wait_for_timeout(250)
        final = observations[-1]
        report = {"initial": before, "final": final, "observations": len(observations),
                  "superseded_seek_blocked_poll_samples": sum(bool(r["seeking"] and r.get("activeSeek") != r["serial"]) for r in observations),
                  "native_retained": final["native"], "browser_errors": len(errors)}
        (results / "resume.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf8")
        page.evaluate("stopPlayback()")
        assert final["native"] and final["playing"] and advanced, report
        assert final["pictureGeneration"] == final["audioGeneration"] == final["generation"] > before["generation"], report
        assert before["underruns"] == final["underruns"] == 0 and not errors, report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("executable", type=Path)
    parser.add_argument("media", type=Path)
    parser.add_argument("results", type=Path)
    parser.add_argument("--entrypoint", type=Path, help="Frozen source desktop used for the control")
    args = parser.parse_args()
    check(args.executable, args.media, args.results, args.entrypoint)

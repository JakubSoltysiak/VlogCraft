"""Audit retained loopback join seams and non-target audio after a seek at 48 kHz."""

import argparse
import json
from pathlib import Path
from statistics import median

from windows_audio_loopback_signal import MIN_CORRELATION, RATE, SILENCE, Recording, best_match, count_run, decode


SAMPLES_PER_MS = RATE // 1000
PROBE = 5 * SAMPLES_PER_MS


def audit_joins(recording, reference, events, comparison, frames):
    fps = events["route"]["fps"]
    anchor = round(comparison["intervals"]["steady_early"]["fixed_alignment_offset_ms"] * SAMPLES_PER_MS)
    rows = []
    for frame in frames:
        center = round(frame * RATE / fps) - anchor
        probes = []
        for relative_ms in range(-50, 65):
            at = center + relative_ms * SAMPLES_PER_MS
            guess = at + anchor
            radius = 60 * SAMPLES_PER_MS
            match, score = best_match(recording.samples[at:at + PROBE], reference, guess - radius, guess + radius)
            probes.append({"relative_ms": relative_ms, "correlation": round(score, 4),
                           "lag_ms": round((match - guess) / SAMPLES_PER_MS, 4) if score >= MIN_CORRELATION else None,
                           "silent": recording.level(at, SAMPLES_PER_MS) < SILENCE})
        before = [p["lag_ms"] for p in probes[:10] if p["lag_ms"] is not None]
        after = [p["lag_ms"] for p in probes[-10:] if p["lag_ms"] is not None]
        rows.append({"frame": frame, "sequence_lag_step_ms": round(median(after) - median(before), 4)
                     if before and after else None,
                     "longest_silent_run_ms": count_run(p["silent"] for p in probes),
                     "longest_unresolved_run_ms": count_run(p["lag_ms"] is None for p in probes),
                     "probes": probes})
    return rows


def audit_quiet(recording, events, name):
    observed = next(row for row in events["quiet"] if row["name"] == name)
    begin, end = observed["begin"], observed["end"]
    count = int((end - begin) // 10_000)
    def audible(ms):
        return recording.level(recording.sample(begin + ms * 10_000), SAMPLES_PER_MS) >= SILENCE
    after = [ms for ms in range(count) if audible(ms)]
    return {"capture_valid": recording.integrity(begin - 250_000, end)["valid"],
            "audible_ms_in_preceding_25": sum(audible(ms) for ms in range(-25, 0)),
            "last_audible_ms_after_return": max(after, default=None),
            "longest_audible_run_ms_after_100": count_run(audible(ms) for ms in range(100, count)),
            "observed_ms": count}


def audit_seek(recording, reference, events, name):
    event = next(e for e in events["commands"] if e["name"] == name)
    prior = round(event["previous"]["seconds"] * RATE)
    target = round(event["next"]["seconds"] * RATE)
    radius = RATE // 4
    rows = []
    for elapsed in range(250):
        at = recording.sample(event["qpc_after"] + elapsed * 10_000)
        if recording.level(at, SAMPLES_PER_MS) < SILENCE:
            continue
        signal = recording.samples[at:at + PROBE]
        position, prior_score = best_match(signal, reference, prior - radius, prior + radius)
        _, target_score = best_match(signal, reference, target - radius, target + radius)
        rows.append({"ms_after_command_return": elapsed, "prior_sequence_seconds": round(position / RATE, 5)
                     if prior_score >= MIN_CORRELATION else None,
                     "prior_correlation": round(prior_score, 3), "target_correlation": round(target_score, 3)})
    return rows


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("route", type=Path)
    parser.add_argument("reference", type=Path)
    parser.add_argument("--join", type=int, nargs="+")
    parser.add_argument("--seek")
    parser.add_argument("--quiet", nargs="+", help="Names of recorded quiet intervals to audit at 1 ms")
    args = parser.parse_args()
    events = json.loads((args.route / "events.json").read_text(encoding="utf-8"))
    recording = Recording(args.route, "difference", 1)
    reference = decode(args.reference, "difference", 1)
    result = {"sample_rate": RATE, "probe_ms": 5, "step_ms": 1, "minimum_correlation": MIN_CORRELATION}
    if args.join:
        offline = args.route / "comparison-difference-48k.json"
        source = offline if offline.exists() else args.route / "comparison.json"
        comparison = json.loads(source.read_text(encoding="utf-8"))
        if comparison.get("comparison") != "difference" or comparison.get("analysis_rate") != RATE:
            raise ValueError("Join audit requires a full-rate stereo-difference comparison")
        result["joins"] = audit_joins(recording, reference, events, comparison, args.join)
    if args.quiet:
        result["quiet"] = {name: audit_quiet(recording, events, name) for name in args.quiet}
    if args.seek:
        result["seek"] = audit_seek(recording, reference, events, args.seek)
    print(json.dumps(result, indent=2))

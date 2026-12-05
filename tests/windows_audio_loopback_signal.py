"""Compare digital captures to a continuous PCM reference without warping time."""

import csv
import io
from itertools import groupby
import json
from pathlib import Path
import wave

import numpy as np


RATE = 48000
STRIDE = 6
MATCH_RATE = RATE // STRIDE
QPC_HZ = 10_000_000
HOP = MATCH_RATE // 100
PROBE = 2 * HOP
SCAN = MATCH_RATE // 4
MIN_CORRELATION = 0.72
EVENT_MS = 20
PEAK_TIME_MS = 5
STALE_GRACE_MS = 100
SILENCE = 10 ** (-55 / 20)
TOLERANCES = {
    "resolution_ms": EVENT_MS,
    "probe_ms": 1000 * PROBE / MATCH_RATE,
    "hop_ms": 1000 * HOP / MATCH_RATE,
    "maximum_local_lag_search_ms": 1000 * SCAN / MATCH_RATE,
    "minimum_correlation": MIN_CORRELATION,
    "silence_rms_dbfs": -55,
    "maximum_capture_packet_time_error_ms": PEAK_TIME_MS,
    "post_command_buffer_grace_ms": STALE_GRACE_MS,
    "first_probe_position_tolerance_ms": 70,
    "maximum_unverified_end_tail_ms": 2 * EVENT_MS,
}


def decode(path, comparison="average", stride=STRIDE):
    with wave.open(str(path), "rb") as source:
        if (source.getframerate(), source.getnchannels(), source.getsampwidth()) != (RATE, 2, 2):
            raise ValueError(f"{path.name}: expected 48 kHz stereo s16le WAV")
        data = np.frombuffer(source.readframes(source.getnframes()), dtype="<i2")
    stereo = data.reshape(-1, 2).astype(np.float32)
    if comparison == "difference":
        mono = (stereo[:, 0] - stereo[:, 1]) / 65536
    else:
        mono = stereo.mean(axis=1) / 32768
    if stride == 1:
        return mono
    low_pass = np.hanning(17).astype(np.float32)
    low_pass /= low_pass.sum()
    return np.convolve(mono, low_pass, "same")[::stride]


def calibration_wave(seconds=7, *, stereo=False):
    """A continuous deterministic broadband signal with unique position information."""
    generator = np.random.default_rng(12871)
    window = np.hanning(13)
    left = np.convolve(generator.standard_normal(RATE * seconds), window / window.sum(), mode="same")
    right = (np.convolve(generator.standard_normal(RATE * seconds), window / window.sum(), mode="same")
             if stereo else left)
    channels = np.column_stack((left, right))
    channels *= .20 / np.max(np.abs(channels))
    data = np.rint(channels * 32767).astype("<i2")
    result = io.BytesIO()
    with wave.open(result, "wb") as target:
        target.setparams((2, 2, RATE, 0, "NONE", "not compressed"))
        target.writeframes(data.tobytes())
    return result.getvalue()


def rms(signal):
    return float(np.sqrt(np.mean(signal * signal))) if len(signal) else 0


def best_match(probe, reference, lo, hi):
    lo, hi = max(0, lo), min(len(reference) - len(probe), hi)
    if hi < lo or rms(probe) < SILENCE:
        return None, 0.0
    # The first difference emphasizes the fixture's seeded broadband position
    # markers over repeating musical notes.
    centered = np.diff(probe)
    centered -= np.mean(centered)
    total = np.dot(centered, centered)
    if total < 1e-10:
        return None, 0.0
    region = np.diff(reference[lo:hi + len(probe)])
    if len(region) * len(centered) < 1_000_000:
        cross = np.correlate(region, centered, "valid")
    else:
        fft_size = 1 << (len(region) + len(centered) - 2).bit_length()
        spectrum = np.fft.rfft(region, fft_size) * np.fft.rfft(centered[::-1], fft_size)
        cross = np.fft.irfft(spectrum, fft_size)[len(centered) - 1:len(region)]
    sums = np.cumsum(np.r_[0, region], dtype=np.float64)
    squares = np.cumsum(np.r_[0, region * region], dtype=np.float64)
    width = len(centered)
    power = squares[width:] - squares[:-width] - (sums[width:] - sums[:-width]) ** 2 / width
    score = cross / np.sqrt(np.maximum(power, 1e-10) * total)
    score[power < 1e-10] = 0
    match = int(np.argmax(score))
    return lo + match, float(score[match])


def count_run(values):
    longest = current = 0
    for selected in values:
        current = current + 1 if selected else 0
        longest = max(longest, current)
    return longest


class Recording:
    def __init__(self, path, comparison="average", stride=STRIDE):
        self.rate = RATE // stride
        self.hop = self.rate // 100
        self.samples = decode(path / "capture.wav", comparison, stride)
        self.average = decode(path / "capture.wav", stride=stride) if comparison == "difference" else None
        with (path / "packets.csv").open(newline="", encoding="utf-8") as source:
            self.packets = [{key: int(value) for key, value in row.items()} for row in csv.DictReader(source)]
        if not len(self.samples) or not self.packets:
            raise ValueError("Capture yielded no packets")
        self.offset = np.array([row["offset"] / stride for row in self.packets])
        self.clock = np.array([row["qpc_100ns"] for row in self.packets], dtype=np.float64)
        if np.any(np.diff(self.clock) <= 0):
            raise ValueError("Nonmonotonic WASAPI packet clock")
        self.offset_edges = np.r_[self.offset, len(self.samples)]
        self.clock_edges = np.r_[self.clock, self.clock[-1] + self.packets[-1]["frames"] * QPC_HZ / RATE]

    def sample(self, time):
        return round(float(np.interp(time, self.clock_edges, self.offset_edges)))

    def qpc(self, sample):
        return round(float(np.interp(sample, self.offset_edges, self.clock_edges)))

    def integrity(self, begin, end):
        rows = [row for row in self.packets if begin <= row["qpc_100ns"] <= end]
        if not rows:
            return {"valid": False, "reason": "No WASAPI packets in interval"}
        clipped = begin < self.clock_edges[0] - QPC_HZ * PEAK_TIME_MS / 1000 or end > self.clock_edges[-1]
        timestamp_errors = sum(bool(row["flags"] & 4) for row in rows)
        discontinuities = sum(bool(row["flags"] & 1) for row in rows)
        sample_packet_gaps = [(b["offset"] - a["offset"]) - a["frames"] for a, b in zip(rows, rows[1:])]
        device_packet_steps = [(b["device_position"] - a["device_position"]) - a["frames"]
                               for a, b in zip(rows, rows[1:])]
        delta_ms = [((b["qpc_100ns"] - a["qpc_100ns"]) / (QPC_HZ / 1000)) - (a["frames"] * 1000 / RATE)
                    for a, b in zip(rows, rows[1:])]
        maximum = max(map(abs, delta_ms), default=0)
        return {
            "valid": not (clipped or timestamp_errors or discontinuities or maximum > PEAK_TIME_MS
                          or any(sample_packet_gaps)),
            "clock_covers_interval": not clipped,
            "packet_count": len(rows),
            "silent_packets": sum(bool(row["flags"] & 2) for row in rows),
            "timestamp_error_flags": timestamp_errors,
            "discontinuity_flags": discontinuities,
            "maximum_packet_clock_error_ms": round(maximum, 3),
            "maximum_packet_delivery_delay_ms": round(max(
                (r["received_qpc_100ns"] - r["qpc_100ns"]) / (QPC_HZ / 1000) for r in rows), 3),
            "device_position_available": any(row["device_position"] for row in rows),
            "maximum_device_position_step_error_frames": max(map(abs, device_packet_steps), default=0)
                if any(row["device_position"] for row in rows) else None,
        }

    def audible_run(self, begin, end):
        first, last = self.sample(begin), self.sample(end)
        values = [self.level(i, self.hop) >= SILENCE for i in range(first, last - self.hop + 1, self.hop)]
        return 10 * count_run(values)

    def level(self, first, width):
        strong = rms(self.samples[first:first + width])
        if self.average is not None:
            strong = max(strong, rms(self.average[first:first + width]))
        return strong


def find_onset(recorded, reference, first, last, target, tolerance, hop):
    """Find three consecutive matches near the requested position before fixing the alignment."""
    found = []
    probe_size = 2 * hop
    for at in range(first, last - probe_size + 1, hop):
        projected = (target if not found else found[0][1] + at - found[0][0])
        radius = tolerance if not found else hop // 2
        position, score = best_match(recorded[at:at + probe_size], reference, projected - radius, projected + radius)
        if position is None or score < MIN_CORRELATION:
            found = []
            continue
        found.append((at, position, score))
        if len(found) == 3:
            return found[0]
    return None


def analyze(recording, reference, start, end, target_seconds, expected_end=None, *,
            calibration=False, reference_average=None):
    rate, hop = recording.rate, recording.hop
    probe_size, near, scan = 2 * hop, 4 * hop, rate // 4
    start_clock = start["qpc_before"]
    start_sample, end_sample = recording.sample(start_clock), recording.sample(end)
    target = round(target_seconds * rate)
    # Commands may target within one frame. A first match excludes partially silent probes.
    search_radius = round(rate * (.045 if calibration else .115))
    onset = find_onset(recording.samples, reference, start_sample, end_sample, target, search_radius, hop)
    if onset is None:
        return {"capture_integrity": recording.integrity(start_clock, end), "passed": False,
                "peak_within_interval": float(np.max(np.abs(recording.samples[start_sample:end_sample]), initial=0)),
                "reason": "Could not identify audio from the requested sequence position"}
    positive_audio, mapped, correlation = onset
    anchor = mapped - positive_audio
    # The first verified probe can begin just after onset. This back-projection is bounded to a single probe.
    onset_sample = max(positive_audio - probe_size, positive_audio + min(0, target - mapped))
    onset_clock = recording.qpc(onset_sample)
    seek_ms_lower = (onset_clock - start["qpc_after"]) / (QPC_HZ / 1000)
    seek_ms_upper = (onset_clock - start_clock) / (QPC_HZ / 1000)
    stale_ms = recording.audible_run(start["qpc_after"] + STALE_GRACE_MS * (QPC_HZ // 1000),
                                    recording.qpc(positive_audio - probe_size)) if not calibration else 0
    target_end = len(reference) if expected_end is None else round(expected_end * rate)
    records = []
    # End before a manual command may include buffered output but no new samples after that command.
    hint = 0
    last_match = positive_audio, mapped
    wide_search_after = positive_audio
    for at in range(positive_audio, end_sample - probe_size + 1, hop):
        predicted = at + anchor
        hinted = predicted + hint
        if hinted + probe_size > target_end:
            break
        probe = recording.samples[at:at + probe_size]
        canonical = reference[max(0, hinted):hinted + probe_size]
        strength, intended = recording.level(at, probe_size), rms(canonical)
        if reference_average is not None:
            intended = max(intended, rms(reference_average[max(0, hinted):hinted + probe_size]))
        if intended < SILENCE and strength < SILENCE:
            records.append((at, predicted, None, 0., "authored_silence"))
            continue
        if strength < SILENCE:
            records.append((at, predicted, None, 0., "dropout"))
            continue
        source, score = best_match(probe, reference, hinted - near, hinted + near)
        if score < MIN_CORRELATION:
            source, score = best_match(probe, reference, hinted - scan, hinted + scan)
        if score < MIN_CORRELATION and at >= wide_search_after and at + 3 * probe_size <= end_sample:
            # A large stall can move the requested signal outside the local search. Use
            # a larger unique marker to verify its sequence position after it returns.
            # The original alignment remains the only basis for wall-clock residuals.
            wide_search_after = at + rate // 5
            last_at, last_source = last_match
            minimum = max(target - search_radius, last_source - scan)
            maximum = min(target_end - 3 * probe_size, last_source + at - last_at + scan)
            broad, certainty = best_match(recording.samples[at:at + 3 * probe_size], reference, minimum, maximum)
            if broad is not None and certainty >= MIN_CORRELATION:
                source, score = best_match(probe, reference, broad - 4, broad + 4)
        quality = "match" if source is not None and score >= MIN_CORRELATION else "unresolved"
        if quality == "match":
            hint = source - predicted
            last_match = at, source
        records.append((at, predicted, source, score, quality))

    matches = [(at, source - predicted) for at, predicted, source, _, quality in records if quality == "match"]
    steps = [(b[0] - a[0], b[1] - a[1]) for a, b in zip(matches, matches[1:])]
    initial_lag = float(np.median([lag for _, lag in matches[:10]])) if matches else 0
    final_lag = float(np.median([lag for _, lag in matches[-10:]])) if matches else 0
    observed_seconds = (matches[-1][0] - matches[0][0]) / rate if len(matches) > 1 else 0
    dropout = 10 * count_run(item[-1] == "dropout" for item in records)
    unresolved = 10 * count_run(item[-1] in ("dropout", "unresolved") for item in records)
    authored = 10 * count_run(item[-1] == "authored_silence" for item in records)
    omitted = max([0, *(lag for _, lag in steps)]) * 1000 / rate
    repeated = max([0, *(-lag if elapsed == hop else -lag - elapsed for elapsed, lag in steps)]) * 1000 / rate
    loss = max((abs(lag) for _, lag in matches), default=0) * 1000 / rate
    continuous = max(dropout, unresolved, omitted, repeated, loss) < EVENT_MS
    net_shift_ms = (final_lag - initial_lag) * 1000 / rate
    incomplete_ms = max(0, (target_end - (matches[-1][0] + matches[-1][1] + anchor + probe_size))
                        * 1000 / rate) if matches and expected_end is not None else 0
    anomalies = []
    for kind, group in groupby(records, key=lambda row: row[-1]):
        if kind == "match":
            continue
        rows = list(group)
        if len(rows) * 10 >= EVENT_MS:
            anomalies.append({"kind": kind, "duration_ms": len(rows) * 10,
                              "clock_ms_from_command": round((recording.qpc(rows[0][0]) - start_clock)
                                                             / (QPC_HZ / 1000), 3),
                              "fixed_alignment_sequence_ms": rows[0][1] * 1000 / rate})
    # Includes the starting command and any wait when reconstructing whether capture itself was sound.
    integrity = recording.integrity(start_clock, end)
    result = {
        "capture_integrity": integrity, "fixed_alignment_offset_ms": anchor * 1000 / rate,
        "target_sequence_seconds": target_seconds, "first_verified_sequence_seconds": mapped / rate,
        "first_probe_correlation": round(correlation, 4), "matched_probes": len(matches),
        "total_probes": len(records), "matched_duration_seconds": round(observed_seconds, 4),
        "longest_dropout_ms_at_hop_resolution": dropout,
        "longest_unresolved_ms_at_hop_resolution": unresolved,
        "longest_authored_silence_ms_at_hop_resolution": authored,
        "anomalies": anomalies,
        "largest_measured_omission_ms": round(omitted, 3),
        "largest_measured_repetition_ms": round(repeated, 3),
        "max_fixed_alignment_residual_ms": round(loss, 3),
        "net_alignment_shift_ms": round(net_shift_ms, 3),
        "drift_ms": round(net_shift_ms, 3) if continuous else None,
        "drift_ppm": round(net_shift_ms / observed_seconds * 1000, 1) if continuous and observed_seconds else None,
        "unverified_end_tail_ms": round(incomplete_ms, 3) if expected_end is not None else None,
        "stale_audio_max_ms_after_grace": stale_ms,
        "restart_latency_ms_lower_bound": round(seek_ms_lower, 3),
        "restart_latency_ms_upper_bound": round(seek_ms_upper, 3),
        "command_bracket_ms": round((start["qpc_after"] - start_clock) / (QPC_HZ / 1000), 3),
        "start_position_error_ms": round((mapped - target) * 1000 / rate, 3),
        "passed": bool(integrity["valid"] and observed_seconds >= .5 and continuous and stale_ms < EVENT_MS
                       and abs(mapped - target) <= 7 * hop and incomplete_ms < 2 * EVENT_MS),
    }
    if matches:
        result["first_sequence_ms"] = round((matches[0][0] + matches[0][1] + anchor) * 1000 / rate, 3)
        result["last_sequence_ms"] = round((matches[-1][0] + matches[-1][1] + anchor + probe_size)
                                           * 1000 / rate, 3)
        result["first_verified_qpc_100ns"] = recording.qpc(matches[0][0])
        result["last_verified_qpc_100ns"] = recording.qpc(matches[-1][0] + probe_size)
    return result


def detector_checks(recording, reference, interval, baseline):
    """Verify how captured calibration PCM reveals known injected 20 and 30 ms faults."""
    rate = recording.rate
    at_first = round(-baseline["fixed_alignment_offset_ms"] * rate / 1000)
    inputs = {name: getattr(recording, name) for name in ("samples", "average")
              if getattr(recording, name) is not None}
    challenges = {}
    subgrid = []
    try:
        for width_ms in (20, 30):
            output = challenges[str(width_ms)] = []
            width = round(width_ms * rate / 1000)
            for phase_ms in (0, 3, 7):
                at = at_first + 2 * rate + round(phase_ms * rate / 1000)
                for fault in ("dropout", "omission", "repetition"):
                    for name, original in inputs.items():
                        modified = original.copy()
                        if fault == "dropout":
                            modified[at:at + width] = 0
                        elif fault == "omission":
                            modified[at:-width] = original[at + width:]
                        else:
                            modified[at:at + width] = original[at - width:at]
                            modified[at + width:] = original[at:-width]
                        setattr(recording, name, modified)
                    measured = analyze(recording, reference, interval["start"], interval["end"], 0,
                                       interval["expected_end"], calibration=True)
                    output.append({"fault": fault, "phase_ms": phase_ms, "detected": not measured["passed"]})
        if rate == RATE:
            for delay in (1, 3):
                for name, original in inputs.items():
                    setattr(recording, name, np.r_[np.zeros(delay, dtype=original.dtype), original[:-delay]])
                measured = analyze(recording, reference, interval["start"], interval["end"], 0,
                                   interval["expected_end"], calibration=True)
                anchored = measured.get("fixed_alignment_offset_ms")
                subgrid.append({"injected_delay_samples": delay, "passed": measured["passed"],
                                "measured_delay_samples": round((baseline["fixed_alignment_offset_ms"] - anchored)
                                                                * rate / 1000)
                                    if anchored is not None else None})
    finally:
        for name, original in inputs.items():
            setattr(recording, name, original)
    return challenges, subgrid


def inspect_route(path, reference_path, *, challenge_detector=False, comparison="average", full_rate=False):
    """Reanalyze retained private capture artifacts without launching the editor."""
    path = Path(path)
    metadata = json.loads((path / "events.json").read_text(encoding="utf-8"))
    stride = 1 if full_rate else STRIDE
    recording = Recording(path, comparison, stride)
    reference = decode(reference_path, comparison, stride)
    reference_average = decode(reference_path, stride=stride) if comparison == "difference" else None
    calibration = decode(path / "calibration.wav", comparison, stride)
    calibration_comparison = comparison
    if comparison == "difference" and rms(calibration) < SILENCE:
        # Older acquisitions carry the same calibration signal in both channels.
        calibration = decode(path / "calibration.wav", stride=stride)
        calibration_recording = Recording(path, stride=stride)
        calibration_comparison = "average"
    else:
        calibration_recording = recording
    rows = {}
    for interval in metadata["intervals"]:
        is_calibration = interval["name"] == "calibration"
        row = rows[interval["name"]] = analyze(calibration_recording if is_calibration else recording,
                                             calibration if is_calibration else reference,
                                             interval["start"], interval["end"], interval["target_seconds"],
                                             interval.get("expected_end"), calibration=is_calibration,
                                             reference_average=None if is_calibration else reference_average)
        observed = interval.get("editor_end_observed_qpc_100ns")
        if observed and "last_verified_qpc_100ns" in row:
            row["editor_end_observed_qpc_100ns"] = observed
            row["last_verified_audio_before_editor_end_ms"] = round(
                (observed - row["last_verified_qpc_100ns"]) / (QPC_HZ / 1000), 3)
    quiet = {}
    for interval in metadata["quiet"]:
        begin, end = interval["begin"] + STALE_GRACE_MS * (QPC_HZ // 1000), interval["end"]
        audible = recording.audible_run(begin, end)
        integrity = recording.integrity(begin, end)
        quiet[interval["name"]] = {"capture_integrity": integrity, "audible_ms_after_grace": audible,
                                   "passed": integrity["valid"] and audible < EVENT_MS}
    calibrated = rows.get("calibration", {}).get("passed", False)
    result = {"comparison": comparison, "calibration_comparison": calibration_comparison,
              "analysis_rate": recording.rate,
              "intervals": rows, "quiet": quiet, "capture_valid": calibrated,
              "passed": (calibrated and len(rows) > 1 and
                         all(row["passed"] for row in list(rows.values()) + list(quiet.values())))}
    if challenge_detector and calibrated:
        interval = next(item for item in metadata["intervals"] if item["name"] == "calibration")
        challenges, subgrid = detector_checks(calibration_recording, calibration, interval, rows["calibration"])
        result["detector_challenges"] = challenges
        result["subgrid_delay_controls"] = subgrid
    return result


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("route", type=Path)
    parser.add_argument("reference", type=Path)
    parser.add_argument("--challenge-detector", action="store_true")
    parser.add_argument("--comparison", choices=("average", "difference"), default="average")
    parser.add_argument("--full-rate", action="store_true", help="Compare at the original 48 kHz sample resolution")
    args = parser.parse_args()
    print(json.dumps(inspect_route(args.route, args.reference, challenge_detector=args.challenge_detector,
                                   comparison=args.comparison, full_rate=args.full_rate), indent=2))

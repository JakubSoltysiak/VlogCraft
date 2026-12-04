"""Summarize fenced picture copies and correlate their signal packets with a private ETL."""

import argparse
from collections import Counter, defaultdict
import csv
import json
from pathlib import Path
import re
import subprocess

from phase3b_gpu_events import etl_clock, payload, thread_id, trace_loss, trace_stats, traced_process
from phase3b_handoff_evidence import distribution


def read_slots(path):
    with path.open(encoding="utf-8", newline="") as file:
        header = dict(part.split("=") for part in file.readline().removeprefix("# ").strip().split(","))
        header = {key: int(value) for key, value in header.items()}
        rows = [{key: value if key == "event" else int(value) for key, value in row.items()}
                for row in csv.DictReader(file)]
    if (not rows or len(rows) != header["stored"] or header["dropped"]
            or any(row["index"] != i for i, row in enumerate(rows))
            or any(a["qpc"] > b["qpc"] for a, b in zip(rows, rows[1:]))):
        raise ValueError("Slot capture is incomplete or unordered")
    return header, rows


def provider_events(lines, providers):
    raw = re.compile(r"^#\s+\d+\s+#\s+(0x[0-9a-fA-F]+)\s+#")
    stamp = None
    for line in lines:
        match = raw.match(line)
        if match:
            stamp = int(match[1], 16)
            continue
        qpc, stamp = stamp, None
        provider, _, _ = line.partition("/")
        if qpc is None or provider not in providers:
            continue
        row = next(csv.reader([line], skipinitialspace=True))
        yield qpc, provider, row[0].removeprefix(provider + "/"), row


def dxg_events(lines):
    for qpc, _, event, row in provider_events(lines, {"Microsoft-Windows-DxgKrnl"}):
        yield qpc, event, row


def packet_events(lines, pid):
    signals = defaultdict(list)
    starts = defaultdict(list)
    stops = defaultdict(list)
    for qpc, event, row in dxg_events(lines):
        if event not in ("SignalSynchronizationObjectFromGpu/win:Info", "QueuePacket/win:Start", "QueuePacket/win:Stop"):
            continue
        fields = payload(row)
        if event == "QueuePacket/win:Stop":
            key = tuple(fields.get(name) for name in ("hContext", "SubmitSequence", "pQueuePacket"))
            if all(key):
                stops[key].append(qpc)
            continue
        if traced_process(row[2]) != pid:
            continue
        if event == "SignalSynchronizationObjectFromGpu/win:Info":
            if fields.get("ContextCount") != "1" or fields.get("ObjectCount") != "1":
                continue
            fields = [fields.get(name, "").strip("[]") for name in ("MonitoredFenceValue", "hContext", "ObjectArray")]
            if all(fields):
                value, context, obj = fields
                signals[thread_id(row[3]), thread_id(value)].append((qpc, context, obj))
        else:
            key = tuple(fields.get(name) for name in ("hContext", "SubmitSequence", "pQueuePacket"))
            if fields.get("ObjectCount") == "1":
                obj = fields.get("ObjectArray", "").strip("[]")
            else:
                obj = fields.get("hSyncObject")
            if all(key) and obj and "FenceValue" in fields:
                starts[key[0], obj, thread_id(fields["FenceValue"].strip("[]"))].append((qpc, key))
    return signals, starts, stops


def read_packets(etl, header, rows, parser=packet_events, *, include_rundown=False):
    stats = trace_stats(etl)
    loss = trace_loss(stats)
    if any(value != 0 for value in loss.values()) or not re.search(r"^Clock type\s*:\s*PerfCounter\s*$", stats, re.M):
        raise ValueError("ETL requires a performance-counter clock and zero reported loss")
    origin = etl_clock(stats, "Start")
    offset = (header["utc_100ns"] - origin) // 10
    begin = offset + rows[0]["us"] - 150000
    end = offset + rows[-1]["us"] + 150000
    if not 0 <= begin < end <= (etl_clock(stats, "End") - origin) // 10:
        raise ValueError("ETL header does not cover the application capture")
    command = ["xperf", "-i", etl, "-a", "dumper"]
    if not include_rundown:
        command.extend(["-range", str(begin), str(end)])
    command.extend(["-add_fieldnames", "-add_rawdata"])
    with subprocess.Popen(command, stdout=subprocess.PIPE, text=True, encoding="utf-8",
                          errors="replace", stderr=subprocess.DEVNULL) as proc:
        packets = parser(proc.stdout, header["pid"])
        if proc.wait():
            raise RuntimeError("xperf failed to decode the physical trace")
    return loss, packets


def matching_signal(events, signals, clock_hz):
    begin, end = (events[key] for key in ("signal_call_begin", "signal_call_return"))
    # The ETW provider timestamps can sit slightly outside the instrumented
    # call. Require one same-thread value and the specific context and object.
    margin = clock_hz // 5000
    point = end["value"]
    candidates = [(time, context, obj) for time, context, obj in signals[begin["thread"], point]
                  if begin["qpc"] - margin <= time <= end["qpc"] + margin]
    return candidates[0] if len(candidates) == 1 else None


def matching_packet(events, packets, clock_hz, binding):
    signals, starts, stops = packets
    signal = matching_signal(events, signals, clock_hz)
    if signal is None and binding is None:
        return None
    context, obj = signal[1:] if signal else binding
    point = events["copy_pending"]["value"]
    begin = events["signal_call_begin"]["qpc"] - clock_hz // 5000
    end = (events.get("copy_ready") or events["copy_ready_stale"])["qpc"]
    candidates = [(stamp, key) for stamp, key in starts[context, obj, point] if begin <= stamp <= end]
    if len(candidates) != 1:
        return None
    start, key = candidates[0]
    finish = stops[key]
    if len(finish) != 1 or finish[0] < start:
        return None
    return signal[0] if signal else None, start, finish[0]


def picture_key(event):
    return tuple(event[key] for key in ("ring", "picture", "texture", "slice", "pts"))


def incoming_selections(header, rows, cut_frames):
    serials = defaultdict(dict)
    selections = defaultdict(list)
    primes = set()
    identities = defaultdict(list)
    draws = defaultdict(set)
    clock_hz = header["qpc_hz"]
    for row in rows:
        event = row["event"]
        if row["serial"]:
            key = row["ring"], row["serial"]
            serials[key][event] = row
            if event == "reserve":
                identities[picture_key(row)].append(key)
        if event == "select" and row["picture"]:
            selections[row["generation"], row["sequence"], row["lane"]].append(row)
        elif event == "prime_rewind":
            primes.add((row["generation"], (row["sequence"] // cut_frames + 1) * cut_frames, row["lane"]))
        elif event == "draw":
            draws[row["generation"]].add(row["sequence"])
    boundary = {}
    for gen, frame, lane in primes:
        for selection in selections[gen, frame, lane]:
            when = selection["qpc"]
            matches = [key for key in identities[picture_key(selection)]
                       if ("copy_pending" in serials[key] and serials[key]["reserve"]["qpc"] <= when + clock_hz // 60
                           and serials[key]["recycle"]["qpc"] >= when)]
            if len(matches) == 1:
                boundary[matches[0]] = selection
                break
    return serials, primes, draws, boundary


def summarize(header, rows, packets, cut_frames):
    clock_hz = header["qpc_hz"]
    serials, primes, draws, boundary = incoming_selections(header, rows, cut_frames)
    observations = defaultdict(list)
    # A handoff ring creates one local fence. Once a same-thread API signal
    # proves its context and object, their distinct point also identifies
    # later submissions emitted by a runtime worker thread.
    bindings = defaultdict(set)
    if packets:
        for (ring, _), events in serials.items():
            if "signal_call_return" in events and events["signal_call_return"]["value"]:
                signal = matching_signal(events, packets[0], clock_hz)
                if signal:
                    bindings[ring].add(signal[1:])
    for key, events in serials.items():
        if "copy_pending" not in events:
            continue
        ready = events.get("copy_ready") or events.get("copy_ready_stale")
        if ready is None or "recycle" not in events:
            raise ValueError("Submitted slot lacks completion or retirement")
        timing_count = sum(name in events for name in ("copy_gpu_ns", "copy_gpu_unavailable"))
        if timing_count != 1:
            raise ValueError("Submitted slot lacks exactly one timestamp outcome")
        pending = events["copy_pending"]["qpc"]
        ms = lambda ticks: ticks * 1000 / clock_hz
        observation = {"submission_to_cpu_observation_ms": ms(ready["qpc"] - pending)}
        if "copy_gpu_ns" in events:
            observation["gpu_timestamp_span_ms"] = events["copy_gpu_ns"]["value"] / 1000000
        if packets and events["copy_pending"]["value"]:
            alternatives = bindings[key[0]]
            binding = next(iter(alternatives)) if len(alternatives) == 1 else None
            match = matching_packet(events, packets, clock_hz, binding)
            if match:
                signal, start, finish = match
                observation["signal_packet_lifetime_ms"] = ms(finish - start)
                observation["signal_packet_stop_to_cpu_observation_ms"] = ms(ready["qpc"] - finish)
                if signal is not None:
                    observation["signal_api_marker_to_etw_ms"] = ms(signal - events["signal_call_begin"]["qpc"])
        observations["acquired" if "acquire" in events else "discarded"].append(observation)
        if key in boundary:
            observations["incoming_rewind"].append({
                **observation,
                "submission_relative_to_exact_selection_ms": ms(pending - boundary[key]["qpc"]),
                "observation_relative_to_exact_selection_ms": ms(ready["qpc"] - boundary[key]["qpc"]),
            })
    return {
        "events": len(rows), "dropped_events": header["dropped"], "clock_hz": clock_hz,
        "event_counts": dict(Counter(row["event"] for row in rows)),
        "rings_with_unique_signal_binding": sum(len(values) == 1 for values in bindings.values()),
        "prime_lanes": len(primes), "matched_incoming_copies": len(boundary),
        "rewind_boundaries_without_draw": sum(frame not in draws[gen] for gen, frame in {(g, f) for g, f, _ in primes}),
        "copies": {cohort: {"copy_count": len(group), **{
            metric: distribution(row.get(metric) for row in group)
            for metric in sorted({name for row in group for name in row})}}
            for cohort, group in observations.items()},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("slots", type=Path)
    parser.add_argument("--etl", type=Path)
    parser.add_argument("--cut-frames", type=int, default=30)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.cut_frames < 1:
        parser.error("cut frames must be positive")
    header, rows = read_slots(args.slots)
    loss, packets = read_packets(args.etl, header, rows) if args.etl else (None, None)
    report = {"etl_loss": loss, **summarize(header, rows, packets, args.cut_frames)}
    with args.output.open("x", encoding="utf-8") as file:
        json.dump(report, file, indent=2, allow_nan=False)
        file.write("\n")


if __name__ == "__main__":
    main()

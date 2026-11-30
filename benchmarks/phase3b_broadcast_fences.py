"""Join incoming pictures to all observed packets of an explicit multi-context D3D11 signal."""
import argparse
from collections import defaultdict
import json
from pathlib import Path

from phase3b_copy_timing import dxg_events, incoming_selections, read_packets, read_slots
from phase3b_gpu_events import payload, thread_id, traced_process
from phase3b_stall_evidence import source_request


def array(fields, name, count):
    text = fields.get(name, "")
    if not text.startswith("[") or not text.endswith("]"):
        return ()
    values = tuple(item.strip() for item in text[1:-1].split(":"))
    return values if all(values) and len(values) == count else ()


class BroadcastIndex:
    def __init__(self):
        self.signals = defaultdict(list)
        self.starts = defaultdict(list)
        self.stops = defaultdict(list)
        self.contexts = defaultdict(set)
        self.adapters = defaultdict(set)
        self.nodes = defaultdict(set)
        self.queues = defaultdict(set)
        self.work = defaultdict(list)
        self.work_keys = set()
        self.dma = defaultdict(list)
        self.dma_stops = defaultdict(list)

    def consume(self, stamp, event, pid, tid, fields, worker):
        if event.startswith("Context/") and "NodeOrdinal" in fields:
            self.contexts[fields["hContext"]].add((fields["hDevice"], int(fields["NodeOrdinal"])))
        elif event.startswith("HwQueue/") and "ParentDxgHwQueue" in fields:
            self.queues[fields["ParentDxgHwQueue"]].add(fields["hContext"])
        elif event.startswith("Device/") and "pDxgAdapter" in fields:
            self.adapters[fields["hDevice"]].add(fields["pDxgAdapter"])
        elif event.startswith("NodeMetadata/"):
            name = fields.get("FriendlyName", "").strip(' \\"')
            known = {"Video Codec Engine", "3D", "Copy", "Compute", "Video Decode", "Video Processing"}
            self.nodes[fields["pDxgAdapter"], int(fields["NodeOrdinal"])].add(
                (fields["EngineType"], name if name in known else None))
        elif event == "SignalSynchronizationObjectFromGpu/win:Info" and pid == worker:
            count = int(fields["ContextCount"])
            contexts = array(fields, "hContext", count)
            objects = array(fields, "ObjectArray", 1)
            points = array(fields, "MonitoredFenceValue", 1)
            if (count > 1 and len(set(contexts)) == count and fields["ObjectCount"] == "1"
                    and objects and points and fields.get("Flags") == "0"):
                self.signals[tid, thread_id(points[0])].append((stamp, objects[0], count))
        elif event == "QueuePacket/win:Start" and pid == worker:
            key = (fields["hContext"], fields["SubmitSequence"], fields["pQueuePacket"])
            if fields.get("PacketType") == "0" and "ProgressFenceValue" in fields:
                self.work[key[0]].append((stamp, key))
                self.work_keys.add(key[:2])
                self.stops.setdefault(key, [])
            objects = array(fields, "ObjectArray", 1)
            points = array(fields, "FenceValue", 1)
            if fields.get("ObjectCount") == "1" and fields.get("Flags") == "0" and objects and points:
                self.starts[tid, objects[0], thread_id(points[0])].append((stamp, key))
                self.stops.setdefault(key, [])
        elif event == "DmaPacket/win:Start":
            work = fields["hQueuePacketContext"], fields["ulQueueSubmitSequence"]
            if work in self.work_keys:
                key = fields["hContext"], fields["uliSubmissionId"], work[1]
                self.dma[work].append((stamp, key))
                self.dma_stops.setdefault(key, [])
        elif event == "DmaPacket/win:Stop":
            key = fields["hContext"], fields["uliCompletionId"], fields["ulQueueSubmitSequence"]
            if key in self.dma_stops:
                self.dma_stops[key].append((stamp, fields.get("bPreempted")))
        elif event == "QueuePacket/win:Stop":
            key = (fields["hContext"], fields["SubmitSequence"], fields["pQueuePacket"])
            if key in self.stops:
                self.stops[key].append((stamp, fields.get("PacketType"), fields.get("bPreempted"), fields.get("bTimeouted")))

    def node(self, context):
        # Reused handles with conflicting metadata remain unattributed.
        aliases = self.queues.get(context, set())
        records = {record for key in aliases | {context} for record in self.contexts.get(key, ())}
        if len(records) != 1:
            return {}
        device, node = next(iter(records))
        adapters = self.adapters.get(device, ())
        types = self.nodes.get((next(iter(adapters)), node), ()) if len(adapters) == 1 else ()
        kind, name = next(iter(types)) if len(types) == 1 else (None, None)
        return {"node": node, "engine_type": kind, **({"engine_name": name} if name else {})}

    def predecessors(self, start, signal_key, relative):
        queued = []
        for enqueue, key in self.work.get(signal_key[0], ()):
            if enqueue > start or int(key[1]) >= int(signal_key[1]):
                continue
            stops = self.stops.get(key, ())
            if len(stops) == 1 and stops[0][0] > start and stops[0][1:] == ("0", "false", "false"):
                queued.append((enqueue, key, stops[0][0]))
        result = {"observed_outstanding_prior_work": len(queued)}
        if queued:
            enqueue, key, stop = max(queued, key=lambda row: row[2])
            result["last_retired_prior_work"] = {"submit_sequence": int(key[1]), "enqueued_ms": relative(enqueue),
                                                "retired_ms": relative(stop)}
            dma = self.dma.get(key[:2], ())
            if len(dma) == 1:
                dispatch, dma_key = dma[0]
                done = self.dma_stops[dma_key]
                if len(done) == 1 and done[0][1] == "false" and enqueue <= dispatch <= done[0][0] <= stop:
                    result["last_retired_prior_work"].update(dma_start_ms=relative(dispatch), dma_stop_ms=relative(done[0][0]))
        return result

    def match(self, events):
        begin, end, pending = (events[k] for k in ("signal_call_begin", "signal_call_return", "copy_pending"))
        tid, value = begin["thread"], end["value"]
        if not value or tid != end["thread"] or begin["value"] != value or pending["value"] != value:
            return None
        api = [(stamp, obj, count) for stamp, obj, count in self.signals.get((tid, value), ())
               if begin["qpc"] <= stamp <= end["qpc"]]
        if len(api) != 1:
            return None
        signal, obj, count = api[0]
        entries = self.starts.get((tid, obj, value), ())
        if (not entries or len(entries) > count or len({key[0] for _, key in entries}) != len(entries)
                or any(not begin["qpc"] <= stamp <= signal for stamp, _ in entries)):
            return None
        packets = []
        for start, key in entries:
            stops = self.stops[key]
            if len(stops) != 1:
                return None
            stop, kind, preempted, timed_out = stops[0]
            if stop < start or (kind, preempted, timed_out) != ("5", "false", "false"):
                return None
            packets.append((start, stop, key))
        return count, packets


def index_lines(lines, worker):
    index = BroadcastIndex()
    for stamp, event, row in dxg_events(lines):
        if event.startswith(("Context/", "Device/", "NodeMetadata/", "HwQueue/", "SignalSynchronizationObjectFromGpu/",
                             "QueuePacket/", "DmaPacket/win:Start", "DmaPacket/win:Stop")):
            index.consume(stamp, event, traced_process(row[2]), thread_id(row[3]), payload(row), worker)
    return index


def decoder_requests(header, watchdog):
    if header["qpc_hz"] != watchdog["qpc_frequency"] or watchdog["torn_samples"]:
        raise ValueError("Incompatible watchdog capture")
    hz = header["qpc_hz"]
    qpc_delta = (header["qpc_before"] - watchdog["qpc_anchor"]) * 10_000_000 / hz
    if abs(qpc_delta - (header["utc_100ns"] - watchdog["start_filetime_100ns"])) > 20_000:
        raise ValueError("Watchdog and picture capture clocks disagree")
    requests = defaultdict(dict)
    for incident in watchdog["incidents"]:
        for raw in incident["requests"]:
            request = source_request(raw)
            if not request or not request["playing"]:
                continue
            for layer in request["layers"]:
                if not layer["selected"] or not layer.get("interval_covers_target"):
                    continue
                key = (request["generation"], request["frame"], layer["lane"]-1, layer["floor_pts"])
                stamp = watchdog["qpc_anchor"] + layer["inspected_us"] * hz / 1e6
                evidence = {k: layer[k] for k in ("stream_tick", "floor_pts", "successor_pts", "stream_timebase_num",
                                                   "stream_timebase_den", "decoded_pictures", "decode_epoch", "reason")}
                entry = stamp, evidence
                old = requests[key].setdefault(request["sequence"], entry)
                if old != entry:
                    raise ValueError("Conflicting repeated watchdog request")
    return requests


def report(header, rows, index, cut_frames, watchdog=None):
    serials, primes, draws, boundary = incoming_selections(header, rows, cut_frames)
    requests = decoder_requests(header, watchdog) if watchdog else {}
    pictures = []
    for key, selection in sorted(boundary.items(), key=lambda entry: (entry[1]["generation"], entry[1]["sequence"], entry[1]["lane"])):
        events = serials[key]
        seq, gen = selection["sequence"], selection["generation"]
        def relative(qpc):
            return round((qpc - selection["qpc"]) * 1000 / header["qpc_hz"], 4)
        picture = {"generation": gen, "sequence": seq, "lane": selection["lane"], "source_pts": selection["pts"],
                   "ring": key[0], "serial": key[1], "point": events["copy_pending"]["value"],
                   "draw_at_cut": seq in draws[gen], "acquired": "acquire" in events,
                   "first_later_draw_sequence": min((f for f in draws[gen] if f > seq), default=None),
                   "gpu_copy_ms": events["copy_gpu_ns"]["value"] / 1e6 if "copy_gpu_ns" in events else None,
                   "ms_relative_to_selection": {name: relative(events[name]["qpc"]) for name in
                       ("reserve", "copy_call_begin", "copy_issued", "graphics_query_issued", "graphics_query_busy",
                        "graphics_query_observed", "signal_call_begin", "signal_call_return",
                        "copy_pending", "copy_ready", "copy_ready_stale", "acquire", "recycle") if name in events}}
        source = requests.get((gen, seq, selection["lane"], selection["pts"]), {})
        matches = [(number, evidence) for number, (stamp, evidence) in source.items()
                   if abs(stamp - selection["qpc"]) <= header["qpc_hz"] / 500]
        if len(matches) == 1:
            number, evidence = matches[0]
            picture["decoder_request"] = {"sequence": number, **evidence}
        matched = index.match(events)
        if matched:
            count, packets = matched
            picture["api_context_count"] = count
            picture["signal_packets"] = [{"submit_sequence": int(identity[1]), **index.node(identity[0]),
                                        **index.predecessors(start, identity, relative),
                                        "enqueued_ms": relative(start), "retired_ms": relative(stop)}
                                       for start, stop, identity in packets]
        pictures.append(picture)
    return {"prime_lanes": len(primes), "selected_pictures": len(pictures),
            "pictures_with_scheduler_packets": sum("signal_packets" in p for p in pictures), "pictures": pictures}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("slots", type=Path)
    parser.add_argument("etl", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cut-frames", type=int, default=30)
    parser.add_argument("--watchdog", type=Path, help="Paired stall capture containing per-layer source requests")
    args = parser.parse_args()
    if args.cut_frames <= 0:
        parser.error("cut frames must be positive")
    header, rows = read_slots(args.slots)
    loss, index = read_packets(args.etl, header, rows, index_lines, include_rundown=True)
    watchdog = json.loads(args.watchdog.read_text("utf-8")) if args.watchdog else None
    result = {"etl_loss": loss, "slot_events": len(rows), **report(header, rows, index, args.cut_frames, watchdog)}
    with args.output.open("x", encoding="utf-8") as file:
        json.dump(result, file, indent=2, allow_nan=False)
        file.write("\n")


if __name__ == "__main__":
    main()

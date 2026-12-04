"""Join the ordinary shared-device worker's exact cut pictures to a private ETL."""

import argparse
from collections import defaultdict
import json
from pathlib import Path

from phase3b_broadcast_fences import BroadcastIndex
from phase3b_broadcast_capture import D3D11, DXG
from phase3b_copy_timing import provider_events, read_packets, read_slots
from phase3b_gpu_events import payload, thread_id, traced_process
from phase3b_stall_evidence import NO_PTS, PICTURE_REASONS

DECODE_CALLS = {"DecoderBeginFrame", "DecoderEndFrame", "GetDecoderBuffer", "ReleaseDecoderBuffer", "SubmitDecoderBuffers"}
VIDEO_ENGINES = {"Video Codec Engine", "Video Decode"}
VIDEO_ENGINE_TYPES = {"0x00000002", "0x00000009"}
GRAPHICS_ENGINE_TYPES = {"0x00000001", "0x00000006"}


class SchedulerIndex(BroadcastIndex):
    def __init__(self):
        super().__init__()
        self.pending_calls = defaultdict(list)
        self.calls = defaultdict(list)
        self.work_by_thread = defaultdict(list)

    def video_call(self, stamp, event, tid, fields):
        api, _, operation = event.removeprefix("ID3D11VideoContext_").partition("/win:")
        if api not in DECODE_CALLS:
            return
        key = tid, api
        if operation == "Start":
            self.pending_calls[key].append((stamp, fields.get("Type")))
        elif operation == "Stop" and self.pending_calls[key]:
            start, kind = self.pending_calls[key].pop()
            self.calls[tid].append((api, start, stamp, kind))

    def work_packets(self, tid, begin, end, relative, *, video, include_qpc=False):
        result = []
        for enqueue, key in self.work_by_thread[tid]:
            if not begin <= enqueue <= end:
                continue
            node = self.node(key[0])
            kind = node.get("engine_type")
            if video and kind not in VIDEO_ENGINE_TYPES and node.get("engine_name") not in VIDEO_ENGINES:
                continue
            if not video and kind not in GRAPHICS_ENGINE_TYPES:
                continue
            packet = {"submit_sequence": int(key[1]), **node, "enqueued_ms": relative(enqueue)}
            if include_qpc:
                packet["enqueue_qpc"] = enqueue
            stop = only(self.stops[key])
            if stop and stop[0] >= enqueue and stop[1:] == ("0", "false", "false"):
                packet.update(retired_ms=relative(stop[0]), residence_ms=round(relative(stop[0]) - relative(enqueue), 4))
                if include_qpc:
                    packet["retire_qpc"] = stop[0]
                dma = only(self.dma.get(key[:2], ()))
                if dma:
                    dispatch, dma_key = dma
                    done = only(self.dma_stops[dma_key])
                    if done and done[1] == "false" and enqueue <= dispatch <= done[0] <= stop[0]:
                        packet.update(dma_start_ms=relative(dispatch), dma_stop_ms=relative(done[0]),
                                      dma_span_ms=round(relative(done[0]) - relative(dispatch), 4))
            result.append(packet)
        return result


def index_lines(lines, worker):
    index = SchedulerIndex()
    for stamp, provider, event, row in provider_events(lines, {DXG, D3D11}):
        pid, tid = traced_process(row[2]), thread_id(row[3].strip())
        fields = payload(row)
        if provider == D3D11:
            if pid == worker and event.startswith("ID3D11VideoContext_"):
                index.video_call(stamp, event, tid, fields)
            continue
        index.consume(stamp, event, pid, tid, fields, worker)
        if event == "QueuePacket/win:Start" and pid == worker and fields.get("PacketType") == "0" and "ProgressFenceValue" in fields:
            key = fields["hContext"], fields["SubmitSequence"], fields["pQueuePacket"]
            index.work_by_thread[tid].append((stamp, key))
    return index


def only(items):
    items = list(items)
    return items[0] if len(items) == 1 else None


def surface(row):
    return row["texture"], row["slice"]


def picture_timing(events, index, key, pts, relative):
    timeline = events[key]
    output = only(row for row in timeline["decode_output"] if row["pts"] == pts)
    visible = only(row for row in timeline["decode_visible"] if row["pts"] == pts)
    begin = only(row for row in timeline["packet_begin"] if row["pts"] == pts)
    end = only(row for row in timeline["packet_return"] if row["pts"] == pts)
    result = {"pts": pts, "cpu_ms": {name: relative(row["qpc"]) for name, row in (
        ("packet_begin", begin), ("packet_return", end), ("decoder_output", output), ("queue_visible", visible)) if row}}
    if not begin or not end or begin["thread"] != end["thread"] or begin["index"] >= end["index"]:
        return result
    tid = begin["thread"]
    allocated = only(row for row in timeline["decode_surface"]
                     if row["thread"] == tid and begin["index"] < row["index"] < end["index"])
    if (not allocated or not allocated["texture"] or allocated["pts"] not in (NO_PTS, pts)
            or output and surface(output) != surface(allocated) or visible and surface(visible) != surface(allocated)):
        return result
    result["cpu_ms"]["surface_allocated"] = relative(allocated["qpc"])
    if index is None:
        return result
    calls = [(name, start, stop, kind) for name, start, stop, kind in index.calls[tid]
             if allocated["qpc"] <= start <= stop <= end["qpc"]]
    frame_begin = only((start, stop) for name, start, stop, _ in calls if name == "DecoderBeginFrame")
    submitted = only((start, stop) for name, start, stop, _ in calls if name == "DecoderEndFrame")
    if not frame_begin or not submitted or frame_begin[1] > submitted[0]:
        return result
    result["video_calls"] = [{"api": name, "begin_ms": relative(start), "return_ms": relative(stop),
                              **({"buffer_type": thread_id(kind)} if kind is not None else {})}
                             for name, start, stop, kind in sorted(calls, key=lambda row: row[1])]
    result["same_thread_video_packets_in_decoder_end_frame"] = index.work_packets(tid, *submitted, relative, video=True)
    result["same_thread_video_packets_in_packet_call"] = index.work_packets(tid, begin["qpc"], end["qpc"], relative, video=True)
    return result


def draw_timing(rows, index, group, present_stats, relative):
    by_name = {row["event"]: row for row in rows if row["event"] != "compositor_picture"}
    result = {"serial": group, "frame": by_name["draw_begin"]["frame"], "cpu_ms": {
        name: relative(row["qpc"]) for name, row in by_name.items() if name != "composition_gpu"}}
    composition = by_name.get("composition_gpu")
    if composition:
        result["composition_gpu_ms"] = composition["detail"] / 1e6
    begin, end = by_name.get("draw_acquired"), by_name.get("flush_return")
    if index is not None and begin and end:
        result["same_thread_graphics_packets_in_composition"] = index.work_packets(
            begin["thread"], begin["qpc"], end["qpc"], relative, video=False)
    present = by_name.get("present_return")
    if present and present["extra"] == 0:
        result["dxgi_present_id"] = present["detail"]
        observed = only(present_stats[present["detail"]])
        if observed:
            result["display"] = {"statistics_observed_ms": relative(observed["qpc"]),
                                 "refreshes_before_sync_sample": observed["extra"] - observed["detail"],
                                 "sync_sample_ms": relative(observed["pts"])}
    return result


def renderer_spans(events, draws, renderer, qpc):
    waiting = only(row for row in events["device_span"]
                   if row["thread"] == renderer and row["value"] <= qpc < row["detail"])
    if waiting:
        holders = [row for row in events["device_span"] if row["thread"] != renderer and row["detail"] <= qpc < row["qpc"]]
        return "waiting_for_shared_device", waiting, holders
    for rows in draws.values():
        begin = next((row for row in rows if row["event"] == "present_begin"), None)
        end = next((row for row in rows if row["event"] == "present_return"), None)
        if begin and end and begin["qpc"] <= qpc < end["qpc"]:
            return "inside_present", begin, [end]
    return None, None, []


def report(header, rows, index, *, cut_frames=30, frames=720, expected_pts=(0, 256)):
    events = defaultdict(list)
    decoded = defaultdict(lambda: defaultdict(list))
    selections = defaultdict(list)
    draws = defaultdict(list)
    present_stats = defaultdict(list)
    for row in rows:
        name = row["event"]
        events[name].append(row)
        if name.startswith(("packet_", "decode_", "seek_")):
            decoded[row["decoder"], row["epoch"]][name].append(row)
        elif name.startswith("selection_") or name.startswith("source_select") or name == "prime_rewind":
            selections[row["generation"], row["frame"]].append(row)
        elif name == "present_displayed":
            present_stats[row["value"]].append(row)
        elif name.startswith(("draw_", "compositor_", "flush_", "query_", "present_", "composition_gpu")):
            draws[row["value"]].append(row)
    requests = events["request"]
    generations = {row["generation"] for row in requests}
    if len(generations) != 1 or cut_frames <= 0 or frames <= cut_frames * 3:
        raise ValueError("The protected short fixture must have one playing generation and repeated backwards cuts")
    gen = next(iter(generations))
    renderer = {row["thread"] for row in requests}
    if len(renderer) != 1:
        raise ValueError("The ordinary playback requests have more than one renderer thread")
    renderer = renderer.pop()
    frequency = header["qpc_hz"]
    cuts = []
    for cut in range(3 * cut_frames, frames, 3 * cut_frames):
        exact = [row for row in requests if row["frame"] == cut]
        anchor = exact[0] if exact else min(requests, key=lambda row: abs(row["frame"] - cut))
        cut_begin_us = (cut * 1000000 + 59) // 60
        cut_end_us = ((cut + 1) * 1000000 + 59) // 60
        anchor_qpc = anchor["qpc"] + (cut_begin_us - anchor["value"]) * frequency / 1e6
        relative = lambda qpc: round((qpc - anchor_qpc) * 1000 / frequency, 4)
        deadline = anchor_qpc + (cut_end_us - cut_begin_us) * frequency / 1e6
        entry = {"frame": cut, "deadline_ms": relative(deadline), "deadline_anchor_frame": anchor["frame"],
                 "request_ms": [relative(row["qpc"]) for row in exact], "layers": []}
        cut_rows = selections[gen, cut]
        after = [row for advance in range(cut, cut + cut_frames) for row in selections[gen, advance]]
        for source in sorted({row["source"] for row in events["producer_open"]}):
            attempts = [row for row in cut_rows if row["source"] == source and row["event"] == "source_selection"]
            context = next((row for row in after if row["source"] == source
                            and row["event"] in ("prime_rewind", "source_selection")), None)
            if not context:
                continue
            key = context["decoder"], context["epoch"]
            opened = only(row for row in events["producer_open"] if row["decoder"] == key[0])
            layer = {"source": source, "decoder": key[0], "decode_epoch": key[1],
                     "decoder_timebase": [opened["value"], opened["detail"]] if opened else None,
                     "selection_attempts": [{"ms": relative(row["qpc"]), "target": row["value"],
                                              "floor": None if row["pts"] == NO_PTS else row["pts"],
                                              "successor": None if row["detail"] == NO_PTS else row["detail"],
                                              "reason": PICTURE_REASONS[row["extra"]]} for row in attempts],
                     "first_required_floor_and_successor": [picture_timing(decoded, index, key, pts, relative)
                                                            for pts in expected_pts]}
            layer["seek_ms"] = {name: relative(row["qpc"]) for name in ("seek_begin", "seek_return")
                                if (row := only(decoded[key][name]))}
            for name in ("prime_rewind", "source_selected"):
                raw = next((row for row in cut_rows if row["source"] == source and row["event"] == name), None)
                if raw:
                    layer[name] = {"ms": relative(raw["qpc"]), "pts": raw["pts"]}
                    if name == "source_selected":
                        acquired = [row for row in events["compositor_picture"] if raw["texture"] and row["frame"] == cut and row["generation"] == gen
                                    and surface(row) == surface(raw) and row["pts"] == raw["pts"]]
                        layer["compositor_acquisition_ms"] = [relative(row["qpc"]) for row in acquired]
                        cached = [row for row in events["decode_visible"] if raw["texture"] and row["decoder"] == raw["decoder"]
                                  and surface(row) == surface(raw) and row["pts"] == raw["pts"] and row["qpc"] <= raw["qpc"]]
                        if cached:
                            visible = max(cached, key=lambda row: row["index"])
                            layer["source_selected"].update(visible_decode_epoch=visible["epoch"], visible_ms=relative(visible["qpc"]))
                            if visible["epoch"] != key[1]:
                                layer["cached_selection_original_decode"] = picture_timing(
                                    decoded, index, (key[0], visible["epoch"]), raw["pts"], relative)
            entry["layers"].append(layer)
        active_draws = sorted((row for row in events["draw_begin"] if row["generation"] == gen and row["frame"] >= cut),
                              key=lambda row: row["qpc"])
        if active_draws:
            first = active_draws[0]
            entry["first_submission_at_or_after_cut"] = draw_timing(draws[first["value"]], index, first["value"], present_stats, relative)
        ready = [row for row in cut_rows if row["event"] == "selection_end" and row["qpc"] <= deadline]
        entry["source_ready_before_deadline"] = any(row["value"] for row in ready) if ready else None
        entry["slot_available_with_ready_sources_before_deadline"] = any(row["value"] and row["detail"] for row in ready) if ready else None
        phase, begin, peers = renderer_spans(events, draws, renderer, deadline)
        if phase == "waiting_for_shared_device":
            entry["renderer_at_deadline"] = {"phase": phase, "wait_begin_ms": relative(begin["value"]),
                "acquired_ms": relative(begin["detail"]), "decoder_holders": [
                    {"source": row["source"], "acquired_ms": relative(row["detail"]), "released_ms": relative(row["qpc"])}
                    for row in peers if row["source"] >= 0]}
        elif phase == "inside_present":
            entry["renderer_at_deadline"] = {"phase": phase, "frame": begin["frame"],
                 "begin_ms": relative(begin["qpc"]), "return_ms": relative(peers[0]["qpc"])}
        cuts.append(entry)
    return {"qpc_hz": frequency, "trace_events": len(rows), "playing_generation": gen, "cuts": cuts}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trace", type=Path)
    parser.add_argument("etl", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--frames", type=int, choices=(720, 1080), default=720)
    args = parser.parse_args()
    header, rows = read_slots(args.trace)
    loss, index = read_packets(args.etl, header, rows, index_lines, include_rundown=True)
    with args.output.open("x", encoding="utf-8") as file:
        json.dump({"etl_loss": loss, **report(header, rows, index, frames=args.frames)}, file, indent=2, allow_nan=False)
        file.write("\n")


if __name__ == "__main__":
    main()

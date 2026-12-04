"""Reduce bounded playback history without joining ambiguous hardware observations."""

from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
import json

from phase3b_stall_campaign import EDITOR_PREVIEW, attempt_json
from phase3b_stall_evidence import NO_PTS, PICTURE_REASONS


PRODUCER_ROLES = ('floor', 'successor_queue', 'warm_cache', 'outgoing_tail')
GUARD_STAGES = ('refill_admission', 'seek_return', 'decode_commit', 'source_selection')
REFILL_RELEASE = {2: 'renderer_release', 3: 'reset', 4: 'cancel', 5: 'eof', 6: 'expiry', 7: 'failure'}
REFILL_WAITS = {1: 'timed_hold', 2: 'eof', 3: 'queue_full', 4: 'untimed_hold'}
UNAVAILABLE = {'opening', 'missing_floor', 'missing_successor', 'replaced'}
PACKET_SEND_KEYS = ('source', 'decoder', 'epoch', 'request_generation', 'pts', 'value', 'detail', 'extra')


def observer_cost(header):
    if header.get('incident_schema') != 1:
        return None
    samples = header['cost_samples']
    scale = 1e6 / header['qpc_hz']
    return dict(capacity=header['capacity'], buffer_bytes=header['buffer_bytes'],
                overwritten=header['overwritten'], dropped=header['dropped'],
                append_sample_count=samples,
                mean_sampled_append_us=round(scale * header['cost_ticks'] / samples, 3) if samples else None,
                max_sampled_append_us=round(scale * header['max_cost_ticks'], 3) if samples else None)


def incident_controls(directory, playback):
    last = playback.get('last', {})
    drained = playback.get('drained_last') or last
    alignment = playback.get('physical_alignment') or {}
    power = playback.get('conditions', {}).get('samples', [])
    supervisor = attempt_json(directory / 'supervisor/supervisor.json')
    owners = (supervisor.get('process_ownership', {}), attempt_json(directory / 'playback/process-ownership.json'))
    return {
        'visible_foreground': playback.get('window_condition', {}).get('condition_held') is True,
        'ac_observed': bool(power) and all(row.get('ac_power') is True for row in power),
        'exact_surface': (alignment.get('actual_client_pixels', [])[2:] == EDITOR_PREVIEW
                          and [last.get('surface_width'), last.get('surface_height')] == EDITOR_PREVIEW),
        'shared_device_watchdog': last.get('picture_handoff') is False and last.get('stall_recording') is True,
        'exact_endpoints': (drained.get('completed_sequence_frame') == 3599 and playback.get('reached_end') is True
                            and playback.get('samples') == playback.get('expected_samples') == 2_880_000
                            and playback.get('underruns') == 0),
        'zero_owned_survivors': supervisor.get('exit_code') == 0 and all(
            owner.get('Windows_job') is True and owner.get('remaining_owned_processes') == 0
            and owner.get('unrelated_processes_targeted') == 0 for owner in owners),
    }


def observer_comparison(recorded, control):
    keys = ('conditions', 'host_sha256', 'worker_sha256', 'runtime_sha256', 'package_sha256',
            'browser_resource_sha256', 'media_sha256', 'options', 'surface_px', 'etw')
    metrics = {}
    receipts, controls = [], {}
    for mode, directory in (('record', recorded), ('control', control)):
        receipt = json.loads((directory / 'conditions.private.json').read_text(encoding='utf-8'))
        playback = json.loads((directory / 'playback/native-playback.json').read_text(encoding='utf-8'))
        controls[mode] = incident_controls(directory, playback)
        if receipt.get('incident_mode') != mode or receipt.get('playback') != 0 or not all(controls[mode].values()):
            raise ValueError(f'The {mode} observer arm lacks independently verified workload controls: {controls[mode]}')
        last, start = playback['last'], playback['base']
        metrics[mode] = dict(fps=playback['distinct_sequence_fps'], wall_seconds=playback['measured_seconds'],
                             max_gap_ms=last['timings']['playback_present_interval']['max_ms'],
                             skips=last['skipped_sequence_frames']-start['skipped_sequence_frames'])
        receipts.append(receipt)
    if any(key not in receipts[0] or receipts[0][key] != receipts[1].get(key) for key in keys):
        raise ValueError('Observer arms differ in physical workload, ETW mode or build inputs')
    return dict(**metrics, independently_verified_controls=controls,
                record_minus_control={key: metrics['record'][key]-metrics['control'][key]
                                                 for key in metrics['record']},
                interpretation='One matched observer comparison. Performance differences can include run-to-run variation.')


def decoder_packet_sends(rows):
    """Index paired packet calls by their application decoder thread."""
    sends, pending = defaultdict(list), {}
    for row in rows:
        event = row['event']
        thread = row['thread']
        if event == 'packet_begin':
            pending[thread] = None if thread in pending else row
        elif event in ('packet_return', 'packet_error'):
            first = pending.pop(thread, None)
            if first and first['qpc'] <= row['qpc'] and all(first[k] == row[k] for k in PACKET_SEND_KEYS):
                sends[thread].append((first, row['qpc']))
    return sends


def earlier_video_packet_evidence(index, sends, hold, call, incident_start, hz, *, limit=12):
    start, stop = call

    def ms(qpc):
        return round((qpc-incident_start)*1000/hz, 4)

    def sender(row):
        return dict(source=row['source'], decoder=row['decoder'], decoder_epoch=row['epoch'],
                    transport_generation=row['request_generation'])

    lanes, ambiguous_threads, retirement_times = [], [], []
    for thread, intervals in sorted(sends.items()):
        observed = [row for row, end in intervals if row['source'] >= 0 and row['decoder'] >= 0
                    and row['request_generation'] == hold['request_generation']
                    and row['qpc'] <= stop and end >= min(incident_start, start)]
        if not observed:
            continue
        active = sender(observed[0])
        if any(sender(row) != active for row in observed[1:]):
            ambiguous_threads.append(thread)
            continue

        def attributed(packet):
            item = bisect_right(intervals, packet['enqueue_qpc'], key=lambda span: span[0]['qpc']) - 1
            previous, end = intervals[item] if item >= 0 else (None, None)
            tied = item > 0 and packet['enqueue_qpc'] <= intervals[item-1][1]
            binding = sender(previous) if previous and packet['enqueue_qpc'] <= end and not tied else None
            return dict(packet, sender=binding, observed_sender_matches_incident=binding == active if binding else None)

        prior = index.work_packets(thread, 0, start-1, ms, video=True, include_qpc=True)
        during = index.work_packets(thread, start, stop, ms, video=True, include_qpc=True)
        before_entry = [p for p in prior if p.get('retire_qpc', start) < start]
        outstanding = [p for p in prior if 'retire_qpc' in p and p['retire_qpc'] > start]
        coincident = sum(p.get('retire_qpc') == start for p in prior)
        unresolved = [p for p in prior if 'retire_qpc' not in p]
        last_prior = max(before_entry, key=lambda p: p['retire_qpc']) if before_entry else None
        retirement_times.extend(p['retire_qpc'] for p in outstanding)
        # Keep the latest retirements when the bounded detail list is full.
        outstanding.sort(key=lambda p: p['retire_qpc'], reverse=True)
        lanes.append(dict(**active, thread=thread, previous_observed=len(prior),
                          latest_prior_retirement=attributed(last_prior) if last_prior else None,
                          outstanding_at_entry_count=len(outstanding),
                          outstanding_at_entry=[attributed(p) for p in outstanding[:limit]],
                          retirements_at_entry_order_unknown=coincident,
                          unresolved_before_entry_count=len(unresolved),
                          unresolved_before_entry=[attributed(p) for p in unresolved[-limit:]],
                          submitted_during_call_count=len(during),
                          submitted_during_call=[attributed(p) for p in during[:limit]]))
    last = max(retirement_times) if retirement_times else None
    lanes.sort(key=lambda lane: (lane['source'], lane['decoder'], lane['decoder_epoch'], lane['thread']))
    observed_owner = any(lane['thread'] == hold['thread'] for lane in lanes)
    return dict(observation='packet_observations_by_thread' if observed_owner else 'owner_not_uniquely_observed',
                call_begin_qpc=start, call_return_qpc=stop, call_begin_ms=ms(start), call_return_ms=ms(stop),
                observed_outstanding_at_entry=len(retirement_times),
                observed_outstanding_through_return=sum(qpc > stop for qpc in retirement_times),
                retirements_at_return_order_unknown=sum(qpc == stop for qpc in retirement_times),
                unresolved_before_entry_count=sum(lane['unresolved_before_entry_count'] for lane in lanes),
                last_observed_retirement_ms=ms(last) if last is not None else None,
                call_time_after_last_observed_retirement_ms=round(max(0, stop-last)*1000/hz, 4) if last is not None else None,
                ambiguous_sender_thread_count=len(ambiguous_threads), ambiguous_sender_threads=ambiguous_threads[:limit],
                observed_sender_count=len(lanes), lanes=lanes[:limit],
                scope='Video scheduler packets on observed application decoder threads. Physical coded-input buffer ownership is unmeasured.')


class References:
    """Observed shared-device application references and separately cached SRVs."""

    def __init__(self):
        self.producers = defaultdict(dict)
        self.slots = defaultdict(dict)
        self.selected = {}
        self.inflight = {}
        self.decoder_frames = {}
        self.views = {}
        self.pools = {}

    def update(self, row):
        event = row['event']
        holder, array, slice_number = row['holder'], row['texture'], row['slice']
        ref = (holder, array, slice_number)
        if event == 'producer_ref':
            refs = self.producers[row['decoder']]
            if holder:
                refs[row['value']] = (PRODUCER_ROLES[row['detail']], ref)
            else:
                refs.pop(row['value'], None)
        elif event == 'producer_release':
            self.producers.pop(row['decoder'], None)
            for pool, (_, owner, _) in list(self.pools.items()):
                if owner == row['decoder']:
                    # The old array can still be retained by a render slot or cached view.
                    device, _, capacity = self.pools[pool]
                    self.pools[pool] = device, None, capacity
        elif event == 'decode_pool':
            self.pools[array] = row['detail'], row['decoder'], row['value']
        elif event == 'source_selected':
            if holder:
                self.selected[row['value']] = ref
        elif event == 'selected_release':
            self.selected.clear()
        elif event == 'slot_ref':
            if holder:
                self.slots[row['value']][row['detail']] = ref
        elif event == 'slot_ref_release':
            self.slots.pop(row['value'], None)
        elif event == 'decode_output':
            if holder:
                self.inflight[holder] = ref
        elif event == 'decode_inflight_release':
            self.inflight.pop(holder, None)
        elif event == 'decode_receive_return':
            if row['value'] == 0 and holder:
                self.decoder_frames[holder] = ref
        elif event == 'decoder_ref_release':
            self.decoder_frames.pop(holder, None)
        elif event == 'view_acquire':
            self.views[array, slice_number] = row['value']
        elif event == 'view_release':
            self.views.clear()
        else:
            return False
        return True

    def snapshot(self):
        roles = defaultdict(Counter)
        slices = defaultdict(set)
        holders = defaultdict(set)
        views = defaultdict(Counter)

        def add(role, ref):
            holder, array, slice_number = ref
            roles[array][role] += 1
            slices[array].add(slice_number)
            holders[array].add(holder)

        for owner in self.producers.values():
            for role, ref in owner.values():
                add(role, ref)
        for refs in self.slots.values():
            for ref in refs.values():
                add('renderer_slot', ref)
        for role, refs in (('selected_alias', self.selected), ('producer_inflight', self.inflight),
                           ('decoder_output_frame', self.decoder_frames)):
            for ref in refs.values():
                add(role, ref)
        for (array, slice_number), count in self.views.items():
            views[array][slice_number] = count
        measurements = []
        active = roles.keys() | views.keys() | {key for key, (_, owner, _) in self.pools.items() if owner is not None}
        for array in sorted(active):
            device, owner, capacity = self.pools.get(array, (1, None, None))
            count = roles[array].total()
            measurements.append(dict(device=device, array=array, open_decoder=owner, array_slots=capacity,
                                     app_unique_slices=len(slices[array]), avframe_wrappers=len(holders[array]),
                                     avframe_holder_slots=count, avframe_alias_slots=count-len(holders[array]),
                                     holder_roles=dict(roles[array]), cached_view_slices=len(views[array]),
                                     shader_resource_views=views[array].total()))
        return measurements


def lane_gaps(between, producer_open, ms):
    layers, states = {}, {}
    first = {}
    counts = defaultdict(Counter)
    for row in between:
        name = row['event']
        decoder = row['decoder']
        if name == 'selection_begin':
            layers[decoder] = row
        elif name == 'source_selection':
            layer = layers.get(decoder)
            if not layer or (layer['generation'], layer['frame']) != (row['generation'], row['frame']):
                continue
            code = row['extra']
            reason = PICTURE_REASONS[code] if 0 <= code < len(PICTURE_REASONS) else 'unknown'
            key = layer['value'], row['source']
            counts[key][reason] += 1
            if reason not in UNAVAILABLE and reason != 'unknown' and key in first:
                _, earlier = first[key]
                if 'next_available' not in earlier:
                    earlier['next_available'] = dict(frame=row['frame'], transport_generation=row['generation'],
                                                     decoder=decoder, decode_epoch=row['epoch'],
                                                     observed_ms=ms(row['qpc']), reason=reason)
            if reason not in UNAVAILABLE or key in first:
                continue
            opened = producer_open.get(decoder)
            result = dict(frame=row['frame'], transport_generation=row['generation'], decoder=decoder,
                          decode_epoch=row['epoch'], event_index=row['index'], observed_ms=ms(row['qpc']), reason=reason,
                          requested_pts=layer['pts'], requested_time_base=[layer['detail'], layer['extra']],
                          stream_target=None if row['value'] == NO_PTS else row['value'],
                          stream_time_base=[opened['value'], opened['detail']] if opened else None,
                          floor_pts=None if row['pts'] == NO_PTS else row['pts'],
                          successor_pts=None if row['detail'] == NO_PTS else row['detail'])
            first[key] = row, result
            states[decoder] = result
        elif name == 'source_state' and decoder in states:
            state = states.pop(decoder)
            flags = row['extra']
            state.update(worker_epoch=row['value'], queue_depth=row['detail'], opening=not bool(flags & 1),
                         decoding=bool(flags & 2), refill_held=bool(flags & 4), rewind_prepared=bool(flags & 8),
                         eof=bool(flags & 16), decoding_another_epoch=row['value'] != row['epoch'])
    report = [dict(lane=lane, source=source, reasons=dict(counts[lane, source]),
                   first_unmet=first.get((lane, source), (None, None))[1]) for lane, source in sorted(counts)]
    return report, {row['index'] for row, _ in first.values()}


def cpu_spans(rows):
    # These are observed application intervals. CPU spans can overlap both each other and GPU work.
    pairs = {
        'packet_read_begin': ('demux', ()),
        'packet_ready': ('demux', ('pts', 'value', 'detail', 'extra')),
        'packet_read_eof': ('demux', ()),
        'packet_begin': ('send_packet', ()),
        'packet_return': ('send_packet', ('pts', 'value', 'detail', 'extra')),
        'packet_error': ('send_packet', ('pts', 'value', 'detail', 'extra')),
        'decode_receive_begin': ('receive_frame', ()),
        'decode_receive_return': ('receive_frame', ('pts', 'value')),
        'decode_surface_begin': ('get_buffer2', ()),
        'decode_surface': ('get_buffer2', ('pts', 'value', 'texture', 'slice')),
        'decode_surface_error': ('get_buffer2', ('pts', 'value')),
        'decode_drain_begin': ('drain', ()),
        'decode_drain_return': ('drain', ('value',)),
        'seek_begin': ('seek', ()),
        'seek_return': ('seek', ('pts',)),
        'refill_wait_begin': ('refill_wait', ()),
        'refill_wake': ('refill_wait', ()),
    }
    pending = {}
    for row in rows:
        event, end = row['event'], row['qpc']
        if event == 'device_span':
            yield 'shared_device_wait', row['value'], row['detail'], row, None
            yield 'shared_device_hold', row['detail'], end, row, None
        elif event == 'guard_acquired':
            yield 'guard_' + GUARD_STAGES[row['detail']], row['value'], end, row, None
        elif event in pairs:
            stage, fields = pairs[event]
            key = row['thread'], row['decoder'], stage
            if event.endswith('_begin'):
                pending[key] = row
            else:
                begin = pending.pop(key, None)
                if begin is None:
                    continue
                data = {field: row[field] for field in fields}
                if stage in ('demux', 'send_packet') and fields:
                    data = dict(pts=row['pts'], dts=row['value'], position=row['detail'], bytes=row['extra'])
                if stage == 'refill_wait':
                    data = {'reason': REFILL_WAITS[begin['value']]}
                yield stage, begin['qpc'], end, row, dict(event=event, **data)


def longest_spans(spans, left, right, ms):
    longest = {}
    for stage, begin, end, row, data in spans:
        if end < left['qpc'] or begin > right['qpc']:
            continue
        key = (row['source'], row['decoder'], stage)
        overlap = min(right['qpc'], end) - max(left['qpc'], begin)
        if key in longest and overlap <= longest[key][0]:
            continue
        longest[key] = overlap, dict(source=key[0], decoder=key[1], stage=stage, begin_ms=ms(begin),
                                    return_ms=ms(end), decoder_epoch=row['epoch'],
                                    request_frame=row['request_frame'], request_generation=row['request_generation'],
                                    observation=data)
    return [span for _, span in sorted(longest.values(), key=lambda item: (-item[0], item[1]['begin_ms']))]


def incident_details(rows, gaps, hz):
    details, sample_points = {}, defaultdict(list)
    opened = {row['decoder']: row for row in rows if row['event'] == 'producer_open'}
    spans = list(cpu_spans(rows))
    qpc = [row['qpc'] for row in rows]
    ranges = {}
    for label, pair in gaps.items():
        if not pair:
            continue
        left, right = pair
        start, end = left['index'], right['index']
        between = rows[start+1:end+1]

        def ms(qpc):
            return round((qpc-left['qpc'])*1000/hz, 4)

        layers, failures = lane_gaps(between, opened, ms)
        marks = {start, end, *failures}
        allocations = defaultdict(list)
        for stage, began, returned, row, _ in spans:
            if stage == 'get_buffer2' and began <= right['qpc'] and returned >= left['qpc']:
                allocations[row['decoder']].append((began, returned, row))
        for calls in allocations.values():
            began, _, returned = max(calls, key=lambda span: span[1]-span[0])
            marks.add(max(start, bisect_left(qpc, began)))
            marks.add(min(end, returned['index']))
        release = next((row for row in reversed(between) if row['event'] == 'slot_ref_release'), None)
        if release:
            marks.add(release['index'])
        refill = [row for row in between if row['event'] in ('refill_deadline', 'refill_transition')]
        deadlines = {}
        releases = []
        for row in refill:
            key = row['decoder'], row['epoch']
            if row['event'] == 'refill_deadline':
                deadlines[key] = ms(row['qpc']) + row['value'] / 1000
            elif not row['value']:
                deadline = deadlines.pop(key, None)
                releases.append(dict(source=row['source'], decoder_epoch=row['epoch'], frame=row['frame'],
                                     deadline_ms=deadline, released_ms=ms(row['qpc']),
                                     reason=REFILL_RELEASE.get(row['detail'], 'selection')))
        details[label] = dict(lanes=layers, longest_overlapping_cpu_spans=longest_spans(spans, left, right, ms),
                              refill_release_observations=releases[:24],
                              additional_refill_releases=max(0, len(releases)-24),
                              missed_pictures=[dict(frame=row['frame'], lost=row['value'], source_wait=bool(row['detail']),
                                                    gpu_slot_wait=bool(row['extra'])) for row in between if row['event']=='miss'],
                              stale_selection_count=sum(row['event']=='selection_stale' for row in between),
                              app_references_at_boundaries=[], peak_app_slice_count_by_array=[],
                              codec_internal_and_driver_surface_ownership=None,
                              timing_scope='Overlapping CPU observations and sampled GPU/display times. Uncovered intervals are unmeasured.')
        for index in marks:
            sample_points[index].append(label)
        ranges[label] = start, end, left['qpc']

    references = References()
    peaks = defaultdict(dict)
    for row in rows:
        changed = references.update(row)
        index = row['index']
        samples = sample_points[index] if index in sample_points else ()
        active = [label for label, (start, end, _) in ranges.items() if start <= index <= end] if changed else []
        if not samples and not active:
            continue
        snapshot = references.snapshot()
        for label in samples:
            details[label]['app_references_at_boundaries'].append(dict(
                event=row['event'], frame=row['frame'],
                ms=round((row['qpc']-ranges[label][2])*1000/hz, 4), arrays=snapshot))
        for label in set((*samples, *active)):
            for pool in snapshot:
                key = pool['device'], pool['array']
                if key not in peaks[label] or pool['app_unique_slices'] > peaks[label][key]['app_unique_slices']:
                    peaks[label][key] = dict(ms=round((row['qpc']-ranges[label][2])*1000/hz, 4), **pool)
    for label in details:
        details[label]['peak_app_slice_count_by_array'] = list(peaks[label].values())
    return details

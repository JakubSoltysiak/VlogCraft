"""Correlate adjacent, active DXGI returns with source and GPU work on the same QPC."""
import argparse
from collections import defaultdict
import json
from pathlib import Path

from phase3b_copy_timing import read_slots, read_packets
from phase3b_gpu_events import thread_id
from phase3b_incident_history import (decoder_packet_sends, earlier_video_packet_evidence, incident_details,
                                      observer_comparison, observer_cost)
from phase3b_ordinary_evidence import draw_timing, index_lines, only, picture_timing, surface
from phase3b_stall_evidence import NO_PTS, PICTURE_REASONS


def post_session_gap(status):
    detail = status.get('late_present_summary')
    if not detail:
        raise ValueError('Missing post-session presentation summary')
    maximum = status['timings']['playback_present_interval']['max_ms']
    if detail['interval_ms'] != maximum or not 0 <= detail['ending_present_ms'] <= maximum + 0.001:
        raise ValueError('Presentation summary differs from the original active histogram')
    if (detail['first_generation'] != detail['last_generation'] or
            not 0 <= detail['first_frame'] < detail['last_frame']):
        raise ValueError('Largest interval did not span advancing pictures in one generation')
    if any(not detail['first_frame'] < m['frame'] <= detail['last_frame'] or m['skips'] <= 0
           for m in detail['misses_in_interval']):
        raise ValueError('Miss does not belong to the reported presentation interval')
    return detail


def counter_windows(status):
    counters = ('present_calls', 'completed_frames', 'skipped_sequence_frames',
                'source_wait_iterations', 'gpu_wait_iterations', 'skipped_without_queue_wait')
    windows = []
    for before, after in zip(status, status[1:]):
        if after['wall_seconds'] < before['wall_seconds']:
            raise ValueError('Nonmonotonic worker status')
        delta = {key: after[key] - before[key] for key in counters}
        if min(delta.values()) < 0:
            raise ValueError('The status sequence spans a counter reset')
        if delta['skipped_sequence_frames']:
            windows.append(dict(frames=[before['sequence_frame'], after['sequence_frame']],
                                worker_seconds=[before['wall_seconds'], after['wall_seconds']], **delta))
    return windows


def active_pairs(draws):
    pairs = []
    previous = None
    for serial, draw in sorted(draws.items()):
        begin = only(row for row in draw if row['event'] == 'present_begin')
        end = only(row for row in draw if row['event'] == 'present_return')
        if not begin or not end or begin['detail'] != 1:
            previous = None
            continue
        if (previous and previous['generation'] == end['generation']
                and previous['frame'] < end['frame'] and previous['value'] + 1 == serial):
            pairs.append((previous, end))
        previous = end
    return pairs


def select_gaps(pairs, first, last):
    if not pairs:
        raise ValueError('No adjacent advancing active returns')
    gap = lambda pair: pair[1]['qpc'] - pair[0]['qpc']
    missed = next((p for p in pairs if p[1]['frame'] > p[0]['frame'] + 1), None)
    startup = [p for p in pairs if p[0]['frame'] < 90]
    window = [p for p in pairs if p[0]['frame'] < last and p[1]['frame'] >= first]
    return {'first_skipped': missed, 'longest_active': max(pairs, key=gap),
            'longest_in_startup': max(startup, key=gap) if startup else None,
            'longest_in_requested_window': max(window, key=gap) if window else None}


def packet_identity(events, pts):
    packet = only(row for row in events['packet_begin'] if row['pts'] == pts)
    if packet and packet['detail'] >= 0 and packet['extra'] > 0:
        return {'pts': pts, 'dts': packet['value'], 'position': packet['detail'], 'bytes': packet['extra']}


def unavailable_layer(row, decoded, index, ms):
    code = row['extra']
    reason = PICTURE_REASONS[code] if 0 <= code < len(PICTURE_REASONS) else 'unknown'
    key = row['decoder'], row['epoch']
    result = dict(source=row['source'], decoder_epoch=key[1], target=row['value'],
                  floor=row['pts'], successor=row['detail'], reason=reason)
    if reason not in ('missing_floor', 'missing_successor') or row['value'] == NO_PTS:
        return result
    # A usable upper bound strictly follows the requested tick. A floor can
    # land on it. Neither may come from the next seek.
    successor = reason == 'missing_successor'
    published = next((r for r in decoded[key]['decode_visible'] if r['index'] > row['index']
                      and (r['pts'] > row['value'] if successor else r['pts'] <= row['value'])), None)
    if published:
        pts = published['pts']
        name = 'next_published_successor' if successor else 'next_published_floor_candidate'
        result[name] = dict(pts=pts, visible_ms=ms(published['qpc']),
            unique_packet=packet_identity(decoded[key], pts), decode=picture_timing(decoded, index, key, pts, ms))
    return result


def containing_send(hold, timeline):
    events = sorted((row for name in ('packet_begin', 'packet_return', 'packet_error') for row in timeline[name]
                     if row['thread'] == hold['thread'] and row['source'] == hold['source']),
                    key=lambda row: row['index'])
    before = [row for row in events if row['index'] < hold['index']]
    after = [row for row in events if row['index'] > hold['index']]
    if not before or not after:
        return None
    begin, end = before[-1], after[0]
    if (begin['event'] != 'packet_begin' or end['event'] not in ('packet_return', 'packet_error')
            or len(before) > 1 and before[-2]['event'] == 'packet_begin'
            or len(after) > 1 and after[1]['event'] != 'packet_begin'
            or not begin['qpc'] <= hold['value'] <= hold['detail'] <= hold['qpc'] <= end['qpc']
            or any(begin[key] != end[key] for key in ('pts', 'value', 'detail', 'extra'))):
        return None
    return begin, end


def hold_attribution(hold, timeline, index, left, right, hz, *, limit=12, earlier_sends=None):
    def ms(stamp):
        return round((stamp-left['qpc'])*1000/hz, 4)

    acquire, release = hold['detail'], hold['qpc']
    duration = release-acquire
    result = dict(source=hold['source'], decoder=hold['decoder'], decoder_epoch=hold['epoch'], thread=hold['thread'],
                  request_frame=hold.get('request_frame'), request_generation=hold.get('request_generation'),
                  requested_ms=ms(hold['value']), acquired_ms=ms(acquire), released_ms=ms(release),
                  hold_ms=round(duration*1000/hz, 4),
                  incident_overlap_ms=round((min(right['qpc'], release)-max(left['qpc'], acquire))*1000/hz, 4),
                  packet_send=None, d3d11_video_api=None, same_thread_video_scheduler_packets=None,
                  same_thread_video_scheduler_packets_in_decoder_end_frame=None,
                  hold_outside_observed_api_ms=round(duration*1000/hz, 4))
    if earlier_sends is not None:
        result['earlier_video_packets'] = {'observation': 'no_unique_bitstream_call'}
    send = containing_send(hold, timeline)
    if not send:
        result['observation'] = 'no_unique_containing_packet_send'
        return result
    begin, end = send
    packet = dict(begin_ms=ms(begin['qpc']), return_ms=ms(end['qpc']), result=end['event'],
                  pts=begin['pts'], dts=begin['value'], position=begin['detail'], bytes=begin['extra'])
    result['packet_send'] = packet
    if index is None:
        result['observation'] = 'no_etw'
        return result

    # Keep only paired API spans on the exact sending thread and contained in
    # that send. A union of observed intervals avoids double-counting nesting.
    calls = [(api, start, stop, kind) for api, start, stop, kind in index.calls.get(hold['thread'], ())
             if begin['qpc'] <= start <= stop <= end['qpc'] and start < release and stop > acquire]
    coverage, last = 0, acquire
    for _, start, stop, _ in sorted(calls, key=lambda span: span[1]):
        stop = min(stop, release)
        coverage += max(0, stop-max(start, last))
        last = max(last, stop)
    result['hold_outside_observed_api_ms'] = round((duration-coverage)*1000/hz, 4)
    longest = sorted(calls, key=lambda call: min(call[2], release)-max(call[1], acquire), reverse=True)[:limit]
    result['d3d11_video_api'] = dict(count=len(calls), spans=[
        dict(api=api, begin_ms=ms(start), return_ms=ms(stop),
             **({'buffer_type': thread_id(kind)} if kind is not None else {}))
        for api, start, stop, kind in sorted(longest, key=lambda span: span[1])])
    def scheduler_packets(start, stop):
        packets = index.work_packets(hold['thread'], start, stop, ms, video=True)
        return dict(count=len(packets), retired=sum('retired_ms' in p for p in packets),
                    dma_observed=sum('dma_span_ms' in p for p in packets), packets=packets[:limit])

    result['same_thread_video_scheduler_packets'] = scheduler_packets(begin['qpc'], end['qpc'])
    end_frame = only((start, stop) for api, start, stop, _ in calls if api == 'DecoderEndFrame')
    if end_frame:
        result['same_thread_video_scheduler_packets_in_decoder_end_frame'] = scheduler_packets(*end_frame)
    if earlier_sends is not None:
        bitstream = [(start, stop) for api, start, stop, kind in calls
                     if api == 'GetDecoderBuffer' and kind is not None and thread_id(kind) == 6]
        longest = max((stop-start for start, stop in bitstream), default=0)
        target = only((start, stop) for start, stop in bitstream if stop-start == longest and longest > 0)
        if target:
            result['earlier_video_packets'] = earlier_video_packet_evidence(index, earlier_sends, hold, target,
                                                                           left['qpc'], hz, limit=limit)
    result['observation'] = 'api_spans_observed' if calls else 'no_matching_d3d11_video_api_spans'
    return result


def report(header, rows, index, first, last, *, earlier_video_packets=False):
    draws = defaultdict(list)
    decoded = defaultdict(lambda: defaultdict(list))
    displays = defaultdict(list)
    for row in rows:
        event = row['event']
        if event == 'present_displayed':
            displays[row['value']].append(row)
        elif event.startswith(('draw_', 'compositor_', 'flush_', 'query_', 'composition_gpu', 'present_')):
            draws[row['value']].append(row)
        elif event.startswith(('packet_', 'decode_', 'seek_')):
            decoded[row['decoder'], row['epoch']][event].append(row)
    hz = header['qpc_hz']
    result = {}
    gaps = select_gaps(active_pairs(draws), first, last)
    details = incident_details(rows, gaps, hz) if header.get('incident_schema') == 1 else {}
    sends = decoder_packet_sends(rows) if earlier_video_packets else None
    for label, pair in gaps.items():
        if not pair:
            result[label] = None
            continue
        left, right = pair
        def ms(qpc):
            return round((qpc-left['qpc'])*1000/hz, 4)
        between = rows[left['index']+1:right['index']+1]
        requests = [r for r in between if r['event'] == 'request' and r['generation'] == right['generation']]
        failed = next((r for r in between if r['event'] == 'selection_end' and not (r['value'] and r['detail'])), None)
        observations = []
        if failed:
            request = next((r for r in reversed(requests) if r['index'] < failed['index']), None)
            if request:
                for row in rows[request['index']:failed['index']]:
                    if row['event'] == 'source_selection':
                        observations.append(unavailable_layer(row, decoded, index, ms))
        endpoints = []
        for endpoint in pair:
            frame = endpoint['frame']
            serial = endpoint['value']
            draw = draw_timing(draws[serial], index, serial, displays, ms)
            pictures = []
            begin = only(r for r in draws[serial] if r['event'] == 'draw_begin')
            for picture in (r for r in draws[serial] if r['event'] == 'compositor_picture'):
                selected = next((r for r in reversed(rows[:begin['index']]) if r['event'] == 'source_selected'
                                 and r['frame'] == frame and r['generation'] == endpoint['generation']
                                 and surface(r) == surface(picture) and r['pts'] == picture['pts']), None)
                if not selected:
                    pictures.append({'pts':picture['pts'], 'producer_match':False})
                    continue
                visible = next((r for r in reversed(rows[:selected['index']]) if r['event'] == 'decode_visible'
                                and r['decoder'] == selected['decoder'] and surface(r) == surface(selected)
                                and r['pts'] == selected['pts']), None)
                info = {'source':selected['source'], 'pts':selected['pts'], 'producer_match':visible is not None}
                if visible:
                    key = (visible['decoder'], visible['epoch'])
                    info['decoder_epoch'] = key[1]
                    picture_info = picture_timing(decoded, index, key, selected['pts'], ms)
                    info['unique_packet'] = packet_identity(decoded[key], selected['pts'])
                    info['decode'] = picture_info
                pictures.append(info)
            endpoints.append(dict(draw=draw, layers=pictures))
        locks = [r for r in rows if r['event']=='device_span' and r['value']<=right['qpc'] and r['qpc']>=left['qpc']]
        def overlap(start, end):
            return min(right['qpc'], end)-max(left['qpc'], start)
        def longest(intervals, interval):
            within = [r for r in intervals if overlap(*interval(r)) > 0]
            return max(within, key=lambda r: overlap(*interval(r))) if within else None
        def held(row):
            return row['detail'], row['qpc']
        wait = longest(locks, lambda row: (row['value'], row['detail']))
        hold = longest(locks, held)
        decoder_hold = longest([r for r in locks if r['decoder'] >= 0], held)
        def lock_times(row):
            return {'source':row['source'], 'requested_ms':ms(row['value']), 'acquired_ms':ms(row['detail']),
                    'released_ms':ms(row['qpc'])}
        result[label] = dict(frames=[left['frame'],right['frame']], gap_ms=ms(right['qpc']), endpoints=endpoints,
                             request_count=len(requests), first_request=None if not requests else
                             dict(ms=ms(requests[0]['qpc']),frame=requests[0]['frame'],audio_us=requests[0]['value']),
                             first_unavailable=None if not failed else dict(ms=ms(failed['qpc']),frame=failed['frame'],
                                 layers_ready=bool(failed['value']),free_slot=bool(failed['detail']),layers=observations),
                             longest_device_wait=lock_times(wait) if wait else None,
                             longest_device_hold=lock_times(hold) if hold else None,
                             longest_decoder_hold_attribution=hold_attribution(
                                 decoder_hold, decoded[decoder_hold['decoder'], decoder_hold['epoch']],
                                 index, left, right, hz,
                                 earlier_sends=sends if label in ('first_skipped', 'longest_active') else None)
                             if decoder_hold else None)
        if label in details:
            for lane in details[label]['lanes']:
                first_unmet = lane['first_unmet']
                if first_unmet:
                    observed = unavailable_layer(rows[first_unmet['event_index']], decoded, index, ms)
                    first_unmet.update({key: value for key, value in observed.items()
                                        if key.startswith('next_published_')})
            result[label]['incident_history'] = details[label]
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('trace', type=Path)
    parser.add_argument('etl', help='Path to a matching ETL, or - for an observer-only capture')
    parser.add_argument('output', type=Path)
    parser.add_argument('--window', nargs=2, type=int, default=(1645,1732))
    parser.add_argument('--control', type=Path, help='Matching --incident control run directory for observer comparison')
    parser.add_argument('--earlier-video-packets', action='store_true',
                        help='Reduce earlier decoder packets at the longest-gap and first-skipped bitstream calls')
    args = parser.parse_args()
    header, rows = read_slots(args.trace)
    if args.earlier_video_packets and (args.etl == '-' or header.get('incident_schema') != 1):
        parser.error('--earlier-video-packets requires an incident-history CSV and its matching ETL')
    loss, index = (None, None) if args.etl == '-' else read_packets(
        Path(args.etl), header, rows, index_lines, include_rundown=True)
    data = dict(etl_loss=loss, events=len(rows), dropped=header['dropped'], window=args.window,
                etw_available=index is not None, observer=observer_cost(header),
                gaps=report(header, rows, index, *args.window, earlier_video_packets=args.earlier_video_packets))
    if args.control:
        data['observer_comparison'] = observer_comparison(args.trace.parent, args.control)
    with args.output.open('x',encoding='utf8') as stream:
        json.dump(data,stream,indent=2,allow_nan=False)
        stream.write('\n')

"""Correlate adjacent, active DXGI returns with source and GPU work on the same QPC."""
import argparse
from collections import defaultdict
import json
from pathlib import Path

from phase3b_copy_timing import read_slots, read_packets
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
    window = [p for p in pairs if p[0]['frame'] < last and p[1]['frame'] >= first]
    return {'first_skipped': missed, 'longest_active': max(pairs, key=gap),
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
    if reason != 'missing_successor' or row['value'] == NO_PTS:
        return result
    # Only a strictly later tick from this decoder epoch can prove the upper
    # bound. Duplicate timestamps and pictures from the next seek cannot.
    successor = next((r for r in decoded[key]['decode_visible']
                      if r['index'] > row['index'] and r['pts'] > row['value']), None)
    if successor:
        pts = successor['pts']
        result['next_published_successor'] = dict(pts=pts, visible_ms=ms(successor['qpc']),
            unique_packet=packet_identity(decoded[key], pts), decode=picture_timing(decoded, index, key, pts, ms))
    return result


def report(header, rows, index, first, last):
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
    for label, pair in select_gaps(active_pairs(draws), first, last).items():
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
        def lock_times(row):
            return {'source':row['source'], 'requested_ms':ms(row['value']), 'acquired_ms':ms(row['detail']),
                    'released_ms':ms(row['qpc'])}
        result[label] = dict(frames=[left['frame'],right['frame']], gap_ms=ms(right['qpc']), endpoints=endpoints,
                             request_count=len(requests), first_request=None if not requests else
                             dict(ms=ms(requests[0]['qpc']),frame=requests[0]['frame'],audio_us=requests[0]['value']),
                             first_unavailable=None if not failed else dict(ms=ms(failed['qpc']),frame=failed['frame'],
                                 layers_ready=bool(failed['value']),free_slot=bool(failed['detail']),layers=observations),
                             longest_device_wait=lock_times(max(locks,key=lambda r:r['detail']-r['value'])) if locks else None,
                             longest_device_hold=lock_times(max(locks,key=lambda r:r['qpc']-r['detail'])) if locks else None)
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('trace','etl','output'):
        parser.add_argument(name, type=Path)
    parser.add_argument('--window', nargs=2, type=int, default=(1645,1732))
    args = parser.parse_args()
    header, rows = read_slots(args.trace)
    loss, index = read_packets(args.etl, header, rows, index_lines, include_rundown=True)
    data = dict(etl_loss=loss, events=len(rows), dropped=header['dropped'], window=args.window,
                gaps=report(header, rows, index, *args.window))
    with args.output.open('x',encoding='utf8') as stream:
        json.dump(data,stream,indent=2,allow_nan=False)
        stream.write('\n')

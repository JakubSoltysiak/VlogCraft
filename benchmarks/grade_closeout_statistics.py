"""Summarize the predeclared installed grading comparison from retained case files."""
import argparse
import json
import math
from pathlib import Path
import re
import statistics

if __package__:
    from .grade_closeout_campaign import CANDIDATE, FFMPEG, HASHES, PARENT, plan
else:
    from grade_closeout_campaign import CANDIDATE, FFMPEG, HASHES, PARENT, plan


_STAGES = ('video', 'pcm', 'segment-mux', 'final-mux')
_STATES = _STAGES + ('preparing', 'audio')
_FRAMES = (0, 33, 7, 47)
_MEDIA = ('ffmpeg.exe', 'ffprobe.exe', 'vlogcraftnative.exe', 'vlogcraftproject.exe')
_ENDPOINT_METRICS = ('receipt_ms', 'client_ms')
_RECEIPT_METRICS = (
    'receipt_ms', 'post_to_receipt_order_ms', 'receipt_timestamp_to_client_done_ms',
    'receipt_start_to_mp4_creation_ms', 'mp4_write_ms', 'mp4_last_write_to_receipt_ms',
    'terminal_receipt_last_write_to_client_done_ms',
)
_METRICS = (
    *_ENDPOINT_METRICS, 'project_ready_ms', 'additional_wait_ms',
    *(f'reference_frame_{frame}_ms' for frame in _FRAMES), 'reference_median_ms',
    'cold_preview_seek_ms', 'peak_private_mib', 'available_mib', 'system_busy_pct',
    'post_accepted_ms', *[metric for metric in _RECEIPT_METRICS if metric != 'receipt_ms'],
)
_GROUPS = {
    'settled_neutral': ('settled', 'neutral', False),
    'immediate_neutral': ('immediate', 'neutral', False),
    'settled_legacy': ('settled', 'legacy', False),
    'settled_neutral_observer': ('settled', 'neutral', True),
}
_T95 = {4: 2.131846786326649, 5: 2.0150483733330233}
_MARGIN = 1 / .95
_SHA = re.compile(r'[0-9a-f]{64}')
_JOB_ID = re.compile(r'[0-9a-f]{32}')
_ERROR_CLASS = re.compile(r'[A-Za-z][A-Za-z0-9_]{0,59}')
_OBSERVATION_GAPS = (
    'process-handle-unavailable', 'job-membership-unverified', 'process-image-unavailable',
    'media-creation-time-unavailable', 'ffmpeg-command-unavailable', 'exit-without-start-notice',
)


def _number(value):
    return value if type(value) in (float, int) and math.isfinite(value) else None


def _integer(value):
    return value if type(value) is int else None


def _map(value):
    return value if isinstance(value, dict) else {}


def _list(value):
    return value if isinstance(value, list) else []


def _token(value, pattern):
    return value if isinstance(value, str) and pattern.fullmatch(value) else None


def _scaled(value, multiplier):
    number = _number(value)
    return number * multiplier if number is not None else None


def _measurement_metrics(raw):
    metrics = {name: _number(raw.get(name)) for name in _RECEIPT_METRICS}
    for name in ('project_ready_ms', 'additional_wait_ms', 'peak_private_mib', 'available_mib', 'system_busy_pct'):
        metrics[name] = _number(raw.get(name))
    client = _map(raw.get('client'))
    metrics.update(client_ms=_number(client.get('client_ms')),
                   post_accepted_ms=_number(client.get('accepted_ms')),
                   cold_preview_seek_ms=_scaled(raw.get('cold_preview_seek_seconds'), 1000))
    reference = _list(raw.get('reference_seconds'))
    if len(reference) == len(_FRAMES):
        readings = [_scaled(value, 1000) for value in reference]
        metrics.update({f'reference_frame_{frame}_ms': ms for frame, ms in zip(_FRAMES, readings)})
        if all(value is not None for value in readings):
            metrics['reference_median_ms'] = statistics.median(readings)
    return {key: value for key, value in metrics.items() if value is not None}


def _polling(raw):
    changes = []
    for change in map(_map, _list(raw.get('changes'))):
        stage, status = change.get('stage'), change.get('status')
        changes.append({
            'stage': stage if stage in _STATES else None,
            'status': status if status in ('rendering', 'done', 'error', 'cancelled') else None,
            'positive_counter': change.get('positive_counter') is True,
            'request_ms': _number(change.get('request_ms')), 'observed_ms': _number(change.get('observed_ms')),
        })
    return {
        'cadence_ms': _integer(raw.get('poll_ms')), 'count': _integer(raw.get('count')),
        'last_rendering_response_ms': _number(raw.get('last_rendering_ms')),
        'last_rendering_request_ms': _number(raw.get('last_rendering_request_ms')),
        'first_done_response_ms': _number(raw.get('client_ms')),
        'changes': changes,
    }


def _delivery(raw):
    delivery = _map(raw.get('delivery'))
    audio = _map(delivery.get('audio'))
    if not delivery:
        return None
    return {
        'source_sha256': _token(raw.get('source_sha256'), _SHA),
        'decoded_video_sha256': _token(delivery.get('video_sha256'), _SHA),
        'decoded_audio_sha256': _token(audio.get('decoded_pcm_sha256'), _SHA),
        'aac_packet_sha256': _token(audio.get('aac_packet_sha256'), _SHA),
        'pictures': _integer(delivery.get('pictures')),
        'fps': '60/1' if delivery.get('fps') == '60/1' else None,
        'audio_endpoint_samples': _integer(audio.get('audio_endpoint_samples')),
        'aac_priming_samples': _integer(audio.get('aac_priming_samples')),
        'decoded_including_aac_tail_samples': _integer(audio.get('decoded_including_aac_tail_samples')),
    }


def _verified_delivery(delivery):
    return (delivery is not None and
            all(delivery[key] for key in ('source_sha256', 'decoded_video_sha256', 'decoded_audio_sha256')) and
            (delivery['pictures'], delivery['fps'], delivery['audio_endpoint_samples']) == (48, '60/1', 38400))


def _workers(rows):
    workers = []
    for row in map(_map, _list(rows)):
        image = row.get('image', row.get('name'))
        if image in _MEDIA:
            worker = {'image': image, 'pid': _integer(row.get('pid'))}
            for name in ('created_from_submission_ns', 'exited_from_submission_ns'):
                if name in row:
                    worker[name[:-3]+'_ms'] = _scaled(row[name], 1e-6)
            workers.append(worker)
    return workers


def _stage_rows(raw):
    rows = []
    for stage in map(_map, _list(raw.get('stages'))):
        if stage.get('stage') in _STAGES:
            row = {'stage': stage['stage']}
            row.update(pid=_integer(stage.get('pid')), segment=_integer(stage.get('segment')))
            for name in ('lifetime_ns', 'created_from_submission_ns', 'exited_from_submission_ns',
                         'start_notice_from_submission_ns', 'exit_notice_from_submission_ns'):
                row[name[:-3]+'_ms'] = _scaled(stage.get(name), 1e-6)
            rows.append(row)
    return rows


def _stage_metrics(rows, clock_usable, capture_complete, receipt_started, observation):
    metrics, omitted = {}, []
    for name in _STAGES:
        matches = [row for row in rows if row['stage'] == name]
        duration = matches[0]['lifetime_ms'] if len(matches) == 1 else None
        if duration is None or duration < 0:
            omitted.append(name)
        else:
            metrics[name+'_lifetime_ms'] = duration
    if omitted or not capture_complete:
        return metrics, omitted
    pre_final_total = sum(metrics[name+'_lifetime_ms'] for name in _STAGES[:-1])
    total = sum(metrics[name+'_lifetime_ms'] for name in _STAGES)
    metrics.update(pre_final_children_lifetime_ms=pre_final_total, all_children_lifetime_ms=total)
    row_metrics = observation['metrics']
    if 'receipt_start_to_mp4_creation_ms' in row_metrics:
        metrics['coarse_before_mp4_creation_minus_pre_final_children_ms'] = (
            row_metrics['receipt_start_to_mp4_creation_ms'] - pre_final_total
        )
    if 'receipt_ms' in row_metrics:
        metrics['receipt_minus_all_child_lifetimes_ms'] = row_metrics['receipt_ms'] - total
    if not clock_usable:
        return metrics, omitted
    starts = [row['created_from_submission_ms'] for row in rows]
    exits = [row['exited_from_submission_ms'] for row in rows]
    if any(value is None for value in starts+exits):
        omitted.append('aligned-process-boundaries')
        return metrics, omitted
    if any(begin > end for begin, end in zip(starts, exits)) or any(
        end > begin for end, begin in zip(exits, starts[1:])
    ):
        omitted.append('nonserial-aligned-boundaries')
        return metrics, omitted
    for index in range(3):
        metrics[f'{_STAGES[index]}_exit_to_{_STAGES[index+1]}_start_ms'] = starts[index+1] - exits[index]
    metrics['post_to_video_start_ms'] = starts[0]
    if receipt_started is not None:
        metrics['receipt_to_video_start_ms'] = starts[0] - receipt_started
        metrics['receipt_to_final_mux_start_ms'] = starts[-1] - receipt_started
        metrics['receipt_to_final_mux_start_minus_pre_final_children_ms'] = (
            starts[-1] - receipt_started - sum(exits[index]-starts[index] for index in range(3))
        )
    if 'client_ms' in row_metrics:
        metrics['final_mux_exit_to_client_observed_ms'] = row_metrics['client_ms'] - exits[-1]
        metrics['client_minus_all_aligned_child_lifetimes_ms'] = (
            row_metrics['client_ms'] - sum(end-begin for begin, end in zip(starts, exits))
        )
    return metrics, omitted


def _observer(raw, observation):
    trace = _map(raw.get('export_observer'))
    rows = _stage_rows(trace)
    clock = _map(trace.get('clock'))
    clock_usable = clock.get('qpc_alignment_usable') is True
    correlated = observation['job_id'] is not None and trace.get('job_id') == observation['job_id']
    observer_error = trace.get('observer_error') is not None
    complete = (trace.get('fixture_stage_capture_complete') is True and
                tuple(row['stage'] for row in rows) == _STAGES)
    receipt_started = _scaled(trace.get('receipt_started_from_submission_ns'), 1e-6)
    metrics, omissions = _stage_metrics(rows, clock_usable, complete, receipt_started, observation)
    if not correlated:
        omissions.append('missing-or-mismatched-observer-job-id')
    if observer_error:
        omissions.append('observer-error')
    if not clock_usable:
        omissions.append('qpc-alignment')
    if not complete:
        omissions.append('complete-route-capture')
    gaps = [{'pid': _integer(gap.get('pid')), 'from_submission_ms': _scaled(gap.get('from_submission_ns'), 1e-6),
             'reason': gap.get('reason') if gap.get('reason') in _OBSERVATION_GAPS else 'other'}
            for gap in map(_map, _list(trace.get('observation_gaps')))]
    return {
        'job_correlated': correlated,
        'observer_error': observer_error,
        'route_capture_complete': complete and correlated and not observer_error,
        'clock_alignment_usable': clock_usable,
        'clock_calibration_offset_change_ns': _integer(clock.get('calibration_offset_change_ns')),
        'clock_calibration_max_sampling_span_ns': _integer(clock.get('calibration_max_sampling_span_ns')),
        'first_positive_ffmpeg_progress_ms': _scaled(trace.get('first_positive_ffmpeg_progress_from_submission_ns'), 1e-6),
        'media_active_at_submission': _workers(trace.get('media_active_at_submission')),
        'media_near_submission_boundary': _workers(trace.get('media_near_submission_boundary')),
        'observation_gaps': gaps, 'omissions': omissions, 'stages': rows,
        'metrics': metrics if correlated and not observer_error and clock_usable else {},
    }


def _attempt(path, slot, attempt):
    observation = {**slot, 'attempt': attempt, 'state': 'missing'}
    try:
        raw = json.loads(path.read_bytes())
    except FileNotFoundError:
        return observation
    except (OSError, ValueError):
        observation.update(state='invalid', reason='unreadable-measurement')
        return observation
    if not isinstance(raw, dict):
        observation.update(state='invalid', reason='malformed-measurement')
        return observation
    polling = _polling(_map(raw.get('client')))
    workers = _map(raw.get('submission_workers'))
    observation.update(
        state='invalid', job_id=_token(raw.get('job_id'), _JOB_ID),
        metrics=_measurement_metrics(raw), polling=polling, delivery=_delivery(raw),
        ac_start=raw.get('ac_start') is True, ac_end=raw.get('ac_end') is True,
        owned_remaining=[_integer(value) for value in _list(raw.get('owned_remaining'))],
        scan_ms=_scaled(workers.get('scan_ns'), 1e-6), pre_post_media_workers=_workers(workers.get('media')),
    )
    groups = (raw.get('startup'), raw.get('grade'), raw.get('external_observer'))
    if raw.get('valid') is not True:
        observation.update(reason='harness-rejected', error_type=_token(raw.get('error_type'), _ERROR_CLASS))
    elif groups != (slot['startup'], slot['grade'], slot['external_observer']):
        observation['reason'] = 'mismatched-protocol'
    elif polling['cadence_ms'] != 25:
        observation['reason'] = 'mismatched-poll-cadence'
    elif any(observation['metrics'].get(name, 0) <= 0 for name in _ENDPOINT_METRICS):
        observation['reason'] = 'missing-or-unusable-export-time'
    elif observation['job_id'] is None or not _verified_delivery(observation['delivery']):
        observation['reason'] = 'missing-job-or-delivery-witness'
    elif not observation['ac_start'] or not observation['ac_end']:
        observation['reason'] = 'mains-power-unverified'
    elif observation['owned_remaining'] != [0, 0]:
        observation['reason'] = 'owned-cleanup-unverified'
    else:
        observation['state'] = 'valid'
    if slot['external_observer']:
        observation['observer'] = _observer(raw, observation)
    return observation


def _read_cases(root, planned):
    observations, selected = [], []
    for index, (pair, build, startup, grade, observe) in enumerate(planned, 1):
        slot = {'observation': index, 'pair': pair, 'build': build, 'startup': startup,
                'grade': grade, 'external_observer': observe}
        name = f'{index:02}-pair{pair}-{build}-{startup}-{grade}'+('-observer' if observe else '')
        case = _attempt(root/name/'measurement.json', slot, 1)
        observations.append(case)
        retries = []
        for folder in sorted(root.glob(name+'-retry*')):
            suffix = folder.name.removeprefix(name+'-retry')
            if not suffix or re.fullmatch(r'[1-9]\d{0,2}', suffix):
                retries.append(_attempt(folder/'measurement.json', slot, 1 + int(suffix or '1')))
        for retry in retries:
            if case['state'] == 'valid' or len(retries) != 1 or retry['attempt'] != 2:
                retry.update(state='invalid', original_reason=retry.get('reason'),
                             reason='replacement-outside-declared-limit')
        observations.extend(retries)
        selected.extend(row for row in (case, *retries) if row['state'] == 'valid')
    return observations, selected


def _spread(values):
    return {'n': len(values), 'median': statistics.median(values) if values else None,
            'range': [min(values), max(values)] if values else None}


def _metric(rows, name, first, second):
    """Keep arm distributions and signed matched effects alongside sample counts."""
    earlier = {pair: first_row[name] for pair, first_row in rows[first].items() if name in first_row}
    later = {pair: second_row[name] for pair, second_row in rows[second].items() if name in second_row}
    effects = [[pair, later[pair]-earlier[pair],
                later[pair]/earlier[pair] if earlier[pair] > 0 and later[pair] > 0 else None]
               for pair in sorted(earlier.keys() & later.keys())]
    return {
        first: _spread(list(earlier.values())), second: _spread(list(later.values())),
        'difference': _spread([effect[1] for effect in effects]),
        'ratio': _spread([effect[2] for effect in effects if effect[2] is not None]),
        'pairs': effects,
    }


def _paired_metrics(rows, first=PARENT, second=CANDIDATE, names=None):
    names = names if names is not None else sorted({name for arm in rows.values()
                                                    for row in arm.values() for name in row})
    return {name: _metric(rows, name, first, second) for name in names}


def _by_build(rows, read=lambda row: row['metrics']):
    return {build: {row['pair']: read(row) for row in rows if row['build'] == build}
            for build in (PARENT, CANDIDATE)}


def _paired_interval(effects, orders, *, allow_bound):
    logs = [math.log(ratio) for _, _, ratio in effects]
    count = len(logs)
    estimated = math.exp(statistics.mean(logs)) if count else None
    degrees = count - 1
    upper = None
    if allow_bound:
        upper = math.exp(statistics.mean(logs) + _T95[degrees] * statistics.stdev(logs) / math.sqrt(count))
    return {
        'n': count, 'pairs': [effect[0] for effect in effects],
        'pairs_by_order': {order: [effect[0] for effect in effects if orders[effect[0]] == order]
                           for order in ('parent-first', 'candidate-first')},
        'degrees_of_freedom': degrees if allow_bound else None,
        'geometric_mean_ratio': estimated, 'upper_one_sided_95_ratio': upper,
    }


def _primary_metric(metric, orders):
    effects = [effect for effect in metric['pairs'] if effect[2] is not None]
    full_sample = len(effects) == 6
    overall = _paired_interval(effects, orders, allow_bound=full_sample)
    by_order = {order: _paired_interval([effect for effect in effects if orders[effect[0]] == order],
                                        orders, allow_bound=False)
                for order in ('parent-first', 'candidate-first')}
    leave_out = [
        {'omitted_pair': effect[0], **_paired_interval(effects[:index] + effects[index+1:], orders,
                                                       allow_bound=full_sample)}
        for index, effect in enumerate(effects)
    ] if len(effects) > 1 else []
    estimates = [subgroup['geometric_mean_ratio'] for subgroup in by_order.values()]
    opposite = (min(estimates) < 1 < max(estimates)) if all(value is not None for value in estimates) else None
    straddled = (min(estimates) < _MARGIN <= max(estimates)) if all(value is not None for value in estimates) else None
    return {'overall': overall, 'order_sensitivity': by_order, 'leave_one_out': leave_out,
            'opposite_estimate_directions_by_order': opposite, 'gate_margin_straddled_by_order': straddled}


def _group(valid, planned, group, orders):
    startup, grade, observe = group
    expected = sorted({pair for pair, _, state, mode, trace in planned if (state, mode, trace) == group})
    rows = [row for row in valid if (row['startup'], row['grade'], row['external_observer']) == group]
    paired = _by_build(rows)
    pairs = sorted(paired[PARENT].keys() & paired[CANDIDATE].keys())
    return {
        'startup': startup, 'grade': grade, 'external_observer': observe,
        'expected_pairs': expected, 'matched_pairs': pairs,
        'pair_orders': {str(pair): orders[pair] for pair in expected},
        'complete': pairs == expected,
        'pre_post_media_overlap': {
            build: {
                'n': len([row for row in rows if row['build'] == build and row['scan_ms'] is not None]),
                'observations_with_media': [row['observation'] for row in rows if row['build'] == build and
                                            row['pre_post_media_workers']],
            } for build in (PARENT, CANDIDATE)
        },
        'metrics': _paired_metrics(paired, names=_METRICS),
    }


def _observer_comparisons(valid):
    rows = [row for row in valid if (row['startup'], row['grade']) == ('settled', 'neutral')]
    observed = [row for row in rows if row['external_observer']]
    off = _by_build([row for row in rows if not row['external_observer']])
    on = _by_build(observed)
    overhead = {}
    for build in (PARENT, CANDIDATE):
        common = set(off[build]) & set(on[build])
        paired = {'off': {pair: off[build][pair] for pair in common},
                  'on': {pair: on[build][pair] for pair in common}}
        metrics = _paired_metrics(paired, 'off', 'on', _ENDPOINT_METRICS)
        for metric in metrics.values():
            ratio = metric['ratio']['median']
            metric['median_change_exceeds_5_percent'] = ratio < .95 or ratio > 1.05 if ratio is not None else None
        overhead[build] = metrics

    def matching_rows(build, condition):
        return [row['observation'] for row in observed if row['build'] == build and condition(row['observer'])]

    return {
        'observer_on_vs_off_by_build': overhead,
        'observer_relative_order_by_pair': {'1': 'before', '2': 'after', '5': 'before', '6': 'after'},
        'coverage': {build: {
            'n': sum(row['build'] == build for row in observed),
            'complete_routes': matching_rows(build, lambda trace: trace['route_capture_complete']),
            'usable_clock_alignment': matching_rows(build, lambda trace: trace['clock_alignment_usable']),
            'active_media_at_submission': matching_rows(build, lambda trace: trace['job_correlated'] and
                                                        not trace['observer_error'] and trace['clock_alignment_usable']
                                                        and trace['media_active_at_submission']),
            'near_submission_boundary': matching_rows(build, lambda trace: trace['media_near_submission_boundary']),
            'with_gaps_or_omissions': matching_rows(build, lambda trace: trace['observation_gaps'] or trace['omissions']),
        } for build in (PARENT, CANDIDATE)},
        'stage_metrics': _paired_metrics(_by_build(observed, lambda row: row['observer']['metrics'])),
    }


def _round(value):
    if isinstance(value, dict):
        return {key: _round(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_round(item) for item in value]
    return round(value, 6) if isinstance(value, float) else value


def summarize(root):
    """Read the fixed campaign layout and return a path-free JSON-ready report."""
    root = Path(root)
    planned = list(plan())
    try:
        manifest = json.loads((root/'plan.json').read_bytes())
    except (OSError, ValueError):
        raise ValueError('The declared campaign plan.json is unavailable') from None
    if manifest != [list(slot) for slot in planned]:
        raise ValueError('The result manifest differs from the predeclared campaign')
    orders = {}
    for pair, build, *_ in planned:
        orders.setdefault(pair, build+'-first')
    rows, selected = _read_cases(root, planned)
    groups = {name: _group(selected, planned, group, orders) for name, group in _GROUPS.items()}
    primary = {name: _primary_metric(groups['settled_neutral']['metrics'][name], orders)
               for name in _ENDPOINT_METRICS}
    uppers = [metric['overall']['upper_one_sided_95_ratio'] for metric in primary.values()]
    return _round({
        'schema_version': 1,
        'method': {
            'primary': 'Settled neutral receipt duration, with ordinary client elapsed time as the co-gate.',
            'inference': 'One-sided 95% Student-t upper bound on the mean paired log elapsed-time ratio.',
            'limitations': 'Pairs are assumed roughly exchangeable without strong skew. Other timings are descriptive.',
            'throughput_gate_equivalent_elapsed_ratio': _MARGIN,
            'pair_effect_columns': ['pair', 'second_minus_first', 'second_divided_by_first'],
            'pair_arms': {'installed': [PARENT, CANDIDATE], 'observer_effect': ['off', 'on']},
            'clocks': {
                'receipt_and_file': 'UTC durations and coarse final-file timestamps.',
                'client': 'Monotonic client request and response observations.',
                'external': 'Kernel FILETIME lifetimes and QPC-aligned process boundaries where calibrated.',
            },
        },
        'declared_identities': {'ffmpeg_sha256': FFMPEG,
                                **{build: {'msi_sha256': hashes[0], 'executable_sha256': hashes[1]}
                                   for build, hashes in HASHES.items()}},
        'planned_observations': len(planned), 'selected_valid_observations': len(selected),
        'ordinary_cohort_complete': all(groups[name]['complete'] for name in _GROUPS
                                        if not groups[name]['external_observer']),
        'all_planned_groups_complete': all(group['complete'] for group in groups.values()),
        'rows': rows, 'groups': groups,
        'primary': {
            'metrics': primary,
            'both_upper_bounds_below_margin': all(upper < _MARGIN for upper in uppers)
            if all(upper is not None for upper in uppers) else None,
        },
        'external_observer': _observer_comparisons(selected),
    })


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('results', type=Path)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    report = json.dumps(summarize(args.results), indent=2, allow_nan=False) + '\n'
    if args.output:
        args.output.write_text(report, encoding='utf-8')
    else:
        print(report, end='')

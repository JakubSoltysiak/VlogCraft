"""Analyze a successful diagnostic export of the single-segment grading fixture.

The trace document and the client measurement must come from the same
Windows boot and the same export. Both producers use perf_counter_ns with
Python 3.10+ and the Windows system-wide QueryPerformanceCounter clock.
Output timestamps are relative to the client's POST and use integer ns.
"""
import argparse
import json
from pathlib import Path


STAGES = ('video', 'audio', 'segment-mux', 'final-mux')
BEFORE_RENDER = (
    ('client_to_host_request', 'client_post', 'request_received'),
    ('request_parsing_and_dispatch', 'request_received', 'precheck_begin'),
    ('preliminary_admission', 'precheck_begin', 'snapshot_copy_begin'),
    ('snapshot_copy', 'snapshot_copy_begin', 'snapshot_copy_end'),
    ('route_validation_and_destination_setup', 'snapshot_copy_end', 'admission_begin'),
    ('final_admission', 'admission_begin', 'admitted'),
    ('initial_status_setup', 'admitted', 'receipt_start_begin'),
    ('receipt_catalog_and_font_pins', 'receipt_start_begin', 'receipt_id_allocated'),
    ('receipt_folder_and_owner_metadata', 'receipt_id_allocated', 'frozen_snapshot_encode_begin'),
    ('frozen_snapshot_encode', 'frozen_snapshot_encode_begin', 'frozen_snapshot_encode_end'),
    ('initial_receipt_record_setup', 'frozen_snapshot_encode_end', 'initial_project_write_begin'),
    ('initial_project_write', 'initial_project_write_begin', 'initial_project_write_end'),
    ('initial_status_write', 'initial_status_write_begin', 'initial_status_write_end'),
    ('worker_setup', 'receipt_start_end', 'worker_start_call'),
    ('worker_dispatch', 'worker_start_call', 'worker_enter'),
    ('scratch_registration', 'scratch_registration_begin', 'scratch_registration_end'),
)
CHILD_PHASES = (
    ('stage_setup', 'stage_enter', 'command_prepare_begin'),
    ('command_preparation', 'command_prepare_begin', 'command_ready'),
    ('process_io_setup', 'command_ready', 'owned_launch_begin'),
    ('owned_launch_setup', 'owned_launch_begin', 'create_process_call'),
    ('windows_create_process', 'create_process_call', 'create_process_return'),
    ('owned_launch_return', 'create_process_return', 'owned_launch_return'),
    ('child_execution_and_host_drain', 'owned_launch_return', 'child_wait_return'),
)
AFTER_MUX = (
    ('staged_file_completion', 'child_wait_return', 'staged_file_complete'),
    ('publication_admission', 'staged_file_complete', 'publication_proof_begin'),
    ('publication_proof', 'publication_proof_begin', 'publication_proof_end'),
    ('publication_intent_write', 'publication_intent_write_begin', 'publication_intent_write_end'),
    ('publication_recheck', 'publication_intent_write_end', 'atomic_publish_begin'),
    ('atomic_publication', 'atomic_publish_begin', 'atomic_publish_end'),
    ('post_publication_render_return', 'atomic_publish_end', 'scratch_cleanup_begin'),
    ('scratch_cleanup', 'scratch_cleanup_begin', 'scratch_cleanup_end'),
    ('terminal_status_setup', 'terminal_status_begin', 'status_write_begin'),
    ('terminal_status_write', 'status_write_begin', 'status_write_end'),
)
TIMELINE_EVENTS = {
    marker for phases in (BEFORE_RENDER, CHILD_PHASES, AFTER_MUX) for _, *markers in phases for marker in markers
} | {
    'first_observed_positive_progress', 'child_exit_signal_observed', 'final_mux_setup_begin',
    'worker_start_return', 'remember_export_folder_begin', 'remember_export_folder_end',
    'request_returned', 'terminal_status_return',
}


def _one(items, description, *, optional=False):
    if len(items) == 1:
        return items[0]
    if optional and not items:
        return None
    raise ValueError(f'Expected one {description}, found {len(items)}')


def _delta(start, end):
    difference = end - start
    if difference < 0:
        raise ValueError('Trace endpoints are out of order or use different clocks')
    return difference


def _span(step, start, end, stage=None):
    span = dict(step=step, start_ns=start, end_ns=end, duration_ns=_delta(start, end))
    if stage is not None:
        span['stage'] = stage
    return span


def _waterfall(spans, durable):
    """Fill all gaps without accepting an overlapping or reordered interval."""
    last = 0
    waterfall = []
    assigned = unassigned = 0
    for span in spans:
        if span['start_ns'] < last or span['end_ns'] > durable:
            raise ValueError(f"Overlapping or out-of-range waterfall step {span['step']}")
        if span['start_ns'] > last:
            gap = _span('unassigned', last, span['start_ns'])
            waterfall.append(gap)
            unassigned += gap['duration_ns']
        waterfall.append(span)
        assigned += span['duration_ns']
        last = span['end_ns']
    if last != durable:
        raise ValueError('Waterfall does not reach final durable receipt completion')
    return waterfall, assigned, unassigned


def _check_clock(document, client_row):
    clock = document['clock_info']
    if (document['schema_version'] != 1 or document['platform'] != 'win32' or
            document['clock'] != 'time.perf_counter_ns' or not clock['monotonic'] or
            clock['adjustable'] or clock['implementation'] != 'QueryPerformanceCounter()' or
            tuple(map(int, document['python'].split('.')[:2])) < (3, 10)):
        raise ValueError('Expected a Windows Python 3.10+ system-wide QPC trace')
    if document['host_pid'] != client_row['host_pid']:
        raise ValueError('Client measurement and trace host PID differ')


def _stage_details(events, submit_ns):
    """Describe the owned child with independent and possibly racing observations."""
    begin = events['stage_enter']
    create = events['create_process_return']
    launch = events['owned_launch_return']
    wait = events['child_wait_return']
    pid = create['child_pid']
    if (pid != launch['child_pid'] or pid != wait['child_pid'] or wait['code'] != 0 or
            any(event['segment'] != begin['segment'] for event in events.values() if event is not None)):
        raise ValueError('Inconsistent successful owned child identity or segment')

    first = events['first_observed_positive_progress']
    exit_signal = events['child_exit_signal_observed']
    details = dict(
        child_pid=pid, segment=begin['segment'],
        stage_to_host_wait_ns=wait['ns'] - begin['ns'],
        command_preparation_ns=events['command_ready']['ns'] - events['command_prepare_begin']['ns'],
        owned_launch_ns=launch['ns'] - events['owned_launch_begin']['ns'],
        windows_create_process_ns=create['ns'] - events['create_process_call']['ns'],
        create_return_to_host_wait_ns=wait['ns'] - create['ns'],
        launch_return_to_host_wait_ns=wait['ns'] - launch['ns'],
        first_observed_positive_progress=None, child_exit_signal_observed=None,
    )
    if first is not None:
        if first['child_pid'] != pid or not launch['ns'] <= first['ns'] <= wait['ns']:
            raise ValueError('Positive progress fell outside the owned child stdout-drain interval')
        details['first_observed_positive_progress'] = dict(
            at_ns=first['ns'] - submit_ns, from_create_return_ns=first['ns'] - create['ns'],
            frame=first['frame'], out_time_us=first['out_time_us'],
        )
    if exit_signal is not None:
        if exit_signal['child_pid'] != pid:
            raise ValueError('Exit observation belongs to a different owned child')
        details['child_exit_signal_observed'] = dict(
            at_ns=exit_signal['ns'] - submit_ns,
            from_create_return_ns=_delta(create['ns'], exit_signal['ns']),
            relative_to_host_wait_return_ns=exit_signal['ns'] - wait['ns'],
        )
    return details


def _timeline(events, submit_ns, client):
    timeline = [dict(event='client_post', at_ns=0)]
    for event in events:
        if event['event'] not in TIMELINE_EVENTS:
            continue
        row = dict(event=event['event'], at_ns=_delta(submit_ns, event['ns']))
        if event.get('stage') in STAGES:
            row['stage'] = event['stage']
        if event.get('state') in ('rendering', 'done', 'error', 'cancelled'):
            row['state'] = event['state']
        for field in ('segment', 'child_pid', 'code', 'frame', 'out_time_us'):
            if type(event.get(field)) is int:
                row[field] = event[field]
        timeline.append(row)
    if 'accepted_ms' in client:
        accepted = round(client['accepted_ms'] * 1_000_000)
        if not 0 <= accepted <= client['observed_ns'] - submit_ns:
            raise ValueError('Client POST reply fell outside the client observation interval')
        timeline.append(dict(event='client_post_reply_observed', at_ns=accepted))
    timeline.append(dict(event='client_done_observed', at_ns=client['observed_ns'] - submit_ns))
    return sorted(timeline, key=lambda event: event['at_ns'])


def analyze(trace_json_document, client_row):
    """Analyze the internal trace and its tests/windows_grade_closeout.py measurement row."""
    _check_clock(trace_json_document, client_row)
    client = client_row['client']
    submit = client['submit_ns']
    job_id = client_row['job_id']
    trace = _one([trace for trace in trace_json_document['traces'] if trace['job_id'] == job_id], 'job trace')
    if trace['truncated']:
        raise ValueError('The selected job trace was truncated')
    events = trace['events']

    def event(name, *, stage=None, state=None, optional=False):
        matching = [e for e in events if e['event'] == name and
                    (stage is None or e['stage'] == stage) and (state is None or e.get('state') == state)]
        return _one(matching, f'{stage or "job"} {name}', optional=optional)

    def at(name, **filters):
        return _delta(submit, event(name, **filters)['ns'])

    def clock_at(marker):
        if marker == 'client_post':
            return 0
        if marker in ('status_write_begin', 'status_write_end'):
            return at(marker, state='done')
        if marker == 'child_wait_return':
            return at(marker, stage='final-mux')
        return at(marker)

    durable = at('status_write_end', state='done')
    observed = _delta(submit, client['observed_ns'])
    observation_delay = _delta(durable, observed)
    spans = [_span(step, clock_at(start), clock_at(end)) for step, start, end in BEFORE_RENDER]
    spans.append(_span('reference_renderer_setup', at('scratch_registration_end'), at('stage_enter', stage='video')))
    stages = {}
    for stage in STAGES:
        markers = {marker: event(marker, stage=stage) for _, *markers in CHILD_PHASES for marker in markers}
        for name in ('first_observed_positive_progress', 'child_exit_signal_observed'):
            markers[name] = event(name, stage=stage, optional=True)
        for step, start, end in CHILD_PHASES:
            spans.append(_span(step, _delta(submit, markers[start]['ns']), _delta(submit, markers[end]['ns']), stage))
        stages[stage] = _stage_details(markers, submit)
        if stage == 'segment-mux':
            spans.extend((
                _span('segment_finalize', at('child_wait_return', stage=stage), at('final_mux_setup_begin')),
                _span('final_mux_setup', at('final_mux_setup_begin'), at('stage_enter', stage='final-mux')),
            ))
    spans.extend(_span(step, clock_at(start), clock_at(end)) for step, start, end in AFTER_MUX)
    waterfall, assigned, unassigned = _waterfall(spans, durable)

    start_call, start_return = at('worker_start_call'), at('worker_start_return')
    worker_enter = at('worker_enter')
    remember_begin, remember_end = at('remember_export_folder_begin'), at('remember_export_folder_end')
    request_returned = at('request_returned')
    _delta(start_return, remember_begin)
    _delta(remember_end, request_returned)
    inclusive = dict(
        request_through_admission_ns=_delta(at('request_received'), at('admitted')),
        initial_receipt_ns=_delta(at('receipt_start_begin'), at('receipt_start_end')),
        thread_start_call_ns=_delta(start_call, start_return),
        http_request_handling_ns=_delta(at('request_received'), request_returned),
        remember_export_folder_ns=_delta(remember_begin, remember_end),
        request_worker_overlap_ns=max(0, min(request_returned, durable) - worker_enter),
        remember_folder_worker_overlap_ns=max(0, min(remember_end, durable) - max(remember_begin, worker_enter)),
        worker_enter_relative_to_thread_start_return_ns=worker_enter - start_return,
        post_to_final_mux_create_return_ns=at('create_process_return', stage='final-mux'),
        post_to_staged_file_complete_ns=at('staged_file_complete'),
        publish_from_staged_file_ns=_delta(at('staged_file_complete'), at('atomic_publish_end')),
        terminal_status_call_ns=_delta(at('terminal_status_begin'), at('terminal_status_return')),
        terminal_status_return_relative_to_durable_ns=_delta(durable, at('terminal_status_return')),
    )
    closure = durable - assigned - unassigned
    if closure != 0:
        raise ValueError('Nanosecond waterfall did not close')
    return dict(
        schema_version=1, job_id=job_id, host_pid=trace_json_document['host_pid'],
        timebase='Windows QPC perf_counter_ns relative to client POST',
        post_to_durable_ns=durable, durable_to_observed_ns=observation_delay, post_to_observed_ns=observed,
        waterfall=waterfall, assigned_ns=assigned, unassigned_ns=unassigned, closure_error_ns=closure,
        stages=stages, inclusive=inclusive, timeline=_timeline(events, submit, client),
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('trace', type=Path)
    parser.add_argument('measurement', type=Path)
    args = parser.parse_args()
    print(json.dumps(analyze(json.loads(args.trace.read_bytes()), json.loads(args.measurement.read_bytes())), indent=2))


if __name__ == '__main__':
    main()

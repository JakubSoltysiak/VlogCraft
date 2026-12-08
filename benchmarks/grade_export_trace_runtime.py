"""In-memory trace used only by the disposable grading diagnostic builds."""
import atexit
from collections import deque
import json
import logging
import os
from pathlib import Path
import sys
import threading
import time


DIRECTORY = os.environ.get('VLOGCRAFT_GRADE_EXPORT_TRACE_DIR')
_TRACES = deque(maxlen=32)
_LOCAL = threading.local()


def request_clock(path):
    if DIRECTORY and path == '/api/export':
        return time.perf_counter_ns()
    return None


def scope():
    return getattr(_LOCAL, 'scope', None) if DIRECTORY else None


def mark_at(context, event, ns=None, **fields):
    if context is None:
        return
    if ns is None:
        ns = time.perf_counter_ns()
    trace, stage, segment = context
    events = trace['events']
    if len(events) == events.maxlen:
        trace['truncated'] = True
        return
    events.append(dict(event=event, ns=ns, stage=stage, segment=segment, **fields))


def mark(event, **fields):
    mark_at(scope(), event, **fields)


def begin(request_ns, data):
    if request_ns is None or data.get('delivery', 'render') != 'render':
        return
    trace = dict(job_id=None, truncated=False, events=deque(maxlen=512))
    _TRACES.append(trace)
    _LOCAL.scope = (trace, None, None)
    mark_at(_LOCAL.scope, 'request_received', request_ns)


def finish_request(request_ns):
    if request_ns is not None:
        mark('request_returned')
        _LOCAL.scope = None


def bind(job_id):
    context = scope()
    if context is not None:
        context[0]['job_id'] = job_id
        mark_at(context, 'receipt_id_allocated')


def worker_enter(job_id):
    if not DIRECTORY or job_id is None:
        return
    for trace in reversed(tuple(_TRACES)):
        if trace['job_id'] == job_id:
            _LOCAL.scope = (trace, None, None)
            mark('worker_enter')
            return


def stage(name, index):
    context = scope()
    if context is not None:
        _LOCAL.scope = (context[0], name, index)
        mark('stage_enter')


def mark_positive_progress(context, fields, child_pid):
    """Report the first buffered FFmpeg progress record with positive work."""
    if context is None:
        return False

    def integer(key):
        try:
            return int(fields.get(key, b'0'))
        except ValueError:
            return 0

    frame, out_time_us = integer(b'frame'), integer(b'out_time_us')
    positive = frame > 0 if context[1] == 'video' else frame > 0 or out_time_us > 0
    if positive:
        mark_at(context, 'first_observed_positive_progress', child_pid=child_pid,
                frame=frame, out_time_us=out_time_us)
    return positive


def _dump():
    if not _TRACES:
        return
    destination = Path(DIRECTORY) / f'export-trace-{os.getpid()}.json'
    traces = [dict(trace, events=sorted(trace['events'], key=lambda event: event['ns']))
              for trace in _TRACES]
    result = dict(schema_version=1, host_pid=os.getpid(), platform=sys.platform,
                  python=sys.version.split()[0], clock='time.perf_counter_ns',
                  clock_info=vars(time.get_clock_info('perf_counter')), traces=traces)
    try:
        with destination.open('x', encoding='utf8') as output:
            json.dump(result, output, indent=2)
            output.write('\n')
    except OSError:
        logging.exception('Saving grading export diagnostic trace')


if DIRECTORY:
    atexit.register(_dump)

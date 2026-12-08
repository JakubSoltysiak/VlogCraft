from difflib import SequenceMatcher
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from benchmarks import grade_export_trace


ROOT = Path(__file__).resolve().parents[1]
RUNTIME = ROOT / 'benchmarks' / grade_export_trace.HELPER
ENABLE_TRACING = 'VLOGCRAFT_GRADE_EXPORT_TRACE_DIR'


class GradeExportTraceTests(unittest.TestCase):
    def test_patch_preserves_original_application_statements(self):
        patched = grade_export_trace.render_patch(ROOT)
        self.assertEqual(patched[ROOT / grade_export_trace.HELPER], RUNTIME.read_bytes())
        for name in grade_export_trace.HOOKS:
            path = ROOT / name
            original = path.read_bytes()
            before = original.splitlines(keepends=True)
            after = patched[path].splitlines(keepends=True)
            with self.subTest(filename=name):
                edits = SequenceMatcher(a=before, b=after, autojunk=False).get_opcodes()
                self.assertIn('insert', {edit[0] for edit in edits})
                self.assertLessEqual({edit[0] for edit in edits}, {'equal', 'insert'})

    def test_opt_in_trace_correlates_request_worker_and_owned_child(self):
        script = """
import os
from pathlib import Path
from threading import Thread
import grade_export_trace_runtime as trace

request_ns = trace.request_clock('/api/export')
trace.begin(request_ns, {})
trace.bind('test-job')

def export():
    trace.worker_enter('test-job')
    trace.stage('video', 1)
    context = trace.scope()
    trace.mark('command_ready')
    assert not trace.mark_positive_progress(context, {b'frame': b'N/A', b'out_time_us': b'600'}, 42)
    assert trace.mark_positive_progress(context, {b'frame': b'2', b'out_time_us': b'2000'}, 42)
    trace.stage('audio', 1)
    trace.mark_at(context, 'child_exit_signal_observed', child_pid=42)
    trace.mark('status_write_end', state='done')

worker = Thread(target=export)
worker.start()
worker.join()
trace.finish_request(request_ns)
assert not list(Path(os.environ['VLOGCRAFT_GRADE_EXPORT_TRACE_DIR']).iterdir())
print(os.getpid())
"""
        with tempfile.TemporaryDirectory() as temporary:
            results = Path(temporary)
            env = dict(os.environ, **{ENABLE_TRACING: temporary})
            process = subprocess.run([sys.executable, '-c', script], cwd=RUNTIME.parent,
                                     env=env, capture_output=True, text=True, check=True, timeout=15)
            pid = int(process.stdout.strip())
            report, = results.iterdir()
            self.assertEqual(report.name, f'export-trace-{pid}.json')
            payload = json.loads(report.read_bytes())

        self.assertEqual(payload['host_pid'], pid)
        self.assertEqual(payload['clock'], 'time.perf_counter_ns')
        job, = payload['traces']
        self.assertEqual(job['job_id'], 'test-job')
        self.assertFalse(job['truncated'])
        events = job['events']
        self.assertEqual([event['ns'] for event in events], sorted(event['ns'] for event in events))
        self.assertEqual([event['event'] for event in events], [
            'request_received', 'receipt_id_allocated', 'worker_enter', 'stage_enter',
            'command_ready', 'first_observed_positive_progress', 'stage_enter',
            'child_exit_signal_observed', 'status_write_end', 'request_returned',
        ])
        self.assertEqual((events[5]['stage'], events[5]['segment'], events[5]['frame']), ('video', 1, 2))
        self.assertEqual((events[7]['stage'], events[7]['child_pid']), ('video', 42))
        self.assertEqual(events[8]['state'], 'done')

    def test_trace_disabled_without_environment_variable(self):
        script = """
import grade_export_trace_runtime as trace
assert trace.request_clock('/api/export') is None
trace.begin(None, {})
trace.worker_enter('test-job')
assert trace.scope() is None
"""
        env = os.environ.copy()
        env.pop(ENABLE_TRACING, None)
        subprocess.run([sys.executable, '-c', script], cwd=RUNTIME.parent, env=env,
                       check=True, timeout=15)

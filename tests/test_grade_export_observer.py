import json
from pathlib import Path
import subprocess
import sys
import time
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'benchmarks'))
import grade_export_observer as observer
from owned_process import ProcessScope


class GradeExportObserverTests(unittest.TestCase):
    def test_instrumented_ffmpeg_commands_have_distinct_legacy_stages(self):
        prefix = ['ffmpeg', '-progress', 'pipe:1']
        scratch = r'C:\disposable QA\.vlogcraft_0123456789abcdef0123456789abcdef'
        commands = (
            (['-an', '-c:v', 'libx264'], 'segment_00000_video.mov', 'video', 0),
            (['-vn', '-c:a', 'pcm_s16le'], 'segment_00000_audio.wav', 'pcm', 0),
            (['-c:v', 'copy', '-c:a', 'copy'], 'segment_00000.mov', 'segment-mux', 0),
            (['-f', 'concat', '-c:v', 'copy', '-c:a', 'aac'], 'delivery.partial.mp4', 'final-mux', None),
        )
        for flags, file, stage, index in commands:
            with self.subTest(stage=stage):
                command = observer._classify([*prefix, *flags, scratch+'\\'+file])
                self.assertEqual((command.stage, command.segment), (stage, index))
                self.assertEqual(command.scratch, observer._windows_path(scratch))
        self.assertIsNone(observer._classify(['ffmpeg', '-an', scratch+r'\segment_00000_video.mov']))
        self.assertIsNone(observer._classify([*prefix, '-an', r'C:\preview\segment_00000_video.mov']))
        self.assertIsNone(observer._classify([*prefix, '-c:v', 'libx264', scratch+r'\delivery.partial.mp4']))

    def test_clock_mapping_reports_a_changed_clock_as_unusable(self):
        start = observer._ClockMark(1_000_000_000, 10_000, 10_010)
        end = observer._ClockMark(2_000_000_000, 1_000_010_000, 1_000_010_010)
        self.assertEqual(observer._ClockAlignment(start, end).qpc(15_000_000), 500_010_005)
        jumped = observer._ClockMark(2_010_000_000, end.before_ns, end.after_ns)
        self.assertIsNone(observer._ClockAlignment(start, jumped).qpc(15_000_000))

    @unittest.skipUnless(sys.platform == 'win32', 'Windows job completion packets')
    def test_owned_nested_child_lifetime_and_submission_overlap(self):
        watch = observer.GradeExportObserver()
        # A Windows venv launcher spawns an extra interpreter. Start the base
        # executable directly so the test owns exactly the two intended PIDs.
        python = sys._base_executable
        with patch.object(observer, '_MEDIA_IMAGES', {Path(python).name.lower()}):
            with ProcessScope() as outside, ProcessScope() as owned, watch.attach(owned):
                unrelated = outside.launch([python, '-c', 'import time; time.sleep(20)'])
                helper = (
                    'import sys; '
                    'from worker_process import popen; '
                    'from subprocess import PIPE, CREATE_NO_WINDOW; '
                    'child = popen([sys.executable, "-c", "import sys; sys.stdin.readline()"], '
                    'stdin=PIPE, creationflags=CREATE_NO_WINDOW); '
                    'print(child.pid, flush=True); '
                    'sys.stdin.readline(); '
                    'child.communicate(b"done\\n", timeout=5)'
                )
                worker = owned.launch([python, '-c', helper], cwd=ROOT, stdin=subprocess.PIPE,
                                      stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                try:
                    nested_pid = int(worker.stdout.readline())
                    submitted = time.perf_counter_ns()
                    worker.communicate(b'done\n', timeout=10)
                    completed = time.perf_counter_ns()
                finally:
                    unrelated.terminate()
                    unrelated.wait(timeout=5)

        trace = watch.export_trace(job_id='test-job', output=ROOT/'output.mp4',
                                   submitted_ns=submitted, completed_ns=completed)
        json.dumps(trace)
        self.assertIsNone(trace['observer_error'])
        self.assertTrue(trace['clock']['qpc_alignment_usable'])
        self.assertFalse(trace['fixture_stage_capture_complete'])
        self.assertEqual({row['pid'] for row in trace['media_active_at_submission']}, {worker.pid, nested_pid}, trace)
        for row in trace['media_active_at_submission']:
            self.assertLess(row['created_from_submission_ns'], 0)
            self.assertGreaterEqual(row['exited_from_submission_ns'], 0)
            self.assertGreater(row['lifetime_ns'], 0)
        self.assertIsNone(trace['first_positive_ffmpeg_progress_from_submission_ns'])


if __name__ == '__main__':
    unittest.main()

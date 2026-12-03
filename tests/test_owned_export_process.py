import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import psutil


@unittest.skipUnless(os.name == 'nt', 'Requires Windows job objects')
class OwnedExportProcessTests(unittest.TestCase):
    def assert_reaped(self, pids):
        children = []
        for pid in pids:
            try:
                children.append(psutil.Process(pid))
            except psutil.NoSuchProcess:
                pass
        self.assertEqual(psutil.wait_procs(children, timeout=3)[1], [])

    def test_owner_exit_ends_enrolled_command_and_its_descendant(self):
        supervisor = """
import os, sys, tempfile
from windows_export_process import launch
with tempfile.TemporaryFile() as errors, launch([sys.executable, '-c', sys.argv[1]], os.getcwd(), errors) as child:
    print(child.pid, child.stdout.readline().decode().strip(), flush=True)
    os._exit(47)
"""
        child = """
import subprocess, sys, time
grandchild = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(20)'])
print(grandchild.pid, flush=True)
time.sleep(20)
"""
        with subprocess.Popen([sys.executable, '-c', supervisor, child], stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, creationflags=subprocess.CREATE_NO_WINDOW) as owner:
            output, errors = owner.communicate(timeout=10)
        self.assertEqual(owner.returncode, 47, errors)
        pids = list(map(int, output.split()))
        self.assertEqual(len(set(pids)), 2)
        self.assert_reaped(pids)

    def test_owner_exit_before_worker_registration_reaps_the_created_process(self):
        script = """
import os, subprocess, sys
from worker_process import popen
import windows_export_process as windows

create = windows.create_process
def exit_at_creation(*args):
    result = create(*args)
    if not result:
        raise OSError('fixture CreateProcessW failed')
    print(args[-1]._obj.pid, flush=True)
    os._exit(47)

windows.create_process = exit_at_creation
popen([sys.executable, '-c', 'import time; time.sleep(20)'],
      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
      creationflags=subprocess.CREATE_NO_WINDOW)
"""
        owner = subprocess.run([sys.executable, '-c', script], capture_output=True, timeout=10,
                               creationflags=subprocess.CREATE_NO_WINDOW)
        self.assertEqual(owner.returncode, 47, owner.stderr)
        self.assert_reaped([int(owner.stdout)])

    def test_wait_timeout_cancels_the_whole_worker_tree_and_drains_its_pipes(self):
        from worker_process import run

        child = """
import os, subprocess, sys, time
descendant = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(20)'])
print(os.getpid(), descendant.pid, flush=True)
print('worker diagnostic', file=sys.stderr, flush=True)
time.sleep(20)
"""
        with self.assertRaises(subprocess.TimeoutExpired) as timed_out:
            run([sys.executable, '-c', child], capture_output=True, timeout=3,
                creationflags=subprocess.CREATE_NO_WINDOW)
        pids = list(map(int, timed_out.exception.stdout.split()))
        self.assertEqual(len(set(pids)), 2)
        self.assert_reaped(pids)
        self.assertIn(b'worker diagnostic', timed_out.exception.stderr)

    def test_normal_worker_exit_releases_a_descendant_holding_the_output_pipe(self):
        from worker_process import run

        child = """
import subprocess, sys
descendant = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(20)'],
                              close_fds=False)
print(descendant.pid, flush=True)
"""
        completed = run([sys.executable, '-c', child], capture_output=True, timeout=5,
                        check=True, creationflags=subprocess.CREATE_NO_WINDOW)
        self.assert_reaped([int(completed.stdout)])

    def test_worker_preserves_clock_input_status_output_and_unicode_environment(self):
        from worker_process import popen

        child = """
import os, sys
command = sys.stdin.readline().strip()
print(os.environ['VLOGCRAFT_TEST_WORKER'], os.path.basename(os.getcwd()), command)
print('worker diagnostic', file=sys.stderr)
"""
        with tempfile.TemporaryDirectory(prefix='żółty worker ') as work:
            with popen([sys.executable, '-X', 'utf8', '-c', child], cwd=work,
                       env={**os.environ, 'VLOGCRAFT_TEST_WORKER': 'język'},
                       stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                       encoding='utf8', creationflags=subprocess.CREATE_NO_WINDOW) as process:
                output, errors = process.communicate('CLOCK 123456 1 4\n', timeout=10)
            self.assertEqual(process.returncode, 0, errors)
            self.assertEqual(output, f'język {Path(work).name} CLOCK 123456 1 4\n')
            self.assertEqual(errors, 'worker diagnostic\n')

    def test_job_configuration_failure_prevents_uncontained_launch(self):
        import ctypes as ct
        import windows_export_process as windows
        from worker_process import popen

        def deny_allocation(*args):
            ct.set_last_error(8)  # ERROR_NOT_ENOUGH_MEMORY
            return False

        with patch.object(windows, 'set_limits', side_effect=deny_allocation), \
             patch.object(windows, 'create_process') as create:
            with self.assertRaises(OSError) as failure:
                popen([sys.executable, '-c', 'pass'], stdout=subprocess.PIPE,
                      creationflags=subprocess.CREATE_NO_WINDOW)
            self.assertEqual(failure.exception.winerror, 8)
            create.assert_not_called()

    def test_ffmpeg_progress_pipe_and_error_file_with_unicode_and_spaces(self):
        from windows_export_process import launch
        with tempfile.TemporaryDirectory() as work, tempfile.TemporaryFile() as errors:
            target = Path(work) / 'tęst audio.wav'
            command = ['ffmpeg', '-v', 'error', '-nostdin', '-progress', 'pipe:1',
                       '-f', 'lavfi', '-i', 'anullsrc=r=48000', '-t', '0.1', str(target)]
            with launch(command, work, errors) as process:
                progress = process.stdout.read()
                code = process.wait()
            errors.seek(0)
            self.assertEqual(code, 0, errors.read())
            self.assertIn(b'progress=end', progress)
            self.assertGreater(target.stat().st_size, 44)

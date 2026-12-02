import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import psutil


@unittest.skipUnless(os.name == 'nt', 'Requires Windows job objects')
class OwnedExportProcessTests(unittest.TestCase):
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
        survivors = []
        for pid in pids:
            try:
                survivors.append(psutil.Process(pid))
            except psutil.NoSuchProcess:
                pass
        self.assertEqual(psutil.wait_procs(survivors, timeout=3)[1], [])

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

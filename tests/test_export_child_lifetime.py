"""Inject a cancellation in the interval between child creation and publication to the watchdog."""
from pathlib import Path
import subprocess
import sys
import tempfile
from threading import Event
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from native_project_render import NativeFailure, ProjectVideo


class ExportChildLifetimeTests(unittest.TestCase):
    def test_cancel_during_launch_reaps_the_newly_owned_muxer(self):
        with tempfile.TemporaryDirectory() as directory:
            work = Path(directory)
            cancelled = Event()
            popen = subprocess.Popen
            children = []
            program = SimpleNamespace(spans=[])
            with ProjectVideo(program, work, Path(sys.executable), None, 12, cancelled.is_set, 'test', None) as video:
                def launch_then_cancel(command, **kwargs):
                    process = popen(command, **kwargs)
                    children.append(process)
                    cancelled.set()
                    video.thread.join(timeout=3)
                    self.assertFalse(video.thread.is_alive())
                    return process
                command = [sys.executable, '-c', "import time; from pathlib import Path; time.sleep(1); Path('late-write').touch()"]
                with patch('native_project_render.subprocess.Popen', side_effect=launch_then_cancel):
                    with self.assertRaisesRegex(NativeFailure, 'cancelled'):
                        video.run(command, work)
                self.assertIsNone(video.active)
                self.assertFalse((work / 'late-write').exists())
                self.assertTrue(all(child.poll() is not None for child in children))

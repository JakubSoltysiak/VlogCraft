"""Exercise overlapping native start, recovery stop and replacement using real child pipes."""
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

from native_playback import Controller


class NativeLifecycleTests(unittest.TestCase):
    def exercise(self, replacement):
        state = {'assets': [], 'tracks': []}
        entered, resume = threading.Event(), threading.Event()
        errors, workers = [], []
        popen = subprocess.Popen
        child = "import sys\nfor line in sys.stdin:\n if line.strip() == 'CLOSE': break"
        def compile_plan(snapshot, width):
            if width == 640:
                entered.set()
                if not resume.wait(5):
                    raise TimeoutError('The test did not release the older plan')
            return {'text': str(width)}
        def launch(command, **kwargs):
            process = popen([sys.executable, '-u', '-c', child], **kwargs)
            workers.append(process)
            return process
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            controller = Controller(None, root, root)
            def start_old():
                try:
                    controller.start(state, {'width':640, 'rect':{}})
                except Exception as error:
                    errors.append(error)
            old = threading.Thread(target=start_old)
            with patch('native_plan.compile_plan', side_effect=compile_plan), \
                    patch.object(controller, 'runtime', return_value=(Path(sys.executable), root)), \
                    patch.object(controller, '_panel', return_value=0), \
                    patch('native_playback.subprocess.Popen', side_effect=launch):
                old.start()
                try:
                    self.assertTrue(entered.wait(5))
                    if replacement:
                        new = controller.start(state, {'width':960, 'rect':{}})
                        current = controller.process
                    else:
                        controller.stop()
                    resume.set()
                    old.join(5)
                    self.assertFalse(old.is_alive())
                    self.assertEqual(len(workers), int(replacement), 'A superseded plan launched a native worker')
                    self.assertEqual(len(errors), 1)
                    self.assertIsInstance(errors[0], ValueError)
                    if replacement:
                        self.assertIs(controller.process, current)
                        self.assertEqual(controller.status()['generation'], new['generation'])
                        self.assertEqual((controller.cache/'sequence.plan').read_text(), '960')
                    else:
                        self.assertIsNone(controller.snapshot)
                    controller.close()
                    self.assertTrue(all(worker.poll() is not None for worker in workers))
                finally:
                    resume.set()
                    old.join(5)
                    controller.close()
                    # Preserve the control's failure while cleaning any displaced worker.
                    for worker in workers:
                        if worker.poll() is None:
                            worker.kill()
                        worker.wait(timeout=5)
                        worker.stdin.close()
                        worker.stdout.close()

    def test_recovery_stop_invalidates_an_inflight_start(self):
        self.exercise(False)

    def test_latest_start_owns_the_only_worker_and_plan(self):
        self.exercise(True)

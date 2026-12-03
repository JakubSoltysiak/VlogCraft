"""Compare job-aware and standard subprocess handle lifetimes on an idle Windows host."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import time

import psutil

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import worker_process


def cycle(launch):
    child_args = [sys.executable, '-c', "import sys; print('ready', flush=True); sys.stdin.readline()"]
    for cancel in (False, True):
        with launch(child_args, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE, creationflags=subprocess.CREATE_NO_WINDOW) as child:
            if child.stdout.readline().rstrip(b'\r\n') != b'ready':
                raise RuntimeError('Worker did not become ready')
            if cancel:
                child.terminate()
            child.communicate(input=None if cancel else b'close\n', timeout=5)
            if (child.returncode == 0) == cancel:
                raise RuntimeError('Unexpected worker termination status')


def measure(kind, count):
    if sys.platform != 'win32' or count < 1:
        raise ValueError('This probe needs Windows and at least one cycle')
    host = psutil.Process()
    launch = worker_process.popen if kind == 'owned' else subprocess.Popen
    cycle(launch)
    time.sleep(.2)
    def snapshot():
        return dict(handles=host.num_handles(), threads=host.num_threads(), children=len(host.children()))
    baseline = snapshot()
    samples = []
    for _ in range(count):
        cycle(launch)
        samples.append(snapshot())
    deadline = time.monotonic() + 3
    settled = snapshot()
    while settled != baseline and time.monotonic() < deadline:
        time.sleep(.05)
        settled = snapshot()
    return dict(launcher=kind, cycles=count, normal_exits=count, cancellations=count, baseline=baseline,
                settled=settled, samples=samples, returned_to_baseline=baseline == settled)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('launcher', choices=('standard', 'owned'))
    parser.add_argument('--cycles', type=int, default=24)
    args = parser.parse_args()
    print(json.dumps(measure(args.launcher, args.cycles)))

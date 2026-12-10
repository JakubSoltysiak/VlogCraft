"""Measure the ordinary six-picture UHD video stage, including the actual encoder.

Use the frozen project.json from a completed job. Local results contain image
hashes, so retain them beside the private fixture. Compare stages separately.
"""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import time

import psutil


def measure(repo, project, dest, mode):
    sys.path.insert(0, str(repo))
    import hdr_render
    import timing
    # A completed export's frozen project.json is the normalized render
    # recipe. Its clip positions already use timeline seconds.
    state = json.loads(project.read_bytes())
    if any('timing' in clip for track in state['tracks'] for clip in track['clips']):
        state = timing.decode(state)
    assert timing.rate(state['output']['fps']) == 60
    assert (state['output']['width'], state['output']['height']) == (3840, 2160)
    dest.mkdir(parents=True, exist_ok=False)
    output = dest / 'video.mp4'
    started = time.perf_counter()
    cmd = hdr_render.command(state, 0, 6 / 60, output, dest)
    prepared = time.perf_counter() - started
    if mode == 'raster':
        cmd = cmd[:cmd.index('-map') + 2] + [
            '-an', '-frames:v', '6', '-fps_mode', 'passthrough',
            '-enc_time_base', 'filter', '-threads', '1', '-c:v', 'rawvideo',
            '-f', 'framehash', '-hash', 'sha256', '-']
    started = time.perf_counter()
    with (dest / 'stdout').open('wb') as out, (dest / 'stderr').open('wb') as err:
        with subprocess.Popen(cmd, cwd=dest, stdout=out, stderr=err) as child:
            proc = psutil.Process(child.pid)
            cpu = peak = 0.
            while True:
                try:
                    t = proc.cpu_times()
                    cpu = max(cpu, t.user + t.system)
                    peak = max(peak, proc.memory_info().private / 2**20)
                except psutil.NoSuchProcess:
                    break
                try:
                    child.wait(timeout=.1)
                    break
                except subprocess.TimeoutExpired:
                    if time.perf_counter() - started > 240:
                        child.kill()
                        raise TimeoutError('Six-picture stage timed out')
            if child.wait() != 0:
                raise RuntimeError(f'{mode} failed; see private stderr')
    duration = time.perf_counter() - started
    if mode == 'raster':
        rows = [line for line in (dest / 'stdout').read_bytes().splitlines()
                if line.startswith(b'#tb ') or (line and not line.startswith(b'#'))]
        assert len(rows) == 7
        witness = hashlib.sha256(b'\n'.join(rows)).hexdigest()
    else:
        verify = ['ffmpeg', '-v', 'error', '-i', str(output), '-map', '0:v:0',
                  '-pix_fmt', 'yuv420p10le', '-fps_mode', 'passthrough', '-f', 'hash', '-hash', 'sha256', '-']
        witness = subprocess.check_output(verify, cwd=dest).decode().strip().split('=')[-1]
    result = dict(mode=mode, prepare_seconds=prepared, process_seconds=duration,
                  cpu_seconds_sampled=cpu, peak_private_mib=peak, witness=witness)
    (dest / 'stage.private.json').write_text(json.dumps(result), encoding='utf8')
    print(mode, round(duration, 3), flush=True)


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    for key in ('repo', 'project', 'dest'):
        p.add_argument(key, type=Path)
    p.add_argument('mode', choices=('raster', 'encode'))
    a = p.parse_args()
    measure(a.repo.resolve(), a.project.resolve(), a.dest.resolve(), a.mode)

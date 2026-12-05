"""Measure cold and cached programme preparation on a generated, bounded fixture."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time

import psutil

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from test_mastering_delivery import fixture
import mastering_dsp
import timing


def measure(root):
    state=fixture(root)
    fps=timing.rate(state['output']['fps'])
    endpoint=mastering_dsp.bounds(state)
    rows=[]
    for label,first,last in [('cold-window',0,timing.sample_at(240,fps)),
                            ('seek-window',timing.sample_at(107,fps),timing.sample_at(251,fps)),
                            ('full',0,endpoint)]:
        started=time.perf_counter()
        command=mastering_dsp.command(state,first,last,root/(label+'.wav'),graph_path=root/(label+'.ffgraph'))
        prepared=time.perf_counter()
        with subprocess.Popen(command,stdin=subprocess.DEVNULL,stderr=subprocess.PIPE) as run:
            owned=psutil.Process(run.pid)
            peak=0
            while run.poll() is None:
                try:
                    memory=owned.memory_info()
                    peak=max(peak,getattr(memory,'peak_wset',memory.rss))
                except psutil.NoSuchProcess:
                    break
                time.sleep(.005)
            if run.returncode:
                raise RuntimeError(run.stderr.read().decode(errors='replace')[-1000:])
        duration=time.perf_counter()-started
        rows.append(dict(operation=label,samples=last-first,prepare_ms=round((prepared-started)*1000,1),
                         elapsed_ms=round(duration*1000,1),realtime_multiple=round((last-first)/48000/duration,2),
                         ffmpeg_peak_working_set_mib=round(peak/2**20,2)))
    return rows


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('report',type=Path)
    args=parser.parse_args()
    with tempfile.TemporaryDirectory() as directory:
        rows=measure(Path(directory))
    args.report.write_text(json.dumps(rows,indent=2),encoding='utf-8')
    print(json.dumps(rows))

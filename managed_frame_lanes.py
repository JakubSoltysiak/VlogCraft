"""Bounded whole-picture scheduling for the ordinary managed FFmpeg renderer."""
from functools import lru_cache
import os
from pathlib import Path
import shutil
import subprocess

import worker_process


def graph(graphs, stream, cadence, operations, count, fps, label):
    """Return a linear input chain with the original integer frame clock.

    Admission is restricted to the opaque contained path. Its compositor
    already repeats the final source picture if a clip outlasts its media.
    Two drain frames ensure the connected FFmpeg graphs hand off the final
    real picture at EOF. Neither can appear after the authored clip endpoint.
    """
    graphs.append(f"[{stream}:v]{cadence}trim=end_frame={count},tpad=stop={count+2}:stop_mode=clone,trim=end_frame={count+2},"
                  f"select=n=2:e='mod(n,2)+1'[{label}a][{label}b]")
    for suffix in 'ab':
        graphs.append(f'[{label}{suffix}]{operations}[{label}{suffix}done]')
    return (f'[{label}adone][{label}bdone]interleave=nb_inputs=2:duration=longest,'
            f'settb=expr={fps.denominator}/{fps.numerator},setpts=N,fps={fps}:start_time=0:round=up,trim=end_frame={count}')


@lru_cache(maxsize=3)
def _qualified(executable, size, modified):
    from fractions import Fraction
    base=[executable,'-hide_banner','-nostdin','-v','error','-filter_complex_threads','2',
          '-f','lavfi','-i','testsrc2=s=64x32:r=30000/1001:d=0.4']
    end=['-map','[out]','-an','-frames:v','7','-fps_mode','passthrough',
         '-threads','1','-c:v','rawvideo','-f','framehash','-hash','sha256','-']
    # A GUI parent has no console to inherit. Without this flag the default
    # terminal may keep a window for each short-lived capability probe even
    # after its FFmpeg process and the editor's Windows Job have both exited.
    quiet = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
    try:
        version=worker_process.run([executable,'-version'],capture_output=True,timeout=4,check=True,creationflags=quiet)
        if not version.stdout.startswith(b'ffmpeg version 9.0.2-'):return False
        graphs=[]
        out=graph(graphs,0,'fps=30000/1001:start_time=0:round=up,','null',7,Fraction(30000,1001),'vc')
        def witness(filters):
            options=[x for f in filters for x in ('-filter_complex',f)]
            result=worker_process.run(base+options+end,capture_output=True,timeout=5,check=True,creationflags=quiet)
            return [line for line in result.stdout.splitlines() if not line.startswith(b'#')]
        reference=witness(['[0:v]fps=30000/1001:start_time=0:round=up,trim=end_frame=7[out]'])
        return len(reference)==7 and witness([*graphs,out+'[out]'])==reference
    except (OSError,ValueError,subprocess.SubprocessError):
        return False


def admitted(asset, profile, source, canvas, count):
    if (os.environ.get('VLOGCRAFT_SERIAL_INPUT_COLOR')=='1' or (os.cpu_count() or 1)<4 or count<6 or
            profile!='pq2020' or asset.get('pixelFormat')!='yuv420p10le' or
            not 1920*1080<=source[0]*source[1]<=4096*2160 or canvas[0]*canvas[1]>960*540):
        return False
    path=shutil.which('ffmpeg')
    if not path:return False
    try:s=Path(path).stat()
    except OSError:return False
    return _qualified(path,s.st_size,s.st_mtime_ns)

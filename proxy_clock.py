"""Verify a proxy on the source presentation timeline with bounded packet buffering."""
from contextlib import contextmanager
from fractions import Fraction
import heapq
from itertools import zip_longest
import json
import subprocess
import worker_process


FLAGS = getattr(subprocess,'CREATE_NO_WINDOW',0)


def stream_clock(path):
    info = json.loads(worker_process.run([
        'ffprobe','-v','error','-select_streams','v:0','-show_entries',
        'stream=time_base:format=start_time','-of','json',str(path)],stdout=subprocess.PIPE,check=True,creationflags=FLAGS).stdout)
    stream, = info['streams']
    return Fraction(stream['time_base']),Fraction(info['format'].get('start_time','0'))


@contextmanager
def presentation_ticks(path, cancelled):
    command = ['ffprobe','-v','error','-select_streams','v:0','-show_entries','packet=pts',
               '-of','csv=p=0',str(path)]
    with worker_process.popen(command,stdout=subprocess.PIPE,stdin=subprocess.DEVNULL,creationflags=FLAGS) as reader:
        def ordered():
            heap = []
            for line in reader.stdout:
                if cancelled():
                    raise RuntimeError('Proxy cancelled')
                token = line.strip().split(b',',1)[0]
                if not token:  # ffprobe may add a blank line after packet side data
                    continue
                heapq.heappush(heap,int(token))
                if len(heap)>32:
                    yield heapq.heappop(heap)
            while heap:
                yield heapq.heappop(heap)
            if reader.wait():
                raise ValueError('Could not verify proxy picture timestamps.')
        try:
            yield ordered()
        finally:
            if reader.poll() is None:
                reader.kill()
            reader.stdout.close()


def verify(source, proxy, cancelled):
    source_base,source_origin = stream_clock(source)
    proxy_base,proxy_origin = stream_clock(proxy)
    previous = None
    with presentation_ticks(source,cancelled) as original,presentation_ticks(proxy,cancelled) as encoded:
        for left,right in zip_longest(original,encoded):
            if (left is None or right is None or (previous is not None and left<=previous)
                    or left*source_base-source_origin != right*proxy_base-proxy_origin):
                raise ValueError('Proxy picture timestamps differ from the original. Original media is available.')
            previous = left
    if previous is None:
        raise ValueError('Proxy has no verifiable pictures.')


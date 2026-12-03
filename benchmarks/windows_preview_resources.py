"""Measure repeated prepare, seek and stop operations on one offline installed editor."""
import argparse
import ctypes
from ctypes import wintypes
import json
from pathlib import Path
import shutil
import time

import psutil

from native_playback import SETUP
from windows_session import session


class PerformanceInformation(ctypes.Structure):
    _fields_ = [('cb', wintypes.DWORD), *[(name, ctypes.c_size_t) for name in
                ('CommitTotal', 'CommitLimit', 'CommitPeak', 'PhysicalTotal', 'PhysicalAvailable',
                 'SystemCache', 'KernelTotal', 'KernelPaged', 'KernelNonpaged', 'PageSize')],
                *[(name, wintypes.DWORD) for name in ('HandleCount', 'ProcessCount', 'ThreadCount')]]


def snapshot(pid, results):
    stats = PerformanceInformation()
    stats.cb = ctypes.sizeof(stats)
    if not ctypes.windll.psapi.GetPerformanceInfo(ctypes.byref(stats), stats.cb):
        raise ctypes.WinError()
    host = psutil.Process(pid)
    children = host.children(recursive=True)
    private = handles = threads = media_children = 0
    for process in [host, *children]:
        try:
            with process.oneshot():
                private += process.memory_info().private
                handles += process.num_handles()
                threads += process.num_threads()
                media_children += process.name().lower() in ('ffmpeg.exe', 'ffprobe.exe', 'vlogcraftnative.exe')
        except psutil.NoSuchProcess:
            continue
    return {'private_commit_bytes': private, 'available_system_commit_bytes':
            (stats.CommitLimit-stats.CommitTotal)*stats.PageSize, 'handles': handles, 'threads': threads,
            'children': len(children), 'media_children': media_children, 'scratch_free_bytes': shutil.disk_usage(results).free}


def qualify(exe, media, results, count=3, play=False):
    if count < 1:
        raise ValueError('The cycle count must be positive')
    results = results.resolve()
    results.mkdir(parents=True, exist_ok=False)
    cycles = []
    with session(exe, results, offline=True) as (page, host, _, errors):
        assets = page.evaluate("paths=>request('import','POST',{paths,autoProxy:false})",
                               [str((media/f'h264-4k60-{i}.mp4').resolve()) for i in range(3)])
        assert not assets['errors']
        page.evaluate(SETUP, {'assets':assets['assets'], 'seconds':6, 'cut':.5})
        baseline = snapshot(host.pid, results)
        for index in range(count):
            if index == 0:
                page.select_option('#playbackEngine', 'native')
            else:
                page.evaluate('nativePrepare()')
            page.wait_for_function('nativeState.prepared && nativeState.ack?.queued >= 12000', timeout=45000)
            page.evaluate('()=>nativeSeek(90)')
            page.wait_for_function('!nativeState.seeking && nativeState.ack?.queued >= 12000', timeout=30000)
            audio = None
            if play:
                page.evaluate('nativePlayPause()')
                page.wait_for_function('isPlaying && nativeState.ack?.samples >= 24000', timeout=30000)
                audio = page.evaluate('()=>({samples:nativeState.ack.samples,underruns:nativeState.ack.underruns})')
            active = snapshot(host.pid, results)
            assert active['media_children'] > 0
            start = time.monotonic()
            if play:
                page.evaluate('stopPlayback()')
            page.evaluate('nativeStop()')
            assert not page.evaluate("request('native/status')")['running']
            settled = snapshot(host.pid, results)
            while settled['media_children'] and time.monotonic()-start < 8:
                time.sleep(.1)
                settled = snapshot(host.pid, results)
            assert not settled['media_children'], 'A media process remained after stopping the preview'
            stop_ms = round(1000*(time.monotonic()-start), 3)
            time.sleep(2)
            idle = snapshot(host.pid, results)
            assert not idle['media_children'] and not errors
            cycles.append({'cycle':index+1, 'audio':audio, 'active':active, 'stop_ms':stop_ms, 'settled':idle})
    ownership = json.loads((results/'process-ownership.json').read_bytes())
    assert not ownership['remaining_owned_processes']
    (results/'resources.json').write_text(json.dumps({'baseline':baseline, 'cycles':cycles,
        'remaining_owned_processes':ownership['remaining_owned_processes']}, indent=2)+'\n')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for label in ('executable','media','results'):
        parser.add_argument(label, type=Path)
    parser.add_argument('--cycles',type=int,default=3)
    parser.add_argument('--play-before-stop',action='store_true')
    args = parser.parse_args()
    qualify(args.executable, args.media, args.results, args.cycles, args.play_before_stop)

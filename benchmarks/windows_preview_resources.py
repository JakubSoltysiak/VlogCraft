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


def process_role(process, pid):
    if process.pid == pid:
        return 'host'
    name = process.name().lower()
    if name != 'msedgewebview2.exe':
        return name if name in ('ffmpeg.exe','ffprobe.exe','vlogcraftnative.exe','conhost.exe') else 'other'
    try:
        kind = next((arg[7:] for arg in process.cmdline() if arg.startswith('--type=')), 'browser')
    except psutil.AccessDenied:
        kind = 'unknown'
    return 'webview_' + (kind if kind in ('browser','renderer','utility','gpu-process') else 'other')


def snapshot(pid, results, by_role=False):
    stats = PerformanceInformation()
    stats.cb = ctypes.sizeof(stats)
    if not ctypes.windll.psapi.GetPerformanceInfo(ctypes.byref(stats), stats.cb):
        raise ctypes.WinError()
    host = psutil.Process(pid)
    children = host.children(recursive=True)
    private = handles = threads = media_children = 0
    roles = {}
    for process in [host, *children]:
        try:
            with process.oneshot():
                mem = process.memory_info().private
                count, workers = process.num_handles(), process.num_threads()
                role = process_role(process, pid) if by_role else None
                private += mem
                handles += count
                threads += workers
                media_children += process.name().lower() in ('ffmpeg.exe', 'ffprobe.exe', 'vlogcraftnative.exe')
                if by_role:
                    group = roles.setdefault(role, {'processes':0, 'handles':0, 'threads':0, 'private_commit_bytes':0})
                    group['processes'] += 1
                    group['handles'] += count
                    group['threads'] += workers
                    group['private_commit_bytes'] += mem
        except psutil.NoSuchProcess:
            continue
    return {'private_commit_bytes': private, 'available_system_commit_bytes':
            (stats.CommitLimit-stats.CommitTotal)*stats.PageSize, 'handles': handles, 'threads': threads,
            'children': len(children), 'media_children': media_children, 'scratch_free_bytes': shutil.disk_usage(results).free,
            **({'roles':roles} if by_role else {})}


def qualify(exe, media, results, count=3, play=False, by_role=False, final_idle=0, *,
            entrypoint=None, renderer_observations=False):
    if count < 1 or final_idle < 0:
        raise ValueError('The cycle count must be positive and final idle time nonnegative')
    results = results.resolve()
    results.mkdir(parents=True, exist_ok=False)
    cycles = []
    progress_path = results/'resources.partial.json'
    with session(exe, results, offline=True, entrypoint=entrypoint) as (page, host, _, errors):
        inspector=page.context.new_cdp_session(page) if renderer_observations else None
        renderer_identities={}
        if inspector:
            page.evaluate("""() => {
                window.qaResourceCounts = {total:0, media:0, pcm:0, api:0, other:0};
                window.qaResourceObserver = new PerformanceObserver(batch => {
                    for (const entry of batch.getEntries()) {
                        const path = new URL(entry.name, location.href).pathname;
                        const group = path.startsWith('/media/') ? 'media' :
                            path.startsWith('/api/native/audio') ? 'pcm' :
                            path.startsWith('/api/') ? 'api' : 'other';
                        window.qaResourceCounts.total++;
                        window.qaResourceCounts[group]++;
                    }
                });
                window.qaResourceObserver.observe({type:'resource', buffered:true});
            }""")
        def observe_renderer():
            started=time.monotonic()
            identities=[]
            for child in psutil.Process(host.pid).children(recursive=True):
                try:
                    if process_role(child,host.pid)=='webview_renderer':
                        identity=(child.pid,child.create_time())
                        identities.append(renderer_identities.setdefault(identity,len(renderer_identities)+1))
                except psutil.NoSuchProcess:
                    continue
            return {'renderer_instances':sorted(identities), 'dom':inspector.send('Memory.getDOMCounters'),
                    'heap':inspector.send('Runtime.getHeapUsage'),
                    'resource_timing_entries':page.evaluate('window.qaResourceCounts'),
                    'measurement_ms':round(1000*(time.monotonic()-started),3)}
        assets = page.evaluate("paths=>request('import','POST',{paths,autoProxy:false})",
                               [str((media/f'h264-4k60-{i}.mp4').resolve()) for i in range(3)])
        assert not assets['errors']
        page.evaluate(SETUP, {'assets':assets['assets'], 'seconds':6, 'cut':.5})
        def measure():
            return snapshot(host.pid, results, by_role)
        baseline = measure()
        report = {'baseline':baseline, 'requested_cycles':count, 'play_before_stop':play,
                  'cycles':cycles, 'complete':False}
        progress_path.write_text(json.dumps(report, indent=2)+'\n')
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
            active = measure()
            assert active['media_children'] > 0
            start = time.monotonic()
            if play:
                page.evaluate('stopPlayback()')
            page.evaluate('nativeStop()')
            assert not page.evaluate("request('native/status')")['running']
            settled = measure()
            while settled['media_children'] and time.monotonic()-start < 8:
                time.sleep(.1)
                settled = measure()
            assert not settled['media_children'], 'A media process remained after stopping the preview'
            stop_ms = round(1000*(time.monotonic()-start), 3)
            time.sleep(2)
            idle = measure()
            assert not idle['media_children'] and not errors
            cycles.append({'cycle':index+1, 'audio':audio, 'active':active, 'stop_ms':stop_ms, 'settled':idle})
            if inspector:
                cycles[-1]['renderer']=observe_renderer()
            progress_path.write_text(json.dumps(report, indent=2)+'\n')
            if play:
                assert audio['underruns'] == 0, f'Audio underrun during cycle {index+1}'
        if final_idle:
            report['idle_after_cycles'] = []
            began = time.monotonic()
            for target in sorted({0, final_idle//2, final_idle}):
                time.sleep(max(0, target-(time.monotonic()-began)))
                sample = measure()
                report['idle_after_cycles'].append(dict(seconds=round(time.monotonic()-began,3), **sample))
                if inspector:
                    report['idle_after_cycles'][-1]['renderer']=observe_renderer()
                progress_path.write_text(json.dumps(report, indent=2)+'\n')
                assert not sample['media_children'] and not errors
        if inspector:
            page.evaluate('window.qaResourceObserver.disconnect()')
            inspector.detach()
    ownership = json.loads((results/'process-ownership.json').read_bytes())
    assert not ownership['remaining_owned_processes']
    report.update(complete=True, remaining_owned_processes=ownership['remaining_owned_processes'])
    progress_path.write_text(json.dumps(report, indent=2)+'\n')
    progress_path.replace(results/'resources.json')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for label in ('executable','media','results'):
        parser.add_argument(label, type=Path)
    parser.add_argument('--cycles',type=int,default=3)
    parser.add_argument('--play-before-stop',action='store_true')
    parser.add_argument('--by-role',action='store_true',help='Attribute memory, handles and threads to process roles')
    parser.add_argument('--final-idle',type=int,default=0,help='Observe the idle editor after its last cycle, in seconds')
    args = parser.parse_args()
    qualify(args.executable, args.media, args.results, args.cycles, args.play_before_stop, args.by_role, args.final_idle)

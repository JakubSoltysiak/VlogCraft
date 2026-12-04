"""Compare pywebview response delivery on the same offline desktop workload."""
import argparse
from hashlib import sha256
from importlib.metadata import distribution
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
from time import perf_counter
from unittest.mock import patch

import psutil

from phase3b_stall_campaign import PROTECTED_FIXTURE_SHA256, digest
from windows_preview_resources import process_role, qualify, snapshot
from windows_session import session

WRAPPER_SHA256 = 'f3f9168ecb39f7447566112fd14c5ec55830eddf02053eafef0d86fac509a3a4'
RESPONSE_LINE = b'        sender.CoreWebView2.WebResourceResponseReceived += self.on_web_resource_response\n'
RANGE_BYTES = 8192
REQUESTS_PER_BLOCK = 256
MEASURED_BLOCKS = 8
IDLE_MS = 3000
FINAL_IDLE_MS = 15000

OBSERVE_RESOURCES = """() => {
    window.qaResponses = {controlled:0, controlledNetwork:0, mediaPreloads:0, pcm:0, api:0, other:0};
    window.qaResponseObserver = new PerformanceObserver(batch => {
        for (const entry of batch.getEntries()) {
            const url = new URL(entry.name, location.href), path = url.pathname;
            if (path.startsWith('/media/') && url.searchParams.has('qa_response')) {
                qaResponses.controlled++;
                if (entry.transferSize > 0) qaResponses.controlledNetwork++;
            } else if (path.startsWith('/media/')) qaResponses.mediaPreloads++;
            else if (path === '/api/native/audio') qaResponses.pcm++;
            else if (path.startsWith('/api/')) qaResponses.api++;
            else qaResponses.other++;
        }
    });
    qaResponseObserver.observe({type:'resource', buffered:true});
}"""

TRANSFER_BLOCK = """async ({assetId, block, ranges, requests}) => {
    const hexDigest = async bytes => Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256', bytes)),
        byte => byte.toString(16).padStart(2, '0')).join('');
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 45000);
    const witnesses = [];
    let bytes = 0;
    try {
        for (let index = 0; index < requests; ++index) {
            const expected = ranges[index % ranges.length];
            const url = new URL('/media/' + encodeURIComponent(assetId), location.origin);
            url.searchParams.set('proxy', '0');
            url.searchParams.set('qa_response', block + '-' + index);
            const response = await fetch(url, {cache:'no-store', signal:controller.signal,
                headers:{Range:expected.range}});
            if (response.status !== 206 || response.headers.get('Content-Range') !== expected.content_range ||
                response.headers.get('Content-Length') !== String(expected.bytes) || response.redirected)
                throw Error('Unexpected HTTP range response at request ' + index);
            const body = await response.arrayBuffer();
            const hash = await hexDigest(body);
            if (body.byteLength !== expected.bytes || hash !== expected.sha256)
                throw Error('HTTP range body differs at request ' + index);
            bytes += body.byteLength;
            witnesses.push(expected.content_range + ':' + body.byteLength + ':' + hash);
        }
        return {requests:witnesses.length, verified_http_206:witnesses.length, body_bytes:bytes,
                response_sha256:await hexDigest(new TextEncoder().encode(witnesses.join('\\n')))};
    } finally {
        clearTimeout(timeout);
    }
}"""


def response_fixture(media):
    source = (media/'h264-4k60-0.mp4').resolve(strict=True)
    signature = digest(source)
    if signature != PROTECTED_FIXTURE_SHA256[0]:
        raise ValueError('The controlled response fixture differs from the retained generated source')
    size = source.stat().st_size
    ranges = []
    with source.open('rb') as stream:
        for first in (0, size//3, 2*size//3, size-RANGE_BYTES):
            stream.seek(first)
            body = stream.read(RANGE_BYTES)
            if len(body) != RANGE_BYTES:
                raise ValueError('Could not read the pinned response fixture range')
            last = first + RANGE_BYTES - 1
            ranges.append({'range':f'bytes={first}-{last}', 'content_range':f'bytes {first}-{last}/{size}',
                           'bytes':RANGE_BYTES, 'sha256':sha256(body).hexdigest()})
    sequence = [f"{r['content_range']}:{r['bytes']}:{r['sha256']}" for r in ranges] * (REQUESTS_PER_BLOCK//len(ranges))
    expected = {'requests':REQUESTS_PER_BLOCK, 'verified_http_206':REQUESTS_PER_BLOCK,
                'body_bytes':REQUESTS_PER_BLOCK*RANGE_BYTES,
                'response_sha256':sha256('\n'.join(sequence).encode('ascii')).hexdigest()}
    return source, {'sha256':signature, 'bytes':size, 'ranges':ranges, 'expected_block':expected}


def controlled_responses(exe, entrypoint, media, results):
    source, fixture = response_fixture(media)
    results = results.resolve()
    results.mkdir(parents=True, exist_ok=False)
    partial = results/'controlled-responses.partial.json'
    report = {'complete':False, 'fixture':fixture, 'idle_between_blocks_ms':IDLE_MS,
              'final_idle_ms':FINAL_IDLE_MS, 'warmup_blocks':1,
              'measurement_blocks':MEASURED_BLOCKS, 'blocks':[]}

    def save():
        partial.write_text(json.dumps(report,indent=2)+'\n', encoding='utf8')

    save()
    with session(exe, results, offline=True, entrypoint=entrypoint) as (page, host, _, errors):
        page.evaluate(OBSERVE_RESOURCES)
        inspector = page.context.new_cdp_session(page)
        renderer = None

        def measure():
            nonlocal renderer
            began = perf_counter()
            peers = [p for p in psutil.Process(host.pid).children(recursive=True)
                     if process_role(p,host.pid)=='webview_renderer']
            if len(peers) != 1:
                raise RuntimeError('Expected one renderer owned by the controlled source desktop')
            process, = peers
            identity = (process.pid, process.create_time())
            if renderer is None:
                renderer = identity
            if renderer != identity:
                raise RuntimeError('The controlled desktop changed renderer during sampling')
            with process.oneshot():
                memory = process.memory_info()
                cpu = process.cpu_times()
                resources = {'renderer_instance':1, 'private_commit_bytes':memory.private,
                             'working_set_bytes':memory.rss, 'handles':process.num_handles(),
                             'threads':process.num_threads(), 'user_cpu_seconds':cpu.user,
                             'system_cpu_seconds':cpu.system}
            return {'renderer':resources, 'desktop':snapshot(host.pid,results,by_role=True),
                    'dom':inspector.send('Memory.getDOMCounters'), 'heap':inspector.send('Runtime.getHeapUsage'),
                    'response_counters':page.evaluate('window.qaResponses'),
                    'measurement_ms':round(1000*(perf_counter()-began),3)}

        report['before_import'] = measure()
        save()
        imported = page.evaluate("path=>request('import','POST',{paths:[path],autoProxy:false})", str(source))
        if imported['errors'] or len(imported['assets']) != 1 or imported['assets'][0]['kind'] != 'video':
            raise RuntimeError('The source desktop could not admit the controlled video fixture')
        asset, = imported['assets']
        if asset['size'] != fixture['bytes']:
            raise RuntimeError('The admitted controlled fixture has a different size')
        if asset.get('hasAudio'):
            page.wait_for_function("async aid=>(await request('jobs')).readyAudio.includes(aid)",
                                   arg=asset['id'],polling=250,timeout=30000)
        deadline = perf_counter()+30
        while snapshot(host.pid,results)['media_children']:
            if perf_counter() >= deadline:
                raise RuntimeError('Import media preparation did not drain before controlled responses')
            page.wait_for_timeout(250)
        page.wait_for_timeout(IDLE_MS)
        report['after_import'] = measure()
        save()

        for block in range(MEASURED_BLOCKS+1):
            before = measure()
            start = perf_counter()
            witness = page.evaluate(TRANSFER_BLOCK, {'assetId':asset['id'],'block':block,
                                    'ranges':fixture['ranges'],'requests':REQUESTS_PER_BLOCK})
            wall = perf_counter()-start
            after = measure()
            page.wait_for_timeout(IDLE_MS)
            idle = measure()
            counters = {field:value-before['response_counters'][field]
                        for field,value in idle['response_counters'].items()}
            cpu_fields = ('user_cpu_seconds', 'system_cpu_seconds')
            report['blocks'].append({'phase':'warmup' if block==0 else 'measured', 'block':block,
                'before':before, 'after':after, 'idle':idle, 'response_delta':counters,
                'renderer_cpu_delta':{field:after['renderer'][field]-before['renderer'][field]
                                      for field in cpu_fields},
                'witness':witness, 'wall_seconds':round(wall,6)})
            save()
            if (witness != fixture['expected_block'] or counters['controlled'] != REQUESTS_PER_BLOCK or
                counters['controlledNetwork'] != REQUESTS_PER_BLOCK or idle['desktop']['media_children'] or errors):
                raise RuntimeError('The controlled response workload did not match its byte or ownership witness')

        page.wait_for_timeout(FINAL_IDLE_MS)
        report['final_idle'] = measure()
        save()
        if errors:
            raise RuntimeError('The controlled response workload encountered a browser error')
        page.evaluate('window.qaResponseObserver.disconnect()')
        inspector.detach()
    if digest(source) != fixture['sha256']:
        raise RuntimeError('The retained generated fixture changed during the controlled workload')
    ownership = json.loads((results/'process-ownership.json').read_bytes())
    if ownership['remaining_owned_processes']:
        raise RuntimeError('Controlled response session retained owned processes')
    report.update(complete=True, remaining_owned_processes=ownership['remaining_owned_processes'])
    save()
    partial.replace(results/'controlled-responses.json')


def compare(mode, desktop, media, results, cycles, controlled=False):
    wrapper = distribution('pywebview')
    source = Path(wrapper.locate_file('webview'))
    edge = Path('platforms/edgechromium.py')
    original = (source/edge).read_bytes().replace(b'\r\n', b'\n')
    if wrapper.version != '6.2.1' or sha256(original).hexdigest() != WRAPPER_SHA256 or original.count(RESPONSE_LINE) != 1:
        raise ValueError('The installed wrapper differs from the qualified pywebview source')
    results.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=results.parent) as temporary:
        root = Path(temporary)
        shutil.copytree(source, root/'webview', ignore=shutil.ignore_patterns('__pycache__', '*.pyc'))
        arm = original if mode == 'subscribed' else original.replace(RESPONSE_LINE, b'')
        (root/'webview'/edge).write_bytes(arm)
        # This entry point checks which module the editor will import before
        # creating a controller. Both arms use the real desktop and original request filter.
        bootstrap = root/'launch.py'
        bootstrap.write_text(
            "import hashlib, importlib.util, pathlib, runpy, sys\n"
            "root = pathlib.Path(__file__).parent\n"
            "package = pathlib.Path(importlib.util.find_spec('webview').origin).parent\n"
            "assert package.resolve() == (root/'webview').resolve()\n"
            f"assert hashlib.sha256((package/'platforms/edgechromium.py').read_bytes()).hexdigest() == '{sha256(arm).hexdigest()}'\n"
            f"sys.path.insert(0, {str(desktop.resolve().parent)!r})\n"
            f"runpy.run_path({str(desktop.resolve())!r}, run_name='__main__')\n", encoding='utf8')
        environment = {'PYTHONPATH':os.pathsep.join([str(root), os.environ.get('PYTHONPATH','')])}
        if controlled:
            environment['VLOGCRAFT_PREFERENCES_DIR'] = str(results.resolve()/'preferences')
        with patch.dict(os.environ, environment):
            if controlled:
                controlled_responses(Path(sys.executable),bootstrap,media,results)
            else:
                qualify(Path(sys.executable),media,results,cycles,True,True,30,
                        entrypoint=bootstrap,renderer_observations=True)
    (results/'response-arm.json').write_text(json.dumps({'mode':mode,'pywebview':wrapper.version,
        **({'controlled_responses':True} if controlled else {}),
        'wrapper_source_sha256':WRAPPER_SHA256,'arm_source_sha256':sha256(arm).hexdigest(),
        'request_filter_preserved':True,'desktop_source_sha256':sha256(desktop.read_bytes()).hexdigest()},
        indent=2)+'\n',encoding='utf8')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=('subscribed','omitted'))
    for argument in ('desktop','media','results'):
        parser.add_argument(argument, type=Path)
    parser.add_argument('--cycles',type=int,default=24)
    parser.add_argument('--controlled-responses',action='store_true',
                        help='Use fixed original-media HTTP Range workload instead of playback cycles')
    args=parser.parse_args()
    compare(args.mode,args.desktop,args.media,args.results,args.cycles,args.controlled_responses)

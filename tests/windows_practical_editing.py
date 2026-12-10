"""Run the serial ordinary-package editing and ownership comparison on Windows."""
import argparse
import ctypes
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shutil
from statistics import median
import subprocess
import sys
import tempfile
from threading import Event, Thread
from time import perf_counter
from unittest.mock import patch

import psutil
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT/'benchmarks')]
from export_scratch import read_entry
from owned_process import hide_console_children
from project_store import io_path, save
import server
import timing
from window_visibility import request_focus, surface_visibility
from windows_checkpoint_editor import run_media
from windows_edit_stability_program import deep_folder, drafts, fixture, frozen, job, job_id, terminal_job
from windows_managed_rgb_delivery import power_line
from windows_preview_resources import PerformanceInformation, process_role
from windows_project_switcher import wait_for, window
from windows_session import session


GIB = 1024**3
SENTINEL = b'Owned cancellation sentinel'
FOREGROUND_LIMIT = .5
PREVIEW_LIMIT = 45000
STAGING_KINDS = {'range':'Composited preview','monitor':'Reference frame','pcm':'Native audio'}
MANAGED_GRADE = "state.tracks.flatMap(t=>t.clips).find(c=>c.id==='hlg').managedGrade.rgbCurves.master[1]"
TRANSPORT = """() => {
  const entries=[renderedCurrent,renderedNext].filter(Boolean);
  const videos=[...$('previewStage').querySelectorAll('video.rendered-program')];
  const buffers=new Set(entries.map(item=>item.pcm).filter(Boolean));
  const scheduled=renderedSound?.scheduled||[];
  for(const entry of scheduled)if(entry.node?.buffer)buffers.add(entry.node.buffer);
  return {isPlaying,route:$('playbackEngine').value,playhead,referenceOwned:$('referenceImage').hasAttribute('src'),
    compositedMedia:videos.length,compositedDecodes:videos.filter(v=>v.readyState<2).length,
    interactiveMedia:activePlayers.size,waitingMedia:waitingPlayers.size,reusableMedia:videoPool.length,
    renderedTimelineAudio:scheduled.length,
    pcmBuffers:buffers.size,pcmBytes:[...buffers].reduce((n,b)=>n+b.length*b.numberOfChannels*4,0),
    nativePrepared:nativeState.prepared,nativeQueuedSamples:nativeState.ack?.queued||0,
    pausedDomMedia:[...$('previewStage').querySelectorAll('video')].every(e=>e.paused)};
}"""


def sha(path):
    with io_path(path).open('rb') as stream:
        return sha256(stream.read()).hexdigest()


def seed(root, control=None):
    receipt = root/'seed-projects.json'
    if control:
        source = control.resolve().parent
        documents = json.loads((source/'seed-projects.json').read_bytes())
        main_name = 'Mixed profile programme.vlogcraft'
        primary = deep_folder(root/'project',main_name,minimum=241)/main_name
        secondary = root/'Other colour project.vlogcraft'
        for path,document in zip((primary,secondary),documents,strict=True):
            for asset in document['assets']:
                name = Path(asset['path']).name
                target = root/name
                if not target.exists():
                    shutil.copy2(source/name,target)
                asset['path'] = str(target)
            save(path,document,server.validate_document)
        receipt.write_text(json.dumps(documents,indent=2)+'\n',encoding='utf8')
        return primary,secondary
    primary, secondary = fixture(root)
    programme = timing.decode(json.loads(io_path(primary).read_bytes()))
    # Give the switch and live-edit controls time to run while ordinary SDR
    # delivery is active. The monitor renders its independent 640×360 proxy.
    programme['output'].update(width=1920,height=1080,preset='medium')
    save(primary,timing.encode(programme),server.validate_document)
    source = root/'Secondary motion and stereo.mp4'
    run_media(['ffmpeg','-v','error','-f','lavfi','-i','testsrc2=s=640x360:r=30:d=12',
               '-f','lavfi','-i','aevalsrc=.15*sin(2*PI*440*t)|.13*sin(2*PI*528*t):s=48000:d=12',
               '-c:v','libx264','-preset','ultrafast','-threads','2','-pix_fmt','yuv420p',
               '-movflags','+faststart','-c:a','aac',source], root)
    document = server.default_state()
    asset = dict(id='secondary',name=source.name,path=str(source),kind='video',**server.probe(source))
    document.update(name=secondary.stem,assets=[asset])
    document['output'].update(width=640,height=360,fps=30)
    document['tracks'][0]['clips'] = [dict(server.default_clip(asset),id='secondary',end=11)]
    save(secondary, timing.encode(document), server.validate_document)
    documents = [json.loads(io_path(path).read_bytes()) for path in (primary,secondary)]
    receipt.write_text(json.dumps(documents,indent=2)+'\n',encoding='utf8')
    return primary, secondary


def data_root(path):
    return io_path(path.parent/(path.name+'.data'))


def owned_sizes(path):
    sizes = {'files':0,'bytes':0}
    for entry in path.rglob('*'):
        try:
            if entry.is_file():
                sizes['files'] += 1
                sizes['bytes'] += entry.stat().st_size
        except FileNotFoundError:
            continue
    return sizes


def owned_staging(paths):
    return [dict(kind=STAGING_KINDS[path.name.split('-',1)[0]],**owned_sizes(path))
            for path in sorted(paths) if path.exists()]


def tree(host, tracked_ranges):
    owner = psutil.Process(host.pid)
    roles = {}
    for process in [owner,*owner.children(recursive=True)]:
        try:
            with process.oneshot():
                role = process_role(process, owner.pid)
                group = roles.setdefault(role,dict(processes=0,working_set_bytes=0,private_bytes=0,handles=0,threads=0))
                memory = process.memory_info()
                group['processes'] += 1
                group['working_set_bytes'] += memory.rss
                group['private_bytes'] += memory.private
                group['handles'] += process.num_handles()
                group['threads'] += process.num_threads()
                if role == 'ffmpeg.exe':
                    cwd = io_path(Path(process.cwd()))
                    if cwd.name.split('-',1)[0] in STAGING_KINDS:
                        tracked_ranges.add(cwd)
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    return dict(roles=roles,working_set_bytes=sum(r['working_set_bytes'] for r in roles.values()),
                private_bytes=sum(r['private_bytes'] for r in roles.values()),
                media_workers=sum(roles.get(name,{}).get('processes',0)
                                  for name in ('ffmpeg.exe','ffprobe.exe','vlogcraftnative.exe')))


def sample_processes(stop, hosts, rows, ranges, started):
    try:
        while not stop.wait(.75):
            observations = {name:tree(host,ranges) for name,host in hosts.items()}
            rows.append(dict(elapsed_seconds=perf_counter()-started,trees=observations,preview_staging=owned_staging(ranges)))
    except (OSError,psutil.Error) as error:
        rows.append(dict(elapsed_seconds=perf_counter()-started,sampling_error=str(error)))


def pressure(results):
    info = PerformanceInformation()
    info.cb = ctypes.sizeof(info)
    if not ctypes.windll.psapi.GetPerformanceInfo(ctypes.byref(info),info.cb):
        raise ctypes.WinError()
    return dict(system_commit_available=(info.CommitLimit-info.CommitTotal)*info.PageSize,
                available_ram=psutil.virtual_memory().available,
                free_disk=shutil.disk_usage(results).free,
                free_temp_disk=shutil.disk_usage(tempfile.gettempdir()).free)


def check_pressure(row):
    assert row['system_commit_available'] >= 3*GIB, row
    assert min(row['free_disk'],row['free_temp_disk']) >= 8*GIB, row


def power_scheme_id(output):
    raw=output.encode('utf8') if isinstance(output,str) else output
    guid=re.search(rb'\b[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}\b',raw,re.IGNORECASE)
    if not guid:
        raise ValueError('Windows did not report an active power scheme GUID')
    return guid[0].decode('ascii').lower()


def sample(page, host, project, cdp, ranges):
    folder = data_root(project)
    preview = folder/'preview-cache'
    catalog = folder/'export-ownership'
    registered = [io_path(Path(target)) for entry in catalog.glob('*.json') if (target:=read_entry(entry))]
    media = tree(host,ranges)
    sizes = [owned_sizes(directory) for directory in registered]
    return dict(**media, storage=dict(preview=owned_sizes(preview), preview_movies=len(list(preview.glob('*.mp4'))),
        registered_export_dirs=len(registered), registered_export_bytes=sum(s['bytes'] for s in sizes),
        observed_preview_staging=owned_staging(ranges)),
        dom=cdp.send('Memory.getDOMCounters'), heap=cdp.send('Runtime.getHeapUsage'),
        transport=page.evaluate(TRANSPORT), display=surface_visibility(host,window(project)))


def select_control(page, control, value):
    page.evaluate("""([id,value])=>{
      const el=$(id);el.value=value;el.dispatchEvent(new Event('change',{bubbles:true}));
    }""", [control,value])


def workspace_timing(page, cdp, name):
    def metrics():
        return {v['name']:v['value'] for v in cdp.send('Performance.getMetrics')['metrics']}
    before = metrics()
    row = page.evaluate("""async name=>{
      await new Promise(requestAnimationFrame);
      const button=document.querySelector('[data-workspace-preset="'+name+'"]');
      const trigger=button.getClientRects().length?button:$('workspacePreset');
      trigger.focus({preventScroll:true});
      const start=performance.now();
      if(trigger===button)button.click();
      else {trigger.value=name;trigger.dispatchEvent(new Event('change'));}
      const handler=performance.now()-start;
      let firstFrame;
      await new Promise(resolve=>requestAnimationFrame(()=>{
        firstFrame=performance.now()-start;requestAnimationFrame(resolve);
      }));
      const secondFrame=performance.now()-start;
      return {handler_ms:handler,first_frame_ms:firstFrame,second_frame_ms:secondFrame,
        after_handler_ms:secondFrame-handler,between_callbacks_ms:secondFrame-firstFrame,
        active:document.body.dataset.workspace,
        visibility:document.visibilityState,has_focus:document.hasFocus()};
    }""",name)
    after = metrics()
    assert row['active'] == name, row
    return dict(**row, layouts=after['LayoutCount']-before['LayoutCount'],
                style_recalculations=after['RecalcStyleCount']-before['RecalcStyleCount'],
                main_thread_ms={key:1000*(after[key]-before[key]) for key in
                                ('TaskDuration','ScriptDuration','LayoutDuration','RecalcStyleDuration')
                                if key in before and key in after})


def drag_burst(page):
    page.evaluate("document.querySelector('[data-workspace-preset=Edit]').click()")
    grip = page.locator('#panelResize')
    bounds = grip.bounding_box()
    assert bounds
    x,y = bounds['x']+bounds['width']/2,bounds['y']+bounds['height']/2
    page.mouse.move(x,y)
    page.mouse.down()
    try:
        return page.evaluate("""async ({x,y})=>{
          const pane=$('timelinePane'),grip=$('panelResize'),property='--timeline-height';
          const original=pane.style.getPropertyValue(property);
          const mutations=new MutationObserver(()=>{});
          mutations.observe(pane,{attributes:true,attributeFilter:['style']});
          for(let offset=2;offset<=32;offset+=2){
            grip.dispatchEvent(new PointerEvent('pointermove',{clientX:x,clientY:y-offset}));
          }
          const synchronous=mutations.takeRecords().length;
          await new Promise(requestAnimationFrame);
          const afterFrame=pane.style.getPropertyValue(property);
          grip.dispatchEvent(new PointerEvent('pointercancel'));
          mutations.disconnect();
          return {synchronous_style_mutations:synchronous,geometry_changed:original!==afterFrame,
            restored_preference:pane.style.getPropertyValue(property)===original};
        }""", dict(x=x,y=y))
    finally:
        page.mouse.up()


def preview(page, action):
    started = perf_counter()
    with page.expect_response(lambda r:r.url.endswith('/api/preview') and
                             r.request.post_data_json.get('foreground') is True,timeout=PREVIEW_LIMIT) as pending:
        action()
    response = pending.value
    result = response.json()
    assert response.ok, result
    page.wait_for_function("""id=>renderedCurrent?.id===id&&!renderedCurrent.media.hidden&&
      renderedCurrent.media.readyState>=2&&!renderedLoading""", arg=result['id'],timeout=PREVIEW_LIMIT)
    return dict(seconds=perf_counter()-started,key=result['id'],cache_hit=result['cacheHit'],
                frames=[result['firstFrame'],result['lastFrame']])


def edited_preview(page, value):
    page.evaluate("()=>{seek(atFrame(40));select('hlg');}")
    page.click('#colorWorkspaceGrade')
    page.select_option('#managedCurveChannel','master')
    page.fill('#managedCurve100',str(value))
    row = preview(page,lambda:page.click('#gradeApply'))
    assert page.evaluate(MANAGED_GRADE)==value, row
    return row


def reference(page):
    started = perf_counter()
    with page.expect_response(lambda r:r.url.endswith('/api/program/frame'),timeout=PREVIEW_LIMIT) as pending:
        page.evaluate("$('referenceButton').click()")
    assert pending.value.ok, pending.value.json()
    page.wait_for_function("!$('referenceImage').hidden && $('referenceImage').naturalWidth>0",timeout=PREVIEW_LIMIT)
    source = page.locator('#referenceImage').get_attribute('src')
    row = dict(seconds=perf_counter()-started,frame=pending.value.request.post_data_json['frame'],
               image_sha256=sha256(source.encode()).hexdigest())
    page.evaluate("$('referenceButton').click()")
    assert page.locator('#referenceImage').is_hidden()
    row['released_src'] = page.locator('#referenceImage').get_attribute('src') is None
    return row


def play_pause_seek_stop(page):
    started = perf_counter()
    page.click('#playBtn')
    page.wait_for_function('isPlaying',timeout=PREVIEW_LIMIT)
    play = perf_counter()-started
    start = perf_counter()
    page.evaluate("()=>{for(const frame of [12,45,17])seek(atFrame(frame));}")
    seeks = perf_counter()-start
    start = perf_counter()
    page.click('#playBtn')
    page.wait_for_function('!isPlaying',timeout=5000)
    pause = perf_counter()-start
    start = perf_counter()
    page.click('#playBtn')
    page.wait_for_function('isPlaying',timeout=PREVIEW_LIMIT)
    page.evaluate('stopPlayback()')
    page.wait_for_function('!isPlaying && !renderedSound',timeout=5000)
    return dict(play_seconds=play, three_seeks_seconds=seeks, pause_seconds=pause,
                resume_and_stop_seconds=perf_counter()-start, state=page.evaluate(TRANSPORT))


def switch(source, destination, title):
    started = perf_counter()
    source.click('#projectMenu')
    with source.expect_response(lambda r:r.url.endswith('/api/desktop') and
                                r.request.post_data_json.get('action')=='open-prepared') as pending:
        source.get_by_role('button',name='Open '+title,exact=True).click()
    assert pending.value.ok and pending.value.json().get('opened'), pending.value.json()
    acknowledgement = perf_counter()-started
    user = ctypes.windll.user32
    user.GetForegroundWindow.restype = ctypes.c_void_p
    hwnd = window(destination)
    deadline = perf_counter()+FOREGROUND_LIMIT
    while user.GetForegroundWindow() != hwnd and perf_counter() < deadline:
        source.wait_for_timeout(15)
    activated = user.GetForegroundWindow()==hwnd
    foreground_seconds = perf_counter()-started if activated else None
    if not activated:
        request_focus(hwnd)
        wait_for(lambda:user.GetForegroundWindow()==hwnd)
    # Read the old transport after its promise continuation has consumed the response.
    source.wait_for_timeout(70)
    return dict(seconds=acknowledgement,foreground_seconds=foreground_seconds,foreground=activated,
                owned_focus_recovery=not activated,
                old_transport=source.evaluate(TRANSPORT))


def route_handoff(page, second, projects):
    primary, other = projects
    outward = switch(page,other,other.stem)
    with second.expect_response(lambda r:r.url.endswith('/api/preview'),timeout=PREVIEW_LIMIT) as pending:
        select_control(second,'playbackEngine','rendered')
    result = pending.value.json()
    assert pending.value.ok,result
    select_control(second,'playbackEngine','interactive')
    second.wait_for_function("!renderedLoading&&!$('previewLayers').hidden",timeout=5000)
    key = result['id']
    deadline = perf_counter()+12
    while True:
        status = second.evaluate("id=>request('preview/status?id='+id)",key)
        if status['status'] not in {'queued','rendering'}:
            break
        if perf_counter()>deadline:
            raise TimeoutError('Superseded route preview did not settle')
        second.wait_for_timeout(40)
    transport = second.evaluate(TRANSPORT)
    assert transport['route']=='interactive' and not transport['compositedMedia'] and not transport['renderedTimelineAudio'],transport
    inward = switch(second,primary,primary.stem)
    return dict(preview_submit=result['status'], preview_terminal=status['status'],
                ownership=transport,outward=outward,returning=inward)


def export_cancel(page, second, projects, target, observe):
    primary, other = projects
    target.write_bytes(SENTINEL)
    page.evaluate('flushSave()')
    expected = timing.decode(json.loads(io_path(primary).read_bytes()))
    started = perf_counter()
    accepted = page.evaluate("path=>request('export','POST',{path,overwrite:true})", str(target))
    assert accepted['started'], accepted
    ident = job_id(primary,target)
    assert job(page)['status']=='rendering'
    page.click('#exportBtn')
    page.locator('#cancelRender').wait_for(timeout=7000)
    page.locator('#exportModal .dialog-actions [data-close=exportModal]').click()
    outward = switch(page,other,other.stem)
    second.click('#playBtn')
    second.wait_for_function('isPlaying',timeout=8000)
    second.wait_for_function("[...$('previewStage').querySelectorAll('video')].some(e=>e.readyState>=2&&!e.paused)",timeout=8000)
    inward = switch(second,primary,primary.stem)
    # The control may still be playing the other project. End its transport explicitly.
    if inward['old_transport']['isPlaying']:
        second.evaluate('stopPlayback()')
    before = job(page)
    assert before['status']=='rendering', before
    observe('export_active')
    page.click('#undoBtn')
    page.evaluate('flushSave()')
    changed = timing.decode(json.loads(io_path(primary).read_bytes()))
    assert changed['tracks']!=expected['tracks']
    page.click('#exportBtn')
    page.locator('#cancelRender').wait_for(timeout=7000)
    cancel_started = perf_counter()
    page.click('#cancelRender')
    terminal = terminal_job(page,timeout=30)
    assert terminal['status']=='cancelled' and not terminal.get('cleanupWarning'), terminal
    assert target.read_bytes()==SENTINEL
    receipt = frozen(primary,ident,expected,target)
    page.locator('#exportModal .dialog-actions [data-close=exportModal]').click()
    page.click('#redoBtn')
    page.evaluate('flushSave()')
    return dict(seconds=perf_counter()-started, cancellation_seconds=perf_counter()-cancel_started,
                snapshot_sha256=receipt,outward=outward,returning=inward)


def reference_race(page):
    held,frames = [],[]
    def hold_save(route):
        if route.request.method=='POST' and not held:
            held.append(route)
        else:
            route.continue_()
    def track(request):
        if request.url.endswith('/api/program/frame'):
            frames.append(request.post_data_json['frame'])
    page.evaluate('flushSave()')
    page.on('request',track)
    page.route('**/api/state',hold_save)
    try:
        page.evaluate("()=>{save();seek(atFrame(11));$('referenceButton').click();}")
        deadline = perf_counter()+5
        while not held and perf_counter()<deadline:
            page.wait_for_timeout(25)
        assert held
        page.evaluate('seek(atFrame(40))')
        page.wait_for_timeout(130)
        held[0].continue_()
        page.wait_for_function("!$('referenceImage').hidden && $('referenceImage').naturalWidth>0",timeout=PREVIEW_LIMIT)
    finally:
        page.unroute('**/api/state',hold_save)
        page.remove_listener('request',track)
        page.evaluate("$('referenceButton').click()")
    return dict(submitted_frames=frames,latest_only=frames==[40])


def adjacent_window(primary_page, second, projects, observe):
    primary,other=projects
    switch(primary_page,other,other.stem)
    # Keep the matched three cycles identical. Extend the already-owned
    # 11-second AVC project here to exercise a real fractional-rate PCM join.
    second.evaluate("""async()=>{
      stopPlayback();snapshot();state.output.fps='30000/1001';
      state.output.mastering={version:1,limiter:{ceilingDbtp:-1}};
      playhead=0;redraw();save();
      commitTimelineMarkers([{id:'join',label:'Adjacent range',positionTick:timelineMarkerFrameTick(240)}],'join');
      await flushSave();
    }""")
    second.wait_for_function("renderedCurrent?.firstFrame===0 && renderedCurrent?.lastFrame===240 && !!renderedCurrent.pcm",timeout=PREVIEW_LIMIT)
    second.click('#playBtn')
    second.wait_for_function("isPlaying && renderedNext?.firstFrame===240 && !!renderedNext.pcm && renderedSound?.scheduled.length===2",timeout=PREVIEW_LIMIT)
    join=second.evaluate("""()=>({
      frame:[renderedCurrent.lastFrame,renderedNext.firstFrame],
      sample:[renderedCurrent.lastSample,renderedNext.firstSample],
      expectedLastFrame:renderedNext.lastFrame,expectedLastSample:renderedNext.lastSample,
      firstKey:renderedCurrent.id,secondKey:renderedNext.id,
      markerTick:state.markers[0].positionTick})""")
    assert join['frame']==[240,240] and join['sample']==[384384,384384],join
    assert join['firstKey']!=join['secondKey'],join
    observe('adjacent_pcm_active')
    join['marker_seek'] = second.evaluate("""()=>({moved:nextTimelineMarker(),
        frame:programmeFrame(playhead),marker:activeTimelineMarkerId})""")
    assert join['marker_seek']==dict(moved=True,frame=240,marker='join'),join
    second.wait_for_function("renderedCurrent?.firstFrame===240 && isPlaying",timeout=7000)
    second.wait_for_function("!isPlaying && programmeFrame(playhead)===frameIndex(duration())",timeout=16000)
    join['final']=second.evaluate("""()=>({frame:programmeFrame(playhead),sample:renderedCurrent.lastSample,
        videos:$('previewStage').querySelectorAll('video.rendered-program').length,pcm:renderedCurrent.pcm.length})""")
    assert join['final']['frame']==join['expectedLastFrame'] and join['final']['sample']==join['expectedLastSample'],join
    assert join['final']['videos']==1 and join['final']['pcm']==join['expectedLastSample']-384384,join
    second.click('#playBtn')
    second.wait_for_function("isPlaying && renderedCurrent?.firstFrame===0 && frameIndex(playhead)<30",timeout=PREVIEW_LIMIT)
    join['replay_first_frame']=second.evaluate('renderedCurrent.firstFrame')
    second.evaluate('stopPlayback()')
    switch(second,primary,primary.stem)
    return join


def digest_preview(project,key):
    folder=data_root(project)/'preview-cache'
    return {'picture':sha(folder/f'{key}.mp4'),'programme_pcm':sha(folder/f'{key}.wav')}


def compare(control, candidate):
    assert control['complete'] and len(control['cycles'])==3 and len(candidate['cycles'])>=3
    assert control['source_sha256']==candidate['source_sha256']
    assert control['cycle_seconds']==candidate['cycle_seconds']
    assert power_scheme_id(control['power_scheme'])==power_scheme_id(candidate['power_scheme'])
    metrics={f'{name.lower()}_second_frame_ms':lambda row, name=name:row['workspace'][name]['second_frame_ms']
             for name in ('Audio','Edit','Color')}
    metrics.update(fresh_seconds=lambda row:row['fresh']['seconds'], cached_seconds=lambda row:row['cached']['seconds'],
                   reference_seconds=lambda row:row['reference']['seconds'],
                   project_switch_seconds=lambda row:row['export']['returning']['seconds'],
                   export_cancel_seconds=lambda row:row['export']['cancellation_seconds'],
                   play_seconds=lambda row:row['transport']['play_seconds'],
                   three_seeks_seconds=lambda row:row['transport']['three_seeks_seconds'],
                   pause_seconds=lambda row:row['transport']['pause_seconds'],
                   resume_and_stop_seconds=lambda row:row['transport']['resume_and_stop_seconds'])
    def summary(values):
        return dict(median=median(values),min=min(values),max=max(values),samples=values)
    result={}
    for metric,read in metrics.items():
        before=summary([read(row) for row in control['cycles']])
        after=summary([read(row) for row in candidate['cycles'][:3]])
        delta=after['median']-before['median']
        result[metric]=dict(control=before,candidate=after,median_delta=delta,
                            median_percent=100*delta/before['median'])
    return result


def run(exe, results, cycles, cycle_seconds, idle_seconds, candidate, control, fixture_receipt):
    results = results.resolve()
    results.mkdir(parents=True,exist_ok=False)
    initial = pressure(results)
    check_pressure(initial)
    assert power_line()=='AC', 'Run on matched AC power'
    primary, other = projects = seed(results,fixture_receipt or control)
    before_sources = {p.name:sha(p) for p in results.iterdir() if p.suffix in {'.mkv','.wav','.mp4'}}
    report = dict(exe_sha256=sha(exe), requested_cycles=cycles, cycle_seconds=cycle_seconds,
                  idle_seconds=idle_seconds, source_sha256=before_sources, cycles=[], snapshots=[], complete=False,
                  initial_pressure=initial,power='AC',background_cpu_percent=psutil.cpu_percent(interval=1),
                  power_scheme=power_scheme_id(subprocess.check_output(['powercfg','/getactivescheme'])),candidate=candidate)
    started = perf_counter()
    partial = results/'editing.partial.json'
    def write():
        partial.write_text(json.dumps(report,indent=2)+'\n',encoding='utf8')
    write()
    ranges = set()
    process_rows,ranges_observed = [],set()
    preferences = results/'preferences'
    with patch.dict(os.environ,{'VLOGCRAFT_PREFERENCES_DIR':str(preferences),'VLOGCRAFT_QA_KEEP_VISIBLE':'0'}), sync_playwright() as driver:
        with session(exe,results/'primary',project_path=primary,offline=True,automation=driver) as (page,host,_,errors):
            cdp = page.context.new_cdp_session(page)
            cdp.send('Performance.enable')
            select_control(page,'programResolution','640')
            page.wait_for_function('renderedCurrent?.media?.readyState>=2&&!renderedLoading',timeout=PREVIEW_LIMIT)
            drafts(page)
            report['primary_launch_seconds'] = page._vlogcraft_launch_seconds
            with session(exe,results/'secondary',project_path=other,offline=True,automation=driver) as (second,other_host,_,other_errors):
                other_cdp=second.context.new_cdp_session(second)
                page.set_default_timeout(12000)
                second.set_default_timeout(12000)
                wait_for(lambda:window(primary) and window(other))
                request_focus(window(primary))
                def observe(phase):
                    bounds = pressure(results)
                    report['snapshots'].append(dict(phase=phase, elapsed_seconds=perf_counter()-started,pressure=bounds,
                        primary=sample(page,host,primary,cdp,ranges),secondary=sample(second,other_host,other,other_cdp,ranges)))
                    write()
                    check_pressure(bounds)
                observe('before_cycles')
                active = perf_counter()
                stop = Event()
                sampler = Thread(target=sample_processes,
                                 args=(stop,{'primary':host,'secondary':other_host},process_rows,ranges_observed,started))
                sampler.start()
                try:
                    for index in range(cycles):
                        cycle = perf_counter()
                        row = dict(index=index+1,workspace={})
                        report['cycles'].append(row)
                        for name in ('Audio','Edit','Color'):
                            row['workspace'][name] = workspace_timing(page,cdp,name)
                        row['fresh'] = edited_preview(page,126+index)
                        assert not row['fresh']['cache_hit'],row
                        choice = 'original' if page.locator('#previewSource').input_value()=='auto' else 'auto'
                        row['cached'] = preview(page,lambda:select_control(page,'previewSource',choice))
                        assert row['cached']['cache_hit'] and row['fresh']['key']==row['cached']['key'],row
                        row['preview_sha256'] = digest_preview(primary,row['fresh']['key'])
                        assert row['preview_sha256']['programme_pcm']==report['cycles'][0]['preview_sha256']['programme_pcm']
                        if index==0 and cycles>=14:
                            key=row['fresh']['key']
                            for suffix in ('mp4','wav'):
                                shutil.copy2(data_root(primary)/'preview-cache'/f'{key}.{suffix}',
                                             results/f'first-monitor.{suffix}')
                        row['reference'] = reference(page)
                        row['transport'] = play_pause_seek_stop(page)
                        row['route_handoff'] = route_handoff(page,second,projects)
                        row['export'] = export_cancel(page,second,projects,results/f'cancel-{index+1:02}.mp4',observe)
                        export_active = report['snapshots'][-1]
                        observe('cycle_settled')
                        assert not errors and not other_errors,(errors,other_errors)
                        assert export_active['primary']['storage']['registered_export_dirs'] > 0,export_active
                        assert report['snapshots'][-1]['primary']['storage']['registered_export_dirs']==0
                        row['actions_elapsed_seconds'] = perf_counter()-cycle
                        page.wait_for_timeout(max(0,(cycle_seconds+cycle-perf_counter())*1000))
                        row['paced_elapsed_seconds'] = perf_counter()-cycle
                        write()
                        print(f"Cycle {index+1}/{cycles}: {row['actions_elapsed_seconds']:.2f} s of actions",flush=True)
                finally:
                    stop.set()
                    sampler.join()
                    ranges.update(ranges_observed)
                    (results/'process-samples.json').write_text(json.dumps(process_rows,indent=2)+'\n',encoding='utf8')
                assert process_rows and not any('sampling_error' in row for row in process_rows),process_rows[-1:]
                report['active_elapsed_seconds'] = perf_counter()-active
                report['reference_held_save'] = reference_race(page)
                if cycles >= 14:
                    first = report['cycles'][0]
                    key = first['fresh']['key']
                    assert not (data_root(primary)/'preview-cache'/f'{key}.mp4').exists(),'No observed eviction'
                    row = edited_preview(page,126)
                    row['preview_sha256'] = digest_preview(primary,row['key'])
                    assert not row['cache_hit'] and row['key']==key and row['preview_sha256']==first['preview_sha256'],row
                    report['evicted_and_regenerated'] = row
                if candidate:
                    report['adjacent_rational_window'] = adjacent_window(page,second,projects,observe)
                report['drag_burst'] = drag_burst(page)
                observe('before_secondary_close')
            request_focus(window(primary))
            idle = perf_counter()
            for offset in sorted({0,idle_seconds//2,idle_seconds}):
                page.wait_for_timeout(max(0,(offset+idle-perf_counter())*1000))
                bounds = pressure(results)
                report['snapshots'].append(dict(phase=f'post_close_idle_{offset}s',elapsed_seconds=perf_counter()-started,
                    pressure=bounds,primary=sample(page,host,primary,cdp,ranges)))
                write()
                check_pressure(bounds)
            assert not errors,errors
    report['end_power'] = power_line()
    report['elapsed_seconds'] = perf_counter()-started
    report['ownership'] = {name:json.loads((results/name/'process-ownership.json').read_bytes())
                           for name in ('primary','secondary')}
    report['observed_preview_staging_remaining'] = sum(directory.exists() for directory in ranges)
    report['workspace_median_second_frame_ms'] = {name:median(row['workspace'][name]['second_frame_ms']
        for row in report['cycles'][:3]) for name in ('Audio','Edit','Color')}
    if control:
        report['comparison'] = compare(json.loads(control.read_bytes()),report)
    write()
    assert report['end_power']=='AC'
    for name,digest in before_sources.items():
        assert sha(results/name)==digest,name
    assert all(not row['remaining_owned_processes'] and not row['job_members_at_cleanup']
               for row in report['ownership'].values()),report['ownership']
    assert not report['observed_preview_staging_remaining']
    for row in report['snapshots']:
        primary_storage=row['primary']['storage']
        if row['phase'] not in {'export_active'}:
            assert primary_storage['preview_movies']<=12 and primary_storage['preview']['bytes']<=512*1024**2
    if candidate:
        assert report['reference_held_save']['latest_only'],report['reference_held_save']
        assert any(row['route_handoff']['preview_terminal']=='cancelled' for row in report['cycles'])
        drag=report['drag_burst']
        assert drag['synchronous_style_mutations']<=1 and drag['geometry_changed'] and drag['restored_preference'],drag
        assert all(row['reference']['released_src'] and not row['export']['returning']['old_transport']['isPlaying']
                   for row in report['cycles']),report['cycles']
        assert all(row['transport']['state']['compositedMedia']==1 and row['transport']['state']['pcmBuffers']==1
                   for row in report['cycles']),report['cycles']
    if control:
        limits = {name:row['median_delta'] for name,row in report['comparison'].items() if name.endswith('_second_frame_ms')}
        assert all(delta<=3 for delta in limits.values()),limits
    report['complete'] = True
    write()
    partial.replace(results/'editing.json')


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('exe',type=Path)
    parser.add_argument('results',type=Path)
    parser.add_argument('--cycles',type=int,default=3)
    parser.add_argument('--cycle-seconds',type=int,default=45)
    parser.add_argument('--idle-seconds',type=int,default=60)
    parser.add_argument('--candidate',action='store_true')
    parser.add_argument('--control',type=Path,help='Compare with the three-cycle control editing.json')
    parser.add_argument('--fixture',type=Path,help='Clone an earlier run’s seed without comparing timing')
    args = parser.parse_args()
    if min(args.cycles,args.cycle_seconds,args.idle_seconds)<1 or args.cycles>14:
        parser.error('Choose between one and fourteen cycles and positive pacing and idle durations')
    hide_console_children()
    run(args.exe,args.results,args.cycles,args.cycle_seconds,args.idle_seconds,args.candidate,args.control,args.fixture)

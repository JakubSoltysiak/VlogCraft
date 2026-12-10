"""Exercise the installed Audio workspace on a disposable pre-mastering project."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import platform
import shutil
import sys
import time
from uuid import uuid4

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'benchmarks'),str(ROOT/'tests')]
import editor_preferences
import server
import timing
from project_store import load, save
from windows_editing_tools import command, ffmpeg
from windows_session import session


def make_study(root):
    camera=root/'Camera.mp4'
    bed=root/'Bed.wav'
    ffmpeg('-f','lavfi','-i','color=c=olive:s=320x180:r=30000/1001:d=10',
           '-f','lavfi','-i','aevalsrc=0.11*sin(1300*t)*between(mod(t\\,3)\\,0.2\\,1.4):s=48000:d=10',
           '-c:v','libx264','-c:a','aac','-shortest',camera)
    ffmpeg('-f','lavfi','-i','aevalsrc=0.25*sin(400*t)|0.22*sin(430*t):s=44100:d=10',bed)
    project=server.default_state()
    project['output'].update(width=320,height=180,fps='30000/1001',preset='ultrafast',encoder='libx264')
    project['assets']=[dict(id=uuid4().hex,name=p.name,path=str(p),kind=kind,**server.probe(p))
                       for p,kind in ((camera,'video'),(bed,'audio'))]
    _,picture,music,voice=project['tracks']
    vid=server.default_clip(project['assets'][0])
    audio=server.default_clip(project['assets'][0],kind='audio')
    vid.update(audioDetached=True,linkId=vid['id'])
    audio.update(linkId=vid['id'],fadeIn=.02,volume=.85)
    clip=server.default_clip(project['assets'][1])
    clip.update(fadeIn=.1,fadeOut=.16,volume=.79,keys={'volume':[
        dict(time=.2,value=.5,mode='linear'),dict(time=5,value=.74,mode='linear')]})
    for t,c in ((picture,vid),(voice,audio),(music,clip)):
        c['end']=9.5
        t['clips']=[c]
    original=root/'Original.vlogcraft'
    save(original,timing.encode(project),server.validate_document)
    copy=root/'Audio study.vlogcraft'
    shutil.copyfile(original,copy)
    return copy,[original,camera,bed],clip['id'],music['id'],voice['id']


def panel(page,scope,effect):
    item=page.locator(f'[data-master-scope="{scope}"][data-master-effect="{effect}"]')
    item.wait_for(state='attached')
    # Open the same nested Inspector disclosures available to the user.
    item.evaluate("e=>{for(let p=e;p;p=p.parentElement)if(p.tagName==='DETAILS')p.open=true;}")
    return item


def apply(page,scope,effect,settings=None,analysis=False):
    item=panel(page,scope,effect)
    for name,value in (settings or {}).items():
        field=item.locator(f'[data-master-field="{name}"]')
        if name=='sourceId':field.select_option(value)
        else:field.fill(str(value))
    if analysis:
        item.locator('[data-master-action=analyze]').click()
        item.locator('[data-master-action=apply]:enabled').wait_for(timeout=60000)
    item.locator('[data-master-action=apply]').click()
    page.wait_for_function('([s,e])=>Boolean(masteringRecipe(masteringOwner(s),e))',arg=[scope,effect])


def monitor(page,engine):
    page.select_option('#playbackEngine',engine)
    seek_frame=0 if engine=='native' else 231
    began_seek=time.perf_counter()
    page.evaluate('frame=>seek(atFrame(frame))', seek_frame)
    if engine=='rendered':
        page.wait_for_function("frame=>renderedCurrent?.mastered&&!renderedCurrent.media.seeking&&"
                               "Math.abs(renderedCurrent.start+renderedCurrent.media.currentTime-atFrame(frame))<.045",
                               arg=seek_frame,timeout=60000)
    else:
        page.wait_for_function('nativeState.prepared&&!nativeState.seeking',timeout=30000)
    seek_ms=round(1000*(time.perf_counter()-began_seek),1)
    started=time.perf_counter()
    page.click('#playBtn')
    page.wait_for_function('isPlaying&&frameIndex(playhead)>252',timeout=60000)
    page.wait_for_function("bus&&(()=>{const b=new Float32Array(bus.fftSize);bus.getFloatTimeDomainData(b);return b.some(v=>Math.abs(v)>.0005);})()")
    metrics=page.evaluate("""()=>({frame:frameIndex(playhead),contextHz:mixer.sampleRate,
        outputLatency:mixer.outputLatency,engine:$('playbackEngine').value,
        busSamplePeak:(()=>{const b=new Float32Array(bus.fftSize);bus.getFloatTimeDomainData(b);return Math.max(...b.map(Math.abs));})(),
        livePlayers:[...audioPlayers.values(),...[...activePlayers.values()].map(p=>p.media)]
        .filter(m=>m&&!m.paused).length,
        mastered:renderedEnabled()?renderedCurrent?.mastered:nativeState.prepared})""")
    assert metrics['engine']==engine and metrics['mastered'] and metrics['livePlayers']==0,metrics
    page.click('#playBtn')
    metrics['paused_seek_ready_ms']=seek_ms
    metrics['play_to_crossing_seconds']=round(time.perf_counter()-started,3)
    return metrics


def exercise_linked_editing(page, voice):
    """Use authored linked media and verify that editing preserves independent settings."""
    source_audio = page.evaluate("id=>trackById(id).clips[0].id", voice)
    page.locator('[data-tab="clip"]').click()
    source = page.locator(f'[data-clip="{source_audio}"]')
    source.click()
    apply(page, 'clip', 'normalization', {'targetLufs': -19}, analysis=True)
    clip = page.evaluate('sel().clip')
    assert clip['linkId'] and clip['mastering']['normalization']['gainDb'] != 0

    field = panel(page, 'clip', 'normalization').locator('[data-master-field=targetLufs]')
    field.focus()
    page.keyboard.press('Control+c')
    assert page.evaluate('timelineClipboard===null'), 'Copy shortcut escaped the numeric field'

    command(page, 'Help', 'Keyboard shortcuts…')
    page.fill('#shortcutFilter', 'Add timeline marker')
    page.click('[data-bind=addMarker]')
    page.keyboard.press('Shift+m')
    assert 'Shift+M' in page.inner_text('#shortcutStatus')
    page.get_by_role('button', name='Done', exact=True).click()
    page.evaluate('seek(atFrame(25))')
    page.locator('#timelineScroller').focus()
    page.keyboard.press('Shift+m')
    markers = page.evaluate('state.markers')
    assert [marker['positionTick'] for marker in markers] == [100100]

    source.click(button='right')
    page.locator('#timelineClipboardMenu').get_by_role('menuitem', name='Copy clips', exact=True).click()
    page.evaluate('seek(atFrame(frameIndex(duration())))')
    paste_frame = page.evaluate('frameIndex(playhead)')
    before = page.evaluate('JSON.stringify(state.tracks)')
    command(page, 'Edit', 'Paste clips')
    pairs = page.evaluate("""frame=>state.tracks.flatMap(t=>t.clips)
        .filter(c=>frameIndex(c.position)===frame&&c.linkId)""", paste_frame)
    assert sorted(c['kind'] for c in pairs) == ['audio', 'video']
    assert pairs[0]['linkId'] == pairs[1]['linkId'] != clip['linkId']
    pasted_audio = next(c for c in pairs if c['kind'] == 'audio')
    assert all(pasted_audio.get(prop) == clip.get(prop)
               for prop in ('mastering', 'volume', 'keys', 'fadeIn', 'fadeOut'))
    pasted = page.evaluate('JSON.stringify(state.tracks)')
    page.locator(f'[data-clip="{pasted_audio["id"]}"]').click()
    page.evaluate("commitEdit('move', {frames: 30})")
    moved = page.evaluate("""link=>state.tracks.flatMap(t=>t.clips)
        .filter(c=>c.linkId===link).map(c=>({...c, frame:frameIndex(c.position)}))""",
                          pasted_audio['linkId'])
    assert len(moved) == 2 and all(c['frame'] == paste_frame+30 for c in moved)
    audio = next(c for c in moved if c['kind'] == 'audio')
    assert all(audio.get(prop) == clip.get(prop)
               for prop in ('mastering', 'volume', 'keys', 'fadeIn', 'fadeOut'))
    command(page, 'Edit', 'Undo')
    assert page.evaluate('JSON.stringify(state.tracks)') == pasted
    page.locator(f'[data-clip="{pasted_audio["id"]}"]').click()
    page.evaluate('frame=>seek(atFrame(frame+90))', paste_frame)
    command(page, 'Edit', 'Split at playhead')
    tails = page.evaluate("""frame=>state.tracks.flatMap(t=>t.clips)
        .filter(c=>frameIndex(c.position)===frame&&c.linkId)""", paste_frame+90)
    assert sorted(c['kind'] for c in tails) == ['audio', 'video']
    assert tails[0]['linkId'] == tails[1]['linkId'] != pasted_audio['linkId']
    assert next(c for c in tails if c['kind'] == 'audio')['mastering'] == clip['mastering']
    page.locator(f'[data-clip="{pasted_audio["id"]}"]').click()
    warning = panel(page, 'clip', 'normalization').locator('[data-master-warning]')
    warning.wait_for(state='visible')
    assert 'measured audio changed' in warning.inner_text().lower()

    command(page, 'Edit', 'Undo')
    assert page.evaluate('JSON.stringify(state.tracks)') == pasted
    command(page, 'Edit', 'Undo')
    assert page.evaluate('JSON.stringify(state.tracks)') == before
    assert page.evaluate('state.markers') == markers
    command(page, 'Edit', 'Undo')
    assert page.evaluate('state.markers.length') == 0
    command(page, 'Edit', 'Redo')
    assert page.evaluate('state.markers') == markers
    page.evaluate('flushSave()')
    prefs = page.evaluate("async()=>{await editorPreferenceWrite;return request('editor-preferences');}")
    assert prefs['shortcuts']['addMarker'] == 'Shift+M'
    return {'copied_moved_and_split_linked_pair': True, 'stale_measurement_warning': True,
            'undo_restored_clips_and_marker': True, 'marker_tick': markers[0]['positionTick'],
            'marker_shortcut': prefs['shortcuts']['addMarker']}


def main(executable,root):
    root=root.resolve()
    root.mkdir(parents=True,exist_ok=False)
    os.environ['VLOGCRAFT_PREFERENCES_DIR']=str(root/'prefs')
    study,originals,clip,music,voice=make_study(root)
    hashes={p:sha256(p.read_bytes()).hexdigest() for p in originals}
    report={'os':platform.platform(),'sources':len(originals)}
    manual="id=>{const c=state.tracks.flatMap(t=>t.clips).find(c=>c.id===id);return [c.volume,c.fadeIn,c.fadeOut,c.keys]}"
    with session(executable,root/'author',project_path=study,offline=True) as (page,_,__,errors):
        assert not page.evaluate('hasMastering()')
        before=page.evaluate(manual,clip)
        page.get_by_role('button',name='Audio',exact=True).click()
        page.evaluate('id=>openTrackMastering(id)',voice)
        apply(page,'track','normalization',analysis=True)
        report['foreground_track']=page.evaluate("id=>trackById(id).mastering.normalization",voice)
        panel(page,'track','normalization').locator('[data-master-action=bypass]').click()
        page.wait_for_function("id=>trackById(id).mastering?.normalization?.enabled===false",arg=voice)
        page.locator(f'[data-clip="{clip}"]').click()
        page.locator('[data-tab="clip"]').click()
        apply(page,'clip','normalization',analysis=True)
        assert page.input_value('#playbackEngine')=='rendered'
        apply(page,'clip','compressor',{'thresholdDb':-17,'ratio':2,'releaseMs':160})
        page.evaluate('id=>openTrackMastering(id)',music)
        apply(page,'track','duck',{'sourceId':voice},analysis=True)
        apply(page,'master','limiter',{'ceilingDbtp':-2})
        assert page.evaluate(manual,clip)==before
        command(page,'Edit','Undo')
        assert page.evaluate("!masteringRecipe(state.output,'limiter')")
        command(page,'Edit','Redo')
        page.wait_for_function("masteringRecipe(state.output,'limiter')?.ceilingDbtp===-2")
        report['display']=page.evaluate('({dpr:devicePixelRatio,width:screen.width,height:screen.height})')
        report['receipts']=page.evaluate("""id=>{const t=state.tracks.find(t=>t.id===id);return {
          clip:t.clips[0].mastering.normalization, duckPoints:t.mastering.duck.points.length}}""",music)
        page.evaluate('flushSave()')
        assert not errors,errors
    with session(executable,root/'reopened',project_path=study,offline=True) as (page,_,__,errors):
        assert page.evaluate(manual,clip)==before and page.evaluate('hasMastering()')
        page.select_option('#previewSource','original')
        report['rendered']=monitor(page,'rendered')
        if page.locator('#playbackEngine option[value=native]').count():
            report['native']=monitor(page,'native')
        camera=page.evaluate("state.assets.find(a=>a.kind==='video').id")
        page.evaluate("id=>request('proxy','POST',{assetId:id})",camera)
        page.wait_for_function('id=>readyProxies.has(id)',arg=camera,timeout=60000)
        page.select_option('#playbackEngine','rendered')
        page.select_option('#previewSource','auto')
        report['proxy']=monitor(page,'rendered')
        page.evaluate('seek(atFrame(45))')
        page.click('#playBtn')
        page.wait_for_function('isPlaying&&frameIndex(playhead)>50')
        page.click('#playBtn')
        report['linked_editing'] = exercise_linked_editing(page, voice)
        assert not errors,errors
    reopened, recovered = load(study, server.validate_document)
    assert not recovered
    assert [m['positionTick'] for m in reopened['markers']] == [report['linked_editing']['marker_tick']]
    prefs = editor_preferences.read(root/'prefs'/'editor-preferences')
    assert prefs['shortcuts']['addMarker'] == report['linked_editing']['marker_shortcut']
    assert all(sha256(p.read_bytes()).hexdigest()==digest for p,digest in hashes.items())
    (root/'audio-study.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
    print(json.dumps(report))


def repeat_monitor(executable,root,authored):
    root=root.resolve()
    root.mkdir(parents=True,exist_ok=False)
    os.environ['VLOGCRAFT_PREFERENCES_DIR']=str(root/'prefs')
    project=root/'Replay study.vlogcraft'
    shutil.copyfile(authored,project)
    observed={}
    with session(executable,root/'replay',project_path=project,offline=True) as (page,_,__,errors):
        for engine in ('rendered','native'):
            page.select_option('#playbackEngine',engine)
            page.evaluate('seek(atFrame(frameIndex(duration())-12))')
            ready=('nativeState.prepared&&!nativeState.seeking' if engine=='native' else
                   '(renderedCurrent?.mastered&&!renderedCurrent.media.hidden&&!renderedCurrent.media.seeking&&'
                   'Math.abs(renderedCurrent.start+renderedCurrent.media.currentTime-playhead)<.045)||'
                   "(document.querySelector('#pausedProgramImage:not([hidden])')?.naturalWidth>0&&pausedDemand.frame===programmeFrame(playhead))")
            page.wait_for_function(ready,timeout=60000)
            page.click('#playBtn')
            page.wait_for_function('!isPlaying&&frameIndex(playhead)>=frameIndex(duration())-1',timeout=30000)
            page.click('#playBtn')
            page.wait_for_function('isPlaying&&frameIndex(playhead)>=6&&frameIndex(playhead)<70',timeout=30000)
            page.click('#playBtn')
            paused=page.evaluate('playhead')
            page.click('#playBtn')
            page.wait_for_function('p=>isPlaying&&playhead>p+.1',arg=paused)
            page.click('#playBtn')
            page.evaluate('seek(atFrame(4))')
            page.wait_for_function(ready,timeout=30000)
            observed[engine]=page.evaluate("({replayed:true,paused:true,seekFrame:frameIndex(playhead)})")
        assert not errors,errors
    print(json.dumps(observed))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('executable',type=Path)
    parser.add_argument('results',type=Path)
    parser.add_argument('--replay-study',type=Path,help='Copy an existing generated mastered study to verify end replay and pause/resume')
    args=parser.parse_args()
    if args.replay_study:
        repeat_monitor(args.executable,args.results,args.replay_study)
    else:
        main(args.executable,args.results)

"""Offline WebView2 acceptance with generated media and independent export decoding."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'benchmarks'))
from windows_session import session
from windows_monitor_paths import observe


def ffmpeg(*args):
    return subprocess.check_output(['ffmpeg', '-v', 'error', '-nostdin', *map(str,args)])


def sources(folder):
    camera, photo, music = [folder/name for name in ('Camera.mp4','Photograph.png','Music.wav')]
    ffmpeg('-f','lavfi','-i','color=red:s=320x180:r=30000/1001:d=2',
           '-f','lavfi','-i','sine=frequency=550:sample_rate=48000:duration=2',
           '-c:v','libx264','-c:a','aac','-shortest',camera)
    Image.new('RGB',(320,180),(0,72,200)).save(photo)
    ffmpeg('-f','lavfi','-i','sine=frequency=220:sample_rate=48000:duration=4.2',music)
    return [camera,photo,music]


def verify_export(path):
    rgb=np.frombuffer(ffmpeg('-i',path,'-map','0:v:0','-vf','scale=1:1','-fps_mode','passthrough',
                              '-pix_fmt','rgb24','-f','rawvideo','-'),np.uint8).reshape(-1,3)
    assert len(rgb)==120,len(rgb)
    for frame in (10,55):assert rgb[frame,0]>165 and rgb[frame,2]<35, (frame,rgb[frame])
    # Empty picture tracks use the editor's 0x10131a canvas.
    assert np.abs(rgb[37].astype(int)-[16,19,26]).max()<=3,rgb[37]
    assert np.abs(rgb[105].astype(int)-[0,72,200]).max()<=3,rgb[105]
    pcm=np.frombuffer(ffmpeg('-i',path,'-map','0:a:0','-ac','1','-ar','48000','-f','f32le','-'),'<f4')
    assert abs(len(pcm)-192192)<=1024,len(pcm)
    tones=[]
    for frame in (10,37,55,105):
        start=round(frame*48000*1001/30000)
        segment=pcm[start:start+4800]
        spectrum=np.abs(np.fft.rfft(segment*np.hanning(len(segment))))
        tones.append([round(float(spectrum[f//10]),2) for f in (220,550)])
    assert all(music>8 for music,camera in tones),tones
    assert min(tones[0][1],tones[2][1])>8 and max(tones[1][1],tones[3][1])<1,tones
    return dict(pictures=len(rgb),decoded_mono_samples=len(pcm),tone_magnitudes_220_550_hz=tones)


def command(page, menu, name):
    page.click('#menu'+menu)
    item=page.get_by_role('menuitem',name=name,exact=True)
    assert item.get_attribute('aria-disabled')!='true',(name,item.inner_text())
    item.click()


def export_project(page,dest):
    page.evaluate("path=>request('export','POST',{path})",str(dest))
    deadline=time.monotonic()+120
    while True:
        job=page.evaluate("request('jobs').then(j=>j.export)")
        if job['status']!='rendering' or time.monotonic()>deadline:break
        time.sleep(.2)
    assert job['status']=='done',job


def verify_preview_sources(page):
    """Use the monitor's actual media player at a frame inside the pasted camera clip."""
    aid=page.evaluate("state.tracks.flatMap(t=>t.clips).find(c=>c.kind==='video'&&frameIndex(c.position)===45).assetId")
    page.evaluate("assetId=>request('proxy','POST',{assetId})",aid)
    page.wait_for_function('assetId=>readyProxies.has(assetId)',arg=aid,timeout=60000)
    observations={}
    for mode,representation in [('original','0'),('auto','1')]:
        page.select_option('#previewSource',mode)
        page.evaluate('seek(atFrame(55))')
        page.wait_for_function("""([id,rep])=>{
          const m=document.querySelector('#previewLayers video');
          if(!m?.currentSrc || !m.readyState || m.seeking)return false;
          const u=new URL(m.currentSrc);
          return u.pathname.endsWith('/'+id) && u.searchParams.get('proxy')===rep &&
            Math.abs(m.currentTime-atFrame(15))<1/sequenceRate();
        }""",arg=[aid,representation])
        seen=observe(page,'#previewLayers video')
        assert seen['representation']==representation and seen['meanRGB']>30,seen
        observations[mode]=round(seen['time'],6)
    return observations


def verify_keyboard_focus(page):
    photo_id,clip_id=page.evaluate("""()=>{
      const photo=state.assets.find(a=>a.kind==='image');
      return [photo.id,state.tracks.flatMap(t=>t.clips).find(c=>c.assetId===photo.id).id];
    }""")
    picture=page.locator(f'[data-clip="{clip_id}"]')
    original=page.evaluate('JSON.stringify(state.tracks)')
    picture.click()
    card=page.locator(f'[data-asset="{photo_id}"] [data-select]')
    card.click()
    page.keyboard.press('Delete')
    assert page.evaluate('JSON.stringify(state.tracks)')==original
    assert page.evaluate('librarySelection.size')==1
    page.keyboard.press('Escape')
    assert page.evaluate('librarySelection.size')==0
    picture.click()
    page.locator('#timelineScroller').focus()
    page.keyboard.press('Control+d')
    assert page.evaluate('JSON.stringify(state.tracks)')!=original
    page.keyboard.press('Control+z')
    assert page.evaluate('JSON.stringify(state.tracks)')==original
    picture.click()
    page.locator('#timelineScroller').focus()
    page.locator('#timelineScroller').dispatch_event('keydown',dict(key='Delete',isComposing=True,bubbles=True))
    assert page.evaluate('JSON.stringify(state.tracks)')==original
    page.keyboard.press('Delete')
    assert not picture.count()
    page.keyboard.press('Control+z')
    assert page.evaluate('JSON.stringify(state.tracks)')==original


def main(executable,results):
    results=results.resolve()
    results.mkdir(parents=True,exist_ok=False)
    project=results/'Editing study.vlogcraft'
    os.environ['VLOGCRAFT_PREFERENCES_DIR']=str(results/'preferences')
    files=sources(results)
    hashes=[hashlib.sha256(p.read_bytes()).digest() for p in files]
    with session(executable,results/'editing',project_path=project,offline=True) as (page,_,__,errors):
        page.set_default_timeout(10000)
        result=page.evaluate("paths=>request('import','POST',{paths,autoProxy:false})",[str(p) for p in files])
        assert not result['errors'] and len(result['assets'])==3
        page.evaluate("""async()=>{
          state=await request('state');
          Object.assign(state.output,{width:320,height:180,fps:'30000/1001',encoder:'libx264',preset:'ultrafast'});
          const sources=Object.fromEntries(state.assets.map(a=>[a.kind,a]));
          const track=defaultTrack('video'),camera=clipFromAsset(sources.video,0,'video');
          camera.start=atFrame(5);camera.end=atFrame(35);
          const photo=clipFromAsset(sources.image,atFrame(90),'video');photo.end=atFrame(30);
          track.clips=[camera,photo];
          const music=clipFromAsset(sources.audio,0,'audio');music.end=atFrame(120);
          defaultTrack('audio').clips=[music];redraw();save();await flushSave();
        }""")
        camera=page.evaluate("state.tracks.flatMap(t=>t.clips).find(c=>c.kind==='video').id")
        tile=page.locator(f'[data-clip="{camera}"]')
        tile.click()
        command(page,'Edit','Advanced timeline edits…')
        page.select_option('dialog[open] [name=command]','extractAudio')
        page.get_by_role('button',name='Apply',exact=True).click()
        tile.click(button='right')
        page.locator('#timelineClipboardMenu').get_by_role('menuitem',name='Copy clips',exact=True).click()
        page.evaluate('seek(atFrame(45))')
        stable=page.evaluate("JSON.stringify(state.tracks)")
        command(page,'Edit','Paste clips')
        pasted=page.evaluate("JSON.stringify(state.tracks)")
        assert stable!=pasted
        assert page.evaluate("""()=>{const clips=state.tracks.flatMap(t=>t.clips);
          const copy=clips.filter(c=>frameIndex(c.position)===45);
          return copy.length===2 && copy.every(c=>frameIndex(c.start)===5&&c.linkId===copy[0].linkId)
            && copy[0].linkId!==clips.find(c=>c.kind==='video'&&c.position===0).linkId
            && clips.find(c=>c.kind==='audio'&&!c.linkId).position===0;
        }""")
        command(page,'Edit','Undo')
        assert page.evaluate('JSON.stringify(state.tracks)')==stable
        command(page,'Edit','Redo')
        assert page.evaluate('JSON.stringify(state.tracks)')==pasted
        copied=page.evaluate("state.tracks.flatMap(t=>t.clips).find(c=>c.kind==='video'&&frameIndex(c.position)===45).id")
        page.locator(f'[data-clip="{copied}"]').click()
        page.locator('#timelineScroller').focus()
        page.keyboard.press('Control+x')
        assert page.evaluate('JSON.stringify(state.tracks)')==stable
        page.keyboard.press('Control+z')
        assert page.evaluate('JSON.stringify(state.tracks)')==pasted
        page.evaluate('seek(atFrame(45))')
        page.keyboard.press('Control+v')
        assert page.evaluate('JSON.stringify(state.tracks)')==pasted
        assert page.locator('#toast.warn').is_visible()
        page.click('#autoAppendMedia')
        assert page.locator('#autoAppendMedia').get_attribute('aria-pressed')=='false'
        page.evaluate('seek(0)')
        command(page,'Edit','Paste clips')
        assert page.evaluate("""()=>{const clips=state.tracks.flatMap(t=>t.clips);
          return clips.filter(c=>c.linkId&&frameIndex(c.position)===30).length===2 &&
            clips.filter(c=>c.linkId&&frameIndex(c.position)===0).length===2 &&
            clips.find(c=>c.kind==='audio'&&!c.linkId).position===0;
        }""")
        command(page,'Edit','Undo')
        assert page.evaluate('JSON.stringify(state.tracks)')==pasted
        page.click('#autoAppendMedia')
        page.locator('#timelineScroller').focus()
        page.evaluate('seek(atFrame(15))')
        page.keyboard.press('m')
        page.evaluate('seek(atFrame(55))')
        command(page,'Timeline','Add timeline marker')
        command(page,'Timeline','Timeline markers…')
        page.fill('#timelineMarkerLabel','Return to camera')
        page.fill('#timelineMarkerTimecode','00:00:01:26')
        page.get_by_role('button',name='Apply Changes',exact=True).click()
        page.click('#jumpTimelineMarker')
        assert page.evaluate('frameIndex(playhead)')==56
        before=page.evaluate('[modified,undoStack.length]')
        command(page,'Timeline','Previous marker')
        assert page.evaluate('frameIndex(playhead)')==15
        command(page,'Timeline','Next marker')
        assert page.evaluate('[frameIndex(playhead),modified,undoStack.length]')==[56,*before]
        command(page,'Timeline','Timeline markers…')
        page.click('#removeTimelineMarker')
        page.keyboard.press('Escape')
        command(page,'Edit','Undo')
        assert page.evaluate('state.markers.length')==2
        command(page,'Edit','Redo')
        assert page.evaluate('state.markers.length')==1
        command(page,'Edit','Undo')
        markers=page.evaluate('state.markers')
        assert [m['positionTick'] for m in markers]==[15*4004,56*4004]
        command(page,'Help','Keyboard shortcuts…')
        page.fill('#shortcutFilter','Add timeline marker')
        page.click('[data-bind=addMarker]')
        page.keyboard.press('Control+d')
        assert 'Duplicate clips' in page.inner_text('#shortcutStatus')
        page.locator('dialog[open]').screenshot(path=str(results/'shortcut-conflict.png'))
        page.keyboard.press('Shift+m')
        assert 'Shift+M' in page.inner_text('#shortcutStatus')
        page.get_by_role('button',name='Done',exact=True).click()
        page.click('#menuTimeline')
        assert 'Shift+M' in page.get_by_role('menuitem',name='Add timeline marker',exact=True).inner_text()
        page.keyboard.press('Escape')
        assert page.evaluate("document.activeElement.id")== 'menuTimeline'
        command(page,'Help','Editing guide, shortcuts and about…')
        assert 'Shift+M' in page.inner_text('#effectiveShortcuts')
        page.keyboard.press('Escape')
        search=page.locator('#searchAssets')
        search.fill('Ordinary text')
        search.press('Control+a');search.press('Control+c');search.press('Control+x');search.press('Control+v')
        assert search.input_value()=='Ordinary text'
        search.press('Shift+m')
        assert page.evaluate('state.markers')==markers
        search.fill('')
        page.locator('#timelineScroller').focus()
        page.keyboard.press('m')
        assert page.evaluate('state.markers')==markers
        page.keyboard.press('Shift+m')
        assert page.evaluate('state.markers.length')==3
        page.keyboard.press('Control+z')
        assert page.evaluate('state.markers')==markers
        page.evaluate("seek(atFrame(5))")
        page.click('#playBtn')
        page.wait_for_function('isPlaying&&frameIndex(playhead)>9')
        page.click('#playBtn')
        await_saved=page.evaluate('async()=>{await flushSave();await editorPreferenceWrite;return modified===persisted}')
        assert await_saved
        display=page.evaluate('({dpr:devicePixelRatio,width:innerWidth,height:innerHeight})')
        page.evaluate("seek(atFrame(10))")
        for width,height in [(1366,768),(1920,1080)]:
            page.set_viewport_size(dict(width=width,height=height))
            command(page,'Timeline','Timeline markers…')
            rect=page.locator('#timelineMarkersDialog').bounding_box()
            assert 0<=rect['x'] and rect['x']+rect['width']<=width+1
            page.screenshot(path=str(results/f'markers-{width}.png'))
            page.keyboard.press('Escape')
        command(page,'Help','Keyboard shortcuts…')
        page.fill('#shortcutFilter','timeline')
        page.screenshot(path=str(results/'shortcuts.png'))
        page.keyboard.press('Escape')
        assert not errors,errors
    with session(executable,results/'reopened',project_path=project,offline=True) as (page,_,__,errors):
        assert page.evaluate('state.markers')==markers
        assert page.evaluate("state.tracks.flatMap(t=>t.clips).filter(c=>frameIndex(c.position)===45&&c.linkId).length")==2
        command(page,'Help','Keyboard shortcuts…')
        assert page.inner_text('[data-bind=addMarker]')=='Shift+M'
        page.click('#resetShortcuts')
        assert page.inner_text('[data-bind=addMarker]')=='M'
        page.keyboard.press('Escape')
        verify_keyboard_focus(page)
        preview=verify_preview_sources(page)
        dest=results/'edited.mp4'
        export_project(page,dest)
        assert not errors,errors
    export=verify_export(dest)
    assert hashes==[hashlib.sha256(p.read_bytes()).digest() for p in files]
    print(json.dumps(dict(display=display,emulated_viewports=[[1366,768],[1920,1080]],export=export,
                          preview_source_seconds=preview,marker_ticks=[m['positionTick'] for m in markers],
                          unchanged_sources=len(files))))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('executable',type=Path)
    parser.add_argument('results',type=Path)
    args=parser.parse_args()
    main(args.executable,args.results)

"""Paired installed visual checkpoints using a generated landscape film, voice/music and captions."""
import argparse
import io
import json
import os
from pathlib import Path
import subprocess
import wave

import numpy as np
from PIL import Image, ImageDraw

from windows_workspace import session


def generate(folder):
    """Use only mathematical scenery, generated samples and local codecs."""
    folder.mkdir(parents=True, exist_ok=True)
    names = ('East ridge', 'Glacial tarn', 'Evening pass')
    files = [folder/(name+'.mp4') for name in names]
    bed = folder/'Field notes.wav'
    for i, video in enumerate(files):
        if video.exists():
            continue
        w, h = 960, 540
        rng = np.random.default_rng(42+i)
        x = np.arange(w)
        y = np.arange(h)[:,None]
        colors = np.array([[[94,145,159],[232,195,150]],[[85,121,147],[204,193,166]],
                           [[106,109,143],[244,177,128]]])[i]
        sky = np.broadcast_to(colors[0]+(colors[1]-colors[0])*np.minimum(1,y/h*1.6)[:,:,None], (h,w,3)).copy()
        mist = rng.normal(0,1.15,(h,w,1))
        img = Image.fromarray(np.uint8(np.clip(sky+mist,0,255)))
        draw = ImageDraw.Draw(img)
        sunx = 720-i*160
        draw.ellipse((sunx,104,sunx+36,140), fill=(249,225,182))
        for layer, tone in enumerate([(139,153,151),(99,125,133),(62,92,102),(40,71,77),(23,50,53)]):
            knots = np.arange(-90,w+100,68+layer*6)
            ridge = (h*(.41+.101*layer) + rng.uniform(-45,40,len(knots))
                     + np.cos(knots/(83+7*i)+layer*1.9)*(49-5*layer))
            top = np.interp(x,knots,ridge)+rng.normal(0,.8,w)
            draw.polygon([(n,round(v)) for n,v in zip(x,top)]+[(w,h),(0,h)],fill=tone)
            for k in range(1,len(knots)-1):
                if ridge[k]>=ridge[k-1] or ridge[k]>=ridge[k+1]:
                    continue
                a,b=int(knots[k]),round(ridge[k])
                draw.polygon([(a,b),(a+24,b+10),(a+65,b+62),(a+20,b+34)],
                             fill=tuple(min(255,v+12) for v in tone))
        frame=folder/(names[i]+'.png')
        img.save(frame)
        subprocess.run(['ffmpeg','-nostdin','-v','error','-loop','1','-i',str(frame),
                        '-f','lavfi','-i',f'sine=f={230+90*i}:r=48000:d=4',
                        '-t','4','-vf',"zoompan=z='1+on*.0006':d=1:s=960x540:fps=30",
                        '-c:v','libx264','-preset','veryfast','-pix_fmt','yuv420p',
                        '-c:a','aac','-movflags','+faststart',str(video)],check=True)
    if not bed.exists():
        t=np.arange(12*48000)/48000
        samples=np.sin(t*2*np.pi*145)*(.1+.08*np.sin(t*3)**2)*(.6+.4*np.sin(t*13))
        with wave.open(str(bed),'wb') as sound:
            sound.setparams((1,2,48000,0,'NONE','not compressed'))
            sound.writeframes((samples*32767).astype('<i2').tobytes())
    return [str(p.resolve()) for p in [*files,bed]]


def populate(page,paths):
    page.evaluate('paths=>importNative(paths)',paths)
    page.wait_for_function('state.assets.length===4 && !!sel()')
    return page.evaluate("""() => {
      const footage=state.assets.filter(a=>a.kind==='video');
      const sound=state.assets.find(a=>a.kind==='audio');
      const [overlay,picture]=state.tracks.filter(t=>t.type==='video');
      const [music,original]=state.tracks.filter(t=>t.type==='audio');
      picture.clips=footage.map((a,i)=>clipFromAsset(a,4*i,'video'));
      original.clips=footage.map((a,i)=>clipFromAsset(a,4*i,'audio'));
      music.clips=[clipFromAsset(sound,0,'audio')];
      overlay.role='captions';overlay.name='English captions';
      overlay.clips=[newTextClip('caption',135,224,'The last light on the ridge.',captionStyleDefaults)];
      state.markers=[{id:'sunrise',positionTick:240000,label:'Ridge cut'},{id:'outro',positionTick:960000,label:'End music'}];
      state.name='North ridge';redraw();seek(5.5);select(picture.clips[1].id);save();
      return picture.clips[1].id;
    }""")


def settle(page):
    page.wait_for_function("!$('toast').classList.contains('visible')")
    page.evaluate("()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)))")


def check_drafts(page, results):
    signature="()=>JSON.stringify([state.output,state.tracks,undoStack,redoStack,editingIds()])"
    output=page.evaluate(signature)
    page.select_option('#sequenceAspect','custom')
    page.fill('#sequenceWidth','2048')
    for name in ('Audio','Color','Edit'):
        page.locator('[data-workspace-preset="'+name+'"]').click()
    assert page.locator('#sequenceWidth').input_value()=='2048'
    assert page.evaluate(signature)==output
    page.locator('[data-tab=clip]').click()
    caption=page.evaluate("state.tracks.find(t=>t.role==='captions').clips[0].id")
    page.evaluate("id=>select(id)",caption)
    output=page.evaluate(signature)
    page.fill('#graphicText','Unapplied caption draft')
    page.locator('#graphicText').evaluate('n=>n.setSelectionRange(2,7)')
    # Workspace commands invoked while the editor owns keyboard focus.
    for name in ('Audio','Edit'):
        page.evaluate("name=>document.querySelector('[data-workspace-preset='+name+']').click()",name)
    assert page.locator('#graphicText').input_value()=='Unapplied caption draft'
    assert page.locator('#graphicText').evaluate('e=>[e.selectionStart,e.selectionEnd]')==[2,7]
    assert page.evaluate(signature)==output
    # Pointer switching moves focus to the workspace control before remounting.
    page.locator('#graphicText').focus()
    page.locator('#graphicText').evaluate("n=>n.setSelectionRange(3,8,'backward')")
    for name in ('Audio','Edit'):
        page.locator('[data-workspace-preset="'+name+'"]').click()
    assert page.locator('#graphicText').input_value()=='Unapplied caption draft'
    assert page.locator('#graphicText').evaluate(
        'e=>[e.selectionStart,e.selectionEnd,e.selectionDirection]')==[3,8,'backward']
    assert page.locator('[data-workspace-preset="Edit"]').evaluate('e=>e===document.activeElement')
    assert page.evaluate(signature)==output
    page.locator('#inspectorContent').screenshot(path=str(results/'caption-draft.png'))


def run(exe, results, media, refined=False):
    results=results.resolve()
    results.mkdir(parents=True,exist_ok=False)
    os.environ['VLOGCRAFT_PREFERENCES_DIR']=str(results/'preferences')
    sources=generate(media.resolve())
    project=results/'North ridge.vlogcraft'
    with session(exe,results/'session',project_path=project,offline=True) as (page,proc,_,errors):
        page.set_default_timeout(12000)
        physical=page.evaluate('({width:innerWidth,height:innerHeight,dpr:devicePixelRatio})')
        page.locator('[data-tab=project]').click()
        settle(page)
        page.screenshot(path=str(results/'empty.png'))
        selected=populate(page,sources)
        page.locator('[data-tab=clip]').click()
        page.locator('#previewSource').select_option('original')
        page.evaluate("seek(5.5)")
        page.wait_for_timeout(500)
        diagnostics=page.evaluate("""()=>({engine:$('playbackEngine').value,playhead,visible:[...document.querySelectorAll('video')]
            .map(v=>({ready:v.readyState,seeking:v.seeking,id:v.id,rendered:!!v.getClientRects().length,error:v.error?.code}))})""")
        print('Monitor state',diagnostics,flush=True)
        page.wait_for_function("""()=>[...document.querySelectorAll('#previewStage video')].some(v=>v.readyState>=2 && !v.seeking)""",timeout=30000)
        page.wait_for_function("Array.from(document.querySelectorAll('.asset-thumb img')).every(i=>i.complete && i.naturalWidth)")
        page.evaluate("flushSave()")
        settle(page)
        strip=page.locator('.audio-clip .clip-bg').first
        if refined:
            page.wait_for_function("""()=>getComputedStyle(document.querySelector('.audio-clip .clip-bg')).backgroundImage!=='none'""")
        pixels=np.asarray(Image.open(io.BytesIO(strip.screenshot())).convert('RGB')).astype(int)
        # The waveform raster has purple ink on the muted audio track.
        waveform_pixels=int(np.sum((pixels[:,:,2]-pixels[:,:,1]>24)&(pixels[:,:,0]-pixels[:,:,1]>4)))
        if refined:
            assert waveform_pixels>100,('visible waveform ink',waveform_pixels)
        page.screenshot(path=str(results/'edit.png'))
        viewport=page.locator('.timeline-scroller').bounding_box()
        headers=page.locator('.track-head').evaluate_all("els=>els.map(e=>{const r=e.getBoundingClientRect();return [r.y,r.bottom]})")
        for preset in ('Color','Audio','Edit'):
            page.locator('[data-workspace-preset="'+preset+'"]').click()
            settle(page)
            if preset!='Edit':
                page.screenshot(path=str(results/(preset.lower()+'.png')))
        page.locator('[data-tab=project]').click()
        page.locator('#inspectorContent').screenshot(path=str(results/'project.png'))
        page.click('#exportBtn')
        page.wait_for_function("!$('startRender').disabled",timeout=30000)
        page.locator('.export-dialog').screenshot(path=str(results/'export.png'),
            mask=[page.locator('#exportPath')],mask_color='#252525')
        page.keyboard.press('Escape')
        assert page.evaluate('sel()?.clip.id')==selected
        if refined:
            check_drafts(page,results)
        assert not errors,errors
    result=dict(physical=physical,track_headers=headers,timeline=viewport,waveform_pixels=waveform_pixels)
    if refined:
        assert len(headers)==4 and headers[-1][1]<=viewport['y']+viewport['height']-8,result
    (results/'results.json').write_text(json.dumps(result,indent=2),encoding='utf8')


if __name__=='__main__':
    args=argparse.ArgumentParser(description=__doc__)
    for key in ('exe','results','media'):
        args.add_argument(key,type=Path)
    args.add_argument('--refined',action='store_true')
    run(**vars(args.parse_args()))

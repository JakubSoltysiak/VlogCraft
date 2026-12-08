"""Installed point selection, keyboard focus pixels and disabled action states."""
import argparse
import io
import json
import os
from pathlib import Path
import subprocess

import numpy as np
from PIL import Image, ImageDraw

from windows_workspace import session


def chart_files(root):
    chart=Image.new('RGB',(640,360),'black')
    draw=ImageDraw.Draw(chart)
    draw.rectangle((320,0,639,179),fill='white')
    draw.rectangle((0,180,319,359),fill='#808080')
    for y in range(180,360,12):
        for x in range(320,640,12):
            draw.rectangle((x,y,x+11,y+11),fill='white' if ((x-320)//12+(y-180)//12)%2 else '#202020')
    png=root/'Luminance chart.png'
    chart.save(png)
    source=root/'Tracking chart.mp4'
    subprocess.run(['ffmpeg','-nostdin','-v','error','-loop','1','-i',str(png),'-t','2',
                    '-c:v','libx264','-pix_fmt','yuv420p',str(source)],check=True)
    return [str(source),str(png)]


def luminance(rgb):
    rgb=rgb.astype(float)/255
    rgb=np.where(rgb<=.04045,rgb/12.92,((rgb+.055)/1.055)**2.4)
    return rgb@np.array([.2126,.7152,.0722])


def focus_pixels(page,selector,root,name,strict):
    element=page.locator(selector)
    element.scroll_into_view_if_needed()
    page.mouse.move(1,1)
    element.evaluate('e=>e.blur()')
    before=np.asarray(Image.open(io.BytesIO(element.screenshot())).convert('RGB'))
    # Enter keyboard modality before focusing the exact reachable action.
    page.keyboard.press('Tab')
    element.focus()
    assert element.evaluate("e=>e===document.activeElement && e.matches(':focus-visible')")
    data=element.screenshot()
    (root/(name+'-focus.png')).write_bytes(data)
    after=np.asarray(Image.open(io.BytesIO(data)).convert('RGB'))
    height,width=after.shape[:2]
    xa,xb=width//3,2*width//3
    a,b=luminance(before),luminance(after)
    contrast=(np.maximum(a,b)+.05)/(np.minimum(a,b)+.05)
    bands=[float(np.max(contrast[band,xa:xb],axis=0).min()) for band in (slice(0,10),slice(height-10,height))]
    if strict:
        assert min(bands)>=3,(name,bands)
    return [round(v,2) for v in bands]


def disabled(page,selector,root,name,strict):
    item=page.locator(selector)
    assert item.is_disabled()
    def appearance():
        return item.evaluate("""e=>{const s=getComputedStyle(e);
          return [s.backgroundColor,s.color,s.borderTopColor,s.boxShadow]}""")
    page.mouse.move(1,1)
    state=appearance()
    item.hover(force=True)
    hover=appearance()
    page.mouse.down()
    try:
        pressed=appearance()
    finally:
        page.mouse.up()
    item.screenshot(path=str(root/(name+'-disabled.png')))
    if strict:
        assert state==hover==pressed,(selector,state,hover,pressed)
    return dict(rest=state,hover=hover,pressed=pressed)


def run(exe,root,baseline=False):
    root=root.resolve()
    root.mkdir(parents=True,exist_ok=False)
    os.environ['VLOGCRAFT_PREFERENCES_DIR']=str(root/'prefs')
    files=chart_files(root)
    report={'focus':{},'disabled':{},'tracking':{}}
    with session(exe,root/'session',offline=True) as (page,_,__,errors):
        page.set_default_timeout(12000)
        page.evaluate('paths=>importNative(paths)',files)
        page.wait_for_function('state.assets.length===2')
        clip=page.evaluate("""()=>{
          const [upper,lower]=state.tracks.filter(t=>t.type==='video');
          const video=clipFromAsset(state.assets.find(a=>a.kind==='video'));
          upper.clips=[clipFromAsset(state.assets.find(a=>a.kind==='image'))];
          lower.clips=[video];redraw();select(video.id);seek(0);return video.id;
        }""")
        page.evaluate('flushSave()')
        def menu(group,text):
            page.locator('#menu'+group).click()
            page.get_by_role('menuitem',name=text,exact=True).click()
        report['focus']['export']=focus_pixels(page,'#exportBtn',root,'export',not baseline)
        held=[]
        def hold_encoder_query(route):
            held.append(route)
        page.route('**/api/encoders',hold_encoder_query)
        page.keyboard.press('Enter')
        page.wait_for_function("!$('exportModal').hidden && $('startRender').disabled")
        report['disabled']['loading_encoders']=disabled(page,'#startRender',root,'export-busy',not baseline)
        for route in held:
            route.continue_()
        page.unroute('**/api/encoders',hold_encoder_query)
        page.wait_for_function("!$('startRender').disabled",timeout=30000)
        report['focus']['dialog']=focus_pixels(page,'#startRender',root,'dialog',not baseline)
        page.emulate_media(forced_colors='active')
        report['forced_colors']=page.locator('#startRender').evaluate("e=>[getComputedStyle(e).outlineStyle,getComputedStyle(e).outlineWidth,e.matches(':focus-visible')]")
        assert report['forced_colors'][0]!='none' and report['forced_colors'][2]
        page.emulate_media(forced_colors='none')
        page.keyboard.press('Escape')
        assert page.evaluate("document.activeElement.id")== 'exportBtn'
        history=page.evaluate("JSON.stringify([state.tracks,undoStack,redoStack])")
        page.evaluate("select(null)")
        page.click('#menuEdit')
        report['disabled']['duplicate']=disabled(page,'#duplicateBtn',root,'duplicate',not baseline)
        page.keyboard.press('Escape')
        tile=page.locator('.track-clip').first
        tile.click(button='right')
        report['disabled']['paste']=disabled(page,'#timelineClipboardMenu [aria-label="Paste clips at playhead"]',root,'paste',not baseline)
        page.keyboard.press('Escape')
        assert page.evaluate("JSON.stringify([state.tracks,undoStack,redoStack])")==history
        menu('Tools','Local performance diagnostics…')
        report['disabled']['recommendation']=disabled(page,'#performanceApply',root,'recommendation',not baseline)
        page.keyboard.press('Escape')
        menu('Tools','AI Director…')
        report['disabled']['approve']=disabled(page,'#applyAiBtn',root,'approve',not baseline)
        page.keyboard.press('Escape')
        before=page.evaluate('JSON.stringify(state.tracks)')
        page.evaluate("id=>{select(id);openMotion()}",clip)
        page.locator('#motionMode').select_option('track')
        image=page.locator('#motionFrame img')
        page.wait_for_function("document.querySelector('#motionFrame img')?.naturalWidth>0")
        report['disabled']['motion']=disabled(page,'#motionRun',root,'motion',not baseline)
        size=image.bounding_box()
        for label,x,y in [('black',.25,.25),('white',.75,.25),('gray',.25,.75),('pattern',.75,.75)]:
            image.click(position={'x':size['width']*x,'y':size['height']*y})
            assert page.locator('#motionRun').is_enabled()
            target=page.locator('#motionFrame i')
            rect=target.bounding_box()
            error=max(abs(rect['x']+rect['width']/2-(size['x']+size['width']*x)),
                      abs(rect['y']+rect['height']/2-(size['y']+size['height']*y)))
            assert error<1.6,(label,error)
            capture=page.screenshot(clip={'x':rect['x']-4,'y':rect['y']-4,'width':rect['width']+8,'height':rect['height']+8})
            (root/('target-'+label+'.png')).write_bytes(capture)
            colors=np.asarray(Image.open(io.BytesIO(capture)).convert('RGB'))
            black=int(np.sum(colors.max(axis=2)<25));white=int(np.sum(colors.min(axis=2)>230))
            if not baseline:
                assert min(black,white)>18,(label,black,white)
            report['tracking'][label]=[round(error,3),black,white]
        page.locator('dialog.motion-dialog').screenshot(path=str(root/'tracking-dialog.png'))
        page.locator('#motionMode').select_option('stabilize')
        if not baseline:
            assert page.locator('#motionFrame i').is_hidden()
        page.keyboard.press('Escape')
        assert page.evaluate('JSON.stringify(state.tracks)')==before
        assert not errors,errors
    (root/'results.json').write_text(json.dumps(report,indent=2),encoding='utf8')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('exe',type=Path)
    parser.add_argument('root',type=Path)
    parser.add_argument('--baseline',action='store_true')
    run(**vars(parser.parse_args()))

"""Installed decision, timeline thumbnail and task-dialog checks with generated media only."""
import argparse
import io
import json
import os
from pathlib import Path
from PIL import Image

from windows_workspace import slates
from windows_session import session
from windows_ui_geometry import PAIRS, luminance


def run(exe, results):
    results = results.resolve()
    results.mkdir(parents=True,exist_ok=False)
    os.environ['VLOGCRAFT_PREFERENCES_DIR'] = str(results/'preferences')
    sources=slates(results/'generated')
    with session(exe,results/'session',offline=True) as (page,_,__,errors):
        page.set_default_timeout(12000)
        page.evaluate('paths=>importNative(paths)',sources)
        page.wait_for_function('state.assets.length===6 && editingIds().length===1')
        clip_id=page.evaluate("""() => {
          const c=state.tracks.flatMap(t=>t.clips).find(c=>assetById(c.assetId)?.name==='Study 02.png');
          seek(c.position+.5);select(c.id);return c.id;
        }""")
        item=page.locator(f'[data-clip="{clip_id}"]')
        item.scroll_into_view_if_needed()
        # Verify the actual painted timeline chip against the generated second slate.
        picture = item.locator('.clip-bg')
        page.wait_for_function("""id=>{
          const el=document.querySelector('[data-clip="'+id+'"] .clip-bg');
          const asset=assetById(sel().clip.assetId);
          const library=document.querySelector('[data-asset="'+asset.id+'"] .asset-thumb img');
          return library.complete && library.naturalWidth && getComputedStyle(el).backgroundImage.includes(library.src);
        }""",arg=clip_id)
        raster=Image.open(io.BytesIO(picture.screenshot())).convert('RGB')
        count=sum(max(abs(v-k) for v,k in zip(px,(178,142,114)))<=10 for px in raster.getdata())
        assert count>=raster.width*raster.height*.025,(count,raster.size)
        picture.screenshot(path=str(results/'thumbnail.png'))
        pairs=[]
        def check_contrast(targets):
            for selector,prop,fg,bg in page.evaluate(PAIRS,targets):
                light,dark=sorted((luminance(fg),luminance(bg)),reverse=True)
                ratio=(light+.05)/(dark+.05)
                pairs.append([selector,prop,round(ratio,2)])
                assert ratio >= (4.5 if prop=='color' else 3), pairs[-1]
        check_contrast([('.track-clip.selected .clip-content strong','color'),('.timecode','color')])
        def menu(group,label):
            page.locator('#menu'+group).click()
            page.get_by_role('menuitem',name=label,exact=True).click()
        def snap(name,selector=None):
            if selector:
                page.locator(selector).screenshot(path=str(results/(name+'.png')))
            else:
                page.screenshot(path=str(results/(name+'.png')))
        menu('Timeline','Add timeline marker')
        menu('Timeline','Timeline markers…')
        check_contrast([('#timelineMarkerList button','color')])
        snap('markers','dialog[open]')
        page.keyboard.press('Escape')
        assert page.locator('#timelineMarkersDialog').is_hidden()
        # Start an actual trim, capture feedback, then abandon it with Escape.
        before=page.evaluate('JSON.stringify(state.tracks)')
        grip=item.locator('[data-handle=right]')
        grip.scroll_into_view_if_needed()
        rect=grip.bounding_box()
        x,y=rect['x']+rect['width']/2,rect['y']+rect['height']/2
        page.mouse.move(x,y);page.mouse.down();page.mouse.move(x-24,y,steps=4)
        snap('trim','#timelinePane')
        page.keyboard.press('Escape');page.mouse.up()
        assert page.evaluate('JSON.stringify(state.tracks)')==before
        for group,label,name,selector in (
            ('Clip','Source monitor…','source','dialog[open]'),
            ('Clip','Motion presets…','motion','dialog[open]'),
            ('Clip','Transitions…','transitions','dialog[open]'),
            ('Tools','Local performance diagnostics…','diagnostics','#performanceModal .dialog'),
            ('Help','Editing guide, shortcuts and about…','guide','#helpModal .dialog'),
        ):
            menu(group,label)
            snap(name,selector)
            page.keyboard.press('Escape')
        menu('File','Project switcher…')
        page.locator('#projectSwitcher').screenshot(path=str(results/'switcher.png'),
            mask=[page.locator('#currentProjectPath'),page.locator('.project-row small')],mask_color='#333333')
        page.keyboard.press('Escape')
        menu('Tools','AI Director…')
        proposal=page.evaluate("""()=>({schema:'vlogcraft.timeline/1',actions:[{type:'edit_clip',
                    trackId:sel().track.id,clipId:sel().clip.id,set:{grade:'warm'}}]})""")
        page.fill('#proposalJson',json.dumps(proposal))
        page.click('#previewAiBtn')
        page.wait_for_function("!$('applyAiBtn').disabled")
        page.click('#applyAiBtn')
        decision=page.get_by_role('dialog',name='Apply previewed edits?')
        assert decision.get_by_role('button',name='Cancel').evaluate('n=>n===document.activeElement')
        check_contrast([('#decisionTitle','color'),('#decisionMessage','color'),('.decision-form .primary','color')])
        snap('approval','dialog.decision-dialog')
        page.keyboard.press('Escape')
        assert page.evaluate('JSON.stringify(state.tracks)')==before
        page.click('#applyAiBtn')
        decision.get_by_role('button',name='Apply edits').click()
        page.wait_for_function("id=>state.tracks.flatMap(t=>t.clips).find(c=>c.id===id)?.grade==='warm'",arg=clip_id)
        page.click('#undoAiBtn')
        page.get_by_role('dialog',name='Undo last AI changes?').get_by_role('button',name='Undo AI edits').click()
        page.wait_for_function("id=>state.tracks.flatMap(t=>t.clips).find(c=>c.id===id)?.grade==='neutral'",arg=clip_id)
        assert not errors,errors
    (results/'results.json').write_text(json.dumps({'thumbnail_raster_pixels':count,'thumbnail_size':raster.size,
        'cancel_trim_preserves_tracks':True,'proposal_cancel_apply_undo':True,'contrast':pairs}),encoding='utf8')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('exe',type=Path)
    parser.add_argument('results',type=Path)
    args=parser.parse_args()
    run(args.exe,args.results)


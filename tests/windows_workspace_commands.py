"""Exercise relocated File, Edit, Timeline and View commands through a packaged WebView."""
import argparse
import ctypes
from ctypes import wintypes
import hashlib
from pathlib import Path
import sys
import wave

from PIL import Image

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'benchmarks'),str(ROOT/'tests')]
from windows_session import session
from windows_project_switcher import window
from windows_export_workflow import native_dialog,complete_dialog


def main(executable,results):
    results=results.resolve()
    results.mkdir(parents=True,exist_ok=False)
    photo=results/'Slate.png'
    Image.new('RGB',(320,180),(70,103,122)).save(photo)
    audio=results/'Silence.wav'
    with wave.open(str(audio),'wb') as wav:
        wav.setparams((1,2,48000,0,'NONE','uncompressed'))
        wav.writeframes(bytes(2*48000))
    protected={p:hashlib.sha256(p.read_bytes()).digest() for p in (photo,audio)}
    with session(executable,results/'desktop',offline=True) as (page,_,project,errors):
        page.set_default_timeout(12000)
        pid=wintypes.DWORD()
        ctypes.windll.user32.GetWindowThreadProcessId(wintypes.HWND(window(project)),ctypes.byref(pid))
        def command(menu,label):
            page.click('#menu'+menu)
            page.get_by_role('menuitem',name=label,exact=True).click()
        def setting(menu,id_,value):
            page.click('#menu'+menu)
            page.locator('#'+id_).select_option(value)
        for label in ('New project…','Open project…','Save as…'):
            command('File',label)
            dialog=native_dialog(pid.value)
            assert ctypes.windll.user32.PostMessageW(wintypes.HWND(dialog),0x10,0,0)
            page.wait_for_function("document.activeElement.id==='projectMenu'")
        command('File','Project switcher…')
        page.wait_for_selector('#projectSwitcher:visible')
        page.keyboard.press('Escape')
        command('File','Link media…')
        complete_dialog(native_dialog(pid.value),photo)
        page.wait_for_function("state.assets.length===1")
        page.locator('.asset-card [data-add]').click()
        page.wait_for_function("!$('transferOverlay').offsetWidth && sel()?.clip.kind==='image'")
        with page.expect_file_chooser() as chooser:
            command('File','Copy media into project…')
        chooser.value.set_files(str(audio))
        page.wait_for_function("state.assets.length===2 && sel()?.clip.kind==='audio' && $('transferOverlay').hidden")
        command('Clip','Audio adjustments')
        assert page.locator('[data-prop="volume"]').is_visible()
        command('File','Save project')
        page.wait_for_function('modified===persisted')
        command('File','Export…')
        page.wait_for_selector('#exportModal:visible')
        page.keyboard.press('Escape')
        command('Timeline','Toggle snapping')
        assert page.locator('#snapBtn').get_attribute('aria-pressed')=='false'
        command('Timeline','Toggle snapping')
        setting('Timeline','snapGrid','1')
        assert page.locator('#snapGrid').input_value()=='1'
        setting('Timeline','timelineFollow','center')
        command('Timeline','Toggle append / insert')
        assert page.evaluate('!autoAppendMedia')
        command('Timeline','Toggle append / insert')
        z=page.evaluate('zoom')
        command('View','Zoom timeline in')
        assert page.evaluate('zoom')>z
        command('View','Zoom timeline out')
        assert page.evaluate('zoom')==z
        for name in ('Audio','Color','Export','Edit'):
            command('View',name+' workspace')
            assert page.locator('#workspacePreset').input_value()==name
            if name=='Export':page.keyboard.press('Escape')
        photo_clip=page.locator('.track-clip:not(.audio-clip)').first
        photo_clip.click()
        page.locator('#menuClip').focus()
        page.keyboard.press('Space')
        trim=page.get_by_role('menuitem',name='Trim and source timing',exact=True)
        trim.focus()
        page.keyboard.press('Enter')
        assert page.locator('details[open] [data-prop=duration]').is_visible()
        command('Edit','Insert from source…')
        assert page.locator('#sourcePlacement').input_value()=='insert'
        page.keyboard.press('Escape')
        tracks=page.evaluate('JSON.stringify(state.tracks)')
        for label in ('Split at playhead','Delete selection','Ripple delete'):
            photo_clip.click()
            page.evaluate('seek(1)')
            command('Edit',label)
            assert page.evaluate('JSON.stringify(state.tracks)')!=tracks, label
            command('Edit','Undo')
            assert page.evaluate('JSON.stringify(state.tracks)')==tracks
        photo_clip.click()
        command('Edit','Advanced timeline edits…')
        page.wait_for_selector('dialog[open] [name=command]')
        page.keyboard.press('Escape')
        page.click('#menuView')
        page.locator('#commandMenu select[aria-label="Preview media"]').select_option('original')
        assert page.locator('#previewSource').input_value()=='original'
        page.click('#menuView')
        page.locator('#commandMenu select[aria-label="Playback engine"]').select_option('interactive')
        page.keyboard.press('Escape')
        page.click('#menuView')
        page.click('#referenceButton')
        page.wait_for_selector('#referenceImage:visible')
        setting('View','scopeChoice','waveform')
        page.wait_for_selector('#scopeCanvas:visible')
        assert not errors,errors
    assert all(hashlib.sha256(p.read_bytes()).digest()==sha for p,sha in protected.items())
    print('Native project dialogs, linked/copied media, selection and timeline transactions, scope and view commands passed.')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('executable',type=Path)
    parser.add_argument('results',type=Path)
    args=parser.parse_args()
    main(args.executable,args.results)

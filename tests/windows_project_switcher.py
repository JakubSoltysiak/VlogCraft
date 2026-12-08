"""Exercise desktop project switching with native pickers and an active original-window export."""
import argparse
import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT),str(ROOT/'benchmarks'),str(ROOT/'tests')]
from project_history import ProjectHistory, project_key
from windows_export_workflow import native_dialog, complete_dialog
from windows_session import session
import server
import timing


def window(path):
    user=ctypes.windll.user32
    found=[]
    callback=ctypes.WINFUNCTYPE(wintypes.BOOL,wintypes.HWND,wintypes.LPARAM)
    def match(hwnd,_):
        if user.GetPropW(wintypes.HWND(hwnd),'VlogCraftStudio.'+project_key(path)):
            found.append(hwnd)
            return False
        return True
    user.EnumWindows(callback(match),0)
    return found[0] if found else None


def wait_for(predicate):
    until=time.monotonic()+35
    while time.monotonic()<until:
        if predicate():
            return
        time.sleep(.1)
    raise AssertionError('Timed out waiting for owned project window')


def close_child(path):
    hwnd=window(path)
    if hwnd:
        assert ctypes.windll.user32.PostMessageW(wintypes.HWND(hwnd),0x10,0,0)
        wait_for(lambda:not window(path))


def run(exe,results):
    results=results.resolve()
    results.mkdir(parents=True,exist_ok=False)
    owner=results/'Editing.vlogcraft'
    target=results/'Other.vlogcraft'
    new=results/'New film.vlogcraft'
    duplicate=results/'Current copy.vlogcraft'
    moved=results/'Located.vlogcraft'
    dest=results/'switch-during-export.mp4'
    state=server.default_state()
    state['name']='Editing'
    state['output'].update(width=1280,height=720,fps=30,preset='medium',encoder='libx264')
    clip=server.default_title()
    clip.update(text='Project switching',end=8)
    state['tracks'][0]['clips']=[clip]
    owner.write_text(json.dumps(timing.encode(state)),encoding='utf8')
    state['markers']=[dict(id='other-marker',label='Other project only',positionTick=120000)]
    target.write_text(json.dumps(timing.encode(state)),encoding='utf8')
    pref=results/'prefs'
    os.environ['VLOGCRAFT_PREFERENCES_DIR']=str(pref)
    history=ProjectHistory(pref)
    history.visit(target)
    report=[]
    with session(exe,results/'first',offline=True,project_path=owner) as (page,proc,_,errors):
        page.set_default_timeout(16000)
        def trace_request(req):
            if req.url.endswith('/api/desktop'):
                print('desktop',req.post_data_json.get('action'),req.post_data_json.get('operation'),flush=True)
        page.on('request',trace_request)
        def menu():
            page.click('#projectMenu')
            page.locator('#projectSwitcher').wait_for(state='visible')
        def choose(command, path, decision=None):
            if page.locator('#menuFile').count() and command=='open':
                page.click('#menuFile')
                page.get_by_role('menuitem',name='Open project…',exact=True).click()
            else:
                menu()
                page.click('[data-command="'+command+'"]')
            complete_dialog(native_dialog(native_pid.value),path)
            if decision:
                page.click('#switchUnsaved button[value="'+decision+'"]')
            if decision!='cancel':
                wait_for(lambda:window(path))
        try:
            wait_for(lambda:window(owner))
            native_pid=wintypes.DWORD()
            ctypes.windll.user32.GetWindowThreadProcessId(wintypes.HWND(window(owner)),ctypes.byref(native_pid))
            menu()
            assert page.locator('#currentProjectPath').text_content()==str(owner)
            page.keyboard.press('End')
            assert page.evaluate("document.activeElement.id==='clearProjects'")
            page.keyboard.press('Escape')
            assert page.evaluate("document.activeElement.id==='projectMenu' && $('projectSwitcher').hidden")
            report.append('keyboard navigation and focus restore')
            menu()
            page.get_by_role('button',name='Pin Other',exact=True).click()
            page.get_by_role('button',name='Unpin Other',exact=True).wait_for()
            page.click('#showAllProjects')
            page.fill('#projectSearch','Other')
            assert page.locator('.project-row').count()==1
            page.keyboard.press('Escape')
            report.append('current, search and pin')
            page.locator('[data-clip]').first.click()
            page.locator('#timelineScroller').focus()
            page.keyboard.press('Control+c')
            assert page.evaluate("clipboardReason('paste')")==''
            # Start an actual encode and gate switching on its observed running state.
            page.evaluate("p=>request('export','POST',{path:p})",str(dest))
            assert page.evaluate("request('jobs').then(j=>j.export.status)")=='rendering'
            menu()
            page.get_by_role('button',name='Open Other',exact=True).click()
            wait_for(lambda:window(target))
            page.wait_for_function("clipboardReason('paste').includes('switching projects')")
            assert page.evaluate('state.markers')==[]
            wait_for(lambda:page.evaluate("request('jobs').then(j=>j.export.status)")=='done')
            assert dest.is_file(), 'Export reported completion before publication'
            frames=int(subprocess.check_output(['ffprobe','-v','error','-select_streams','v:0','-count_frames',
                '-show_entries','stream=nb_read_frames','-of','csv=p=0',str(dest)]).strip())
            assert frames==240,frames
            close_child(target)
            report.append('open recent during active export and decode all 240 pictures')
            def dirty(name,command):
                menu()
                page.evaluate("""([name,command])=>{
                  snapshot();state.name=name;save();
                  document.querySelector('#projectSwitcher [data-command="'+command+'"]').click();
                }""",[name,command])
            dirty('Cancelled edit','save-as')
            complete_dialog(native_dialog(native_pid.value),duplicate)
            page.click('#switchUnsaved button[value="cancel"]')
            assert not duplicate.exists() and page.evaluate('state.name')=='Cancelled edit'
            page.evaluate('flushSave()')
            dirty('Discarded edit','new')
            complete_dialog(native_dialog(native_pid.value),new)
            page.click('#switchUnsaved button[value="discard"]')
            wait_for(lambda:window(new))
            page.wait_for_function("state.name==='Cancelled edit' && persisted>=modified")
            assert json.loads(owner.read_bytes())['name']=='Cancelled edit'
            close_child(new)
            dirty('Saved edit','save-as')
            complete_dialog(native_dialog(native_pid.value),duplicate)
            page.click('#switchUnsaved button[value="save"]')
            wait_for(lambda:window(duplicate))
            assert json.loads(owner.read_bytes())['name']=='Saved edit'
            assert json.loads(duplicate.read_bytes())['tracks']==json.loads(owner.read_bytes())['tracks']
            close_child(duplicate)
            report.append('native New, Save As and Save / Discard / Cancel')
            choose('open',target)
            close_child(target)
            target.rename(moved)
            menu()
            page.get_by_role('button',name='Locate Other',exact=True).click()
            complete_dialog(native_dialog(native_pid.value),moved)
            wait_for(lambda:window(moved))
            close_child(moved)
            assert history.entry(project_key(moved))==moved
            report.append('native Open and Locate')
            assert not errors,errors
        except Exception:
            print('Observed editor state',page.evaluate("""()=>({
              toast:$('toast').textContent, dirty:modified>persisted, dialog:$('switchUnsaved').open,
              panel:$('projectSwitcher').hidden, target:document.activeElement.id})"""),errors,flush=True)
            raise
        finally:
            for path in (target,moved,new,duplicate):
                close_child(path)
    with session(exe,results/'restart',offline=True,project_path=owner) as (page,_,__,errors):
        page.click('#projectMenu')
        page.get_by_role('button',name='Unpin Located',exact=True).click()
        page.get_by_role('button',name='Remove Located from recent projects',exact=True).click()
        assert moved.exists()
        page.click('#clearProjects')
        decision=page.get_by_role('dialog',name='Clear recent projects?')
        decision.get_by_role('button',name='Cancel').focus()
        page.keyboard.press('Escape')
        decision.wait_for(state='detached')
        assert page.evaluate("document.activeElement.id==='clearProjects'")
        assert history.list(owner)['entries']
        page.click('#clearProjects')
        decision.get_by_role('button',name='Clear list').click()
        page.wait_for_function("document.querySelectorAll('.project-row').length===0")
        assert all(p.is_file() for p in (owner,moved,new,duplicate))
        assert not errors,errors
        report.append('restart, unpin, remove and clear confirmation')
    with session(exe,results/'other-markers',offline=True,project_path=moved) as (page,_,__,errors):
        page.click('#menuTimeline')
        page.get_by_role('menuitem',name='Timeline markers…',exact=True).click()
        assert page.locator('#timelineMarkerList li').count()==1
        assert 'Other project only' in page.inner_text('#timelineMarkerList')
        page.keyboard.press('Escape')
        assert page.evaluate("!!clipboardReason('paste')") and not errors
        report.append('independent markers and empty clip clipboard in the reopened second project')
    (results/'project-switcher.json').write_text(json.dumps(report,indent=2))


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('exe',type=Path)
    parser.add_argument('results',type=Path)
    args=parser.parse_args()
    run(args.exe,args.results)


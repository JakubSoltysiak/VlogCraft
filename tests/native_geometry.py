"""Verify real monitor/child placement at actual Windows scaling, without camera pixels."""
import argparse,ctypes as ct,json,sys,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'benchmarks'))
from windows_session import session
from native_playback import SETUP
from window_geometry import alignment,resize,owned_window,CALLBACK

def wait_surface(process, visible):
    hwnd=owned_window(process)
    def visit(child,_):
        cls=ct.create_unicode_buffer(64)
        ct.windll.user32.GetClassNameW(ct.c_void_p(child),cls,64)
        if cls.value=='VlogCraftNativePlayback':
            found.append(bool(ct.windll.user32.IsWindowVisible(ct.c_void_p(child))))
        return True
    visitor=CALLBACK(visit)
    deadline=time.monotonic()+5
    while time.monotonic()<deadline:
        found=[]
        ct.windll.user32.EnumChildWindows(ct.c_void_p(hwnd),visitor,0)
        if found==[visible]:return
        time.sleep(.025)
    raise AssertionError(('native surface visibility',visible,found))

def main(a):
 with session(a.executable,a.results,offline=True) as (page,proc,project,errors):
  imported=page.evaluate("path=>request('import','POST',{paths:[path],autoProxy:false})",str((a.media/'h264-4k60-0.mp4').resolve()))
  assert not imported['errors'];page.evaluate(SETUP,{'assets':imported['assets'],'seconds':6,'cut':.5})
  page.select_option('#playbackEngine','native');page.wait_for_function('nativeState.metrics?.completed_frames>0',timeout=30000)
  page.wait_for_timeout(500);before=alignment(page,proc)
  resize(proc);page.wait_for_timeout(1000);after=alignment(page,proc)
  result={'before':before,'after_resize':after,'browser_errors':errors}
  if page.locator('#menuView').count():
   page.click('#menuView')
   wait_surface(proc,False)
   page.keyboard.press('Escape')
   wait_surface(proc,True)
   page.click('#menuView')
   page.get_by_role('menuitem',name='Toggle Media Library').click()
   page.wait_for_timeout(500)
   result['after_collapse']=alignment(page,proc)
   assert max(result['after_collapse']['absolute_error_pixels'])<=3
   result['native_surface_hidden_for_menu']=True
   clock = """() => [nativeState.generation, nativeState.metrics.completed_sequence_frame,
      frameIndex(playhead), isPlaying, $('playbackEngine').value, $('previewSource').value,
      JSON.stringify(editingIds())]"""
   paused = page.evaluate(clock)
   assert paused[3] is False and paused[4] == 'native'
   for preset in ('Color', 'Audio', 'Export', 'Edit'):
    choice=page.locator(f'[data-workspace-preset="{preset}"]')
    if choice.is_visible():
     choice.click()
    else:
     page.select_option('#workspacePreset', preset)
    if preset == 'Export':
     page.wait_for_selector('#exportModal:visible')
     page.keyboard.press('Escape')
    wait_surface(proc, True)
    assert page.evaluate(clock) == paused, preset
   result['native_generation_and_paused_picture_preserved_across_four_presets'] = True
  (a.results/'geometry.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf8')
  assert all(max(r['absolute_error_pixels'])<=3 for r in (before,after)),result
  assert not errors
  print(json.dumps(result),flush=True)

if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('executable',type=Path);p.add_argument('media',type=Path);p.add_argument('results',type=Path);main(p.parse_args())

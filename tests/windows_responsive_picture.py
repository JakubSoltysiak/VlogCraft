"""Measure visible adoption, playback and quiescence of an installed offline editor."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import time
from unittest.mock import patch

from windows_managed_rgb_delivery import power_line
from windows_edit_stability_timing import ready
from windows_session import session


def trial(exe, fixture, dest):
    dest.mkdir(parents=True, exist_ok=False)
    project = dest/'Programme.vlogcraft'
    shutil.copyfile(fixture, project)
    with exe.open('rb') as binary:
        result = {'exe_sha256': hashlib.file_digest(binary, 'sha256').hexdigest(),
                  'ac_start': power_line(), 'operations': []}
    def save():
        (dest/'observations.json').write_text(json.dumps(result, indent=2))
    save()
    assert result['ac_start'] == 'AC'
    origin = time.perf_counter()
    try:
        with patch.dict(os.environ, {'VLOGCRAFT_PREFERENCES_DIR': str(dest/'preferences')}):
            with session(exe, dest/'session', offline=True, project_path=project) as (page, host, _, errors):
                result.update(host_pid=host.pid, window_s=time.perf_counter()-origin)
                save()
                for action in ('open', 'seek', 'play'):
                    start = origin if action == 'open' else time.perf_counter()
                    if action == 'seek':
                        page.evaluate('seek(2/sequenceRate())')
                    if action == 'play':
                        page.evaluate('playPause()')
                    target = 0 if action == 'open' else 2
                    if action == 'play':
                        check = 'isPlaying && renderedCurrent && !renderedCurrent.media.paused && renderedCurrent.media.currentTime>0'
                    else:
                        check = """f=>{const p=document.querySelector('#pausedProgramImage');
                         return !!(p && !p.hidden && p.complete && p.naturalWidth && pausedDemand?.frame===f ||
                          renderedCurrent && !renderedCurrent.media.hidden && !renderedCurrent.media.seeking &&
                          programmeContains(renderedCurrent,f/sequenceRate()) &&
                          Math.abs(renderedCurrent.start+renderedCurrent.media.currentTime-f/sequenceRate())<.51/sequenceRate());}"""
                    test=check if action=='play' else '('+check+')(f)'
                    page.wait_for_function("f=>("+test+")||['failed','unsupported'].includes(document.getElementById('programPreviewStatus').dataset.state)", arg=target, timeout=600000)
                    status=page.locator('#programPreviewStatus')
                    assert status.get_attribute('data-state') not in ('failed','unsupported'),status.text_content()
                    result['operations'].append(dict(action=action, visible_s=time.perf_counter()-start,
                        monitor=page.evaluate("""()=>{const p=document.querySelector('#pausedProgramImage');
                         return p&&!p.hidden?{frame:pausedDemand.frame,width:p.naturalWidth,height:p.naturalHeight}:
                         {first:renderedCurrent.firstFrame,last:renderedCurrent.lastFrame,width:renderedCurrent.media.videoWidth,
                         height:renderedCurrent.media.videoHeight};}""")))
                    print(action, result['operations'][-1], flush=True)
                    save()
                page.evaluate('stopPlayback()')
                result.update(quiescence_s=ready(host,page,150), errors=errors)
                assert not errors,errors
    finally:
        result['ac_end']=power_line()
        save()
    result['owned']=json.loads((dest/'session/process-ownership.json').read_bytes())['remaining_owned_processes']
    save()
    assert result['ac_end']=='AC' and result['owned']==0


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    for arg in ('exe','fixture','dest'):parser.add_argument(arg,type=Path)
    trial(**{k:v.resolve() for k,v in vars(parser.parse_args()).items()})

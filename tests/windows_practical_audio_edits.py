"""Exercise an installed mastering edit across the former cumulative input limit."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import sys

from windows_audio_mastering import command, session


def study(exe,fixture,root):
    root.mkdir(exist_ok=False,parents=True)
    os.environ['VLOGCRAFT_PREFERENCES_DIR']=str(root/'prefs')
    study=root/'Boundary.vlogcraft'
    src=fixture/'Native.vlogcraft'
    digest=sha256(src.read_bytes()).digest()
    shutil.copyfile(src,study)
    def playable(page):
        page.evaluate('flushSave()')
        page.locator('#masteringAdmission').wait_for(state='hidden')
    with session(exe,root/'edit',project_path=study,offline=True) as (page,_,__,errors):
        playable(page)
        page.evaluate("()=>{select(state.tracks[3].clips.at(-1).id);seek(atFrame(3690));}")
        before=page.evaluate('JSON.stringify(state.tracks)')
        command(page,'Edit','Split at playhead')
        playable(page)
        split=page.evaluate('JSON.stringify(state.tracks)')
        command(page,'Edit','Undo')
        playable(page)
        assert page.evaluate('JSON.stringify(state.tracks)')==before
        command(page,'Edit','Redo')
        playable(page)
        assert page.evaluate('JSON.stringify(state.tracks)')==split
        mute=page.locator('[data-track-action="muted"][data-track="air"]')
        mute.click()
        playable(page)
        mute.click()
        playable(page)
        assert page.evaluate('JSON.stringify(state.tracks)')==split
        page.evaluate('openExport()')
        assert page.locator('#exportMasteringAdmission').is_hidden()
        page.locator('[data-close="exportModal"]').first.click()
        assert not errors,errors
    with session(exe,root/'reopen',project_path=study,offline=True) as (page,_,__,errors):
        playable(page)
        assert page.evaluate("state.tracks[3].clips.length")==63
        assert page.evaluate("hasMastering()&&state.tracks[2].clips[0].keys.volume.length===2")
        page.select_option('#playbackEngine','rendered')
        page.evaluate('seek(atFrame(3700))')
        page.wait_for_function('renderedCurrent?.firstFrame===3600 && renderedCurrent?.pcm?.length>0')
        assert page.input_value('#playbackEngine')=='rendered'
        page.select_option('#playbackEngine','native')
        page.wait_for_function('nativeState.prepared && !nativeState.seeking && nativeState.ack?.queued>0')
        assert page.input_value('#playbackEngine')=='native'
        assert not errors,errors
    assert sha256(src.read_bytes()).digest()==digest
    print(json.dumps(dict(edit_64_to_65=True,reopen=True,undo_redo=True,mute_unmute=True,
                          native_pcm=True,composited_pcm=True,export_admitted=True,original_intact=True)))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ('exe','fixture','root'):
        parser.add_argument(name,type=Path)
    args=parser.parse_args()
    study(args.exe.resolve(),args.fixture.resolve(),args.root.resolve())

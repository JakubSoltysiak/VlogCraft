"""Reopen an actual legacy 8.3 media path and qualify the same asset in an installed editor."""
import argparse
from fractions import Fraction
import json
import os
from pathlib import Path
import sys
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'benchmarks'),str(ROOT/'tests')]

import camera_profiles
import server
import timing
from project_store import io_path
from test_media_library import GPS, SERIAL, output_info, short_windows_path, tagged_video
from windows_camera_library import close_dialog, digest
from windows_export_workflow import complete_dialog, native_dialog
from windows_hdr10plus import wait_export
from windows_session import session


ASSET_ID='legacy-alias-asset'
CLIP_ID='legacy-alias-clip'


def clips(document):
    return [clip for track in document['tracks'] for clip in track['clips']]


def make_legacy_project(folder):
    directory=folder/'Legacy directory for camera originals'
    directory.mkdir()
    source=tagged_video(directory/'Long recording title generated for qualification.mp4').resolve()
    alias=short_windows_path(source)
    if os.path.normcase(str(alias))==os.path.normcase(str(source)):
        raise ValueError('This Windows volume does not provide a separate short path for the fixture')
    assert alias.samefile(source), 'Use a genuine DOS alias on this volume'
    legacy=io_path(alias)
    assert legacy.samefile(source)
    preferences=folder/'preferences'
    library=camera_profiles.Library(preferences/'camera-profiles')
    profile=library.put(camera_profiles.create('Synthetic','Legacy assigned profile'))
    library.favorite(profile['id'],True)
    state=server.default_state()
    state['name']='Legacy asset identity'
    state['output'].update(width=256,height=144,fps='30000/1001',encoder='libx264',preset='ultrafast')
    state['output']['mediaLibrary']={'version':1,'assignments':{ASSET_ID:{'profile':camera_profiles.assignment(profile)}}}
    asset={'id':ASSET_ID,'path':str(legacy),'name':source.name,'kind':'video',
           'size':source.stat().st_size,**server.probe(source)}
    state['assets']=[asset]
    state['tracks'][0]['clips']=[{**server.default_clip(asset),'id':CLIP_ID}]
    project=folder/'Legacy asset identity.vlogcraft'
    document=timing.encode(state)
    server.validate_document(document)
    project.write_text(json.dumps(document,indent=2)+'\n',encoding='utf-8')
    return project,preferences,source,alias,legacy,profile


def record_frozen_export(page, host, folder, profile, *, aligned_picture):
    # The original arm authorizes nine timeline ticks from an eight-picture
    # asset with a longer audio stream. The control explicitly ends at video EOF.
    repeats,expected_clip_frames=(40,8) if aligned_picture else (36,9)
    frames=page.evaluate("""([repeats,id,alignedPicture]) => {
        const track=state.tracks.find(row=>row.clips.some(clip=>clip.id==='legacy-alias-clip'));
        const old=track.clips.find(clip=>clip.id==='legacy-alias-clip');
        const source=state.assets.find(asset=>asset.id===id);
        const end=alignedPicture ? source.videoEnd : old.end;
        const length=frameIndex(end-old.start);
        track.clips=Array.from({length:repeats},(_,index)=>
          ({...old,id:index?uid():old.id,end,position:atFrame(index*length)}));
        redraw();save();
        return length;
    }""",[repeats,ASSET_ID,aligned_picture])
    assert frames==expected_clip_frames,frames
    page.click('#exportBtn')
    page.wait_for_function("!$('startRender').disabled")
    if page.locator('#capturePrivacyPanel').get_attribute('open') is None:
        page.locator('#capturePrivacyPanel summary').click()
    page.select_option('#capturePrivacy','retain')
    destination=folder/'Frozen capture metadata.mp4'
    page.click('#browseExport')
    complete_dialog(native_dialog(host.pid),destination)
    page.wait_for_function("path=>$('exportPath').value===path",arg=str(destination))
    with page.expect_response(lambda response:response.url.endswith('/api/export') and
                              response.request.method=='POST') as admitted:
        page.click('#startRender')
    assert admitted.value.json().get('started') is True
    close_dialog(page,'exportModal')
    newer={**profile,'version':2,'model':'Revised synthetic profile'}
    changes=page.evaluate("""async ([profile,id])=>{
        const active=await request('jobs');
        await request('camera/import','POST',{profile});
        const beforeAssignment=mediaLibraryState().assignments[id].profile.version;
        const replacement=await request('camera/assignment','POST',{id:profile.id,version:profile.version});
        snapshot({libraryOnly:true});
        state.output.mediaLibrary.assignments[id].profile=replacement.assignment;
        state.output.capturePrivacy={policy:'strip'};
        save();
        await flushSave();
        const live=await request('state');
        const after=await request('jobs');
        return {began:active.export.status,ended:after.export.status,
          beforeAssignment,afterAssignment:live.output.mediaLibrary.assignments[id].profile.version,
          livePrivacy:live.output.capturePrivacy.policy};
    }""",[newer,ASSET_ID])
    assert changes=={'began':'rendering','ended':'rendering','beforeAssignment':1,'afterAssignment':2,
                     'livePrivacy':'strip'},changes
    terminal=wait_export(page)
    assert (terminal['status'],terminal['capturePrivacy'],terminal['captureTagsWritten'])==('done','retain',4),terminal
    output=output_info(destination)
    tags={key.casefold():value for key,value in output['format'].get('tags',{}).items()}
    assert tags['com.apple.quicktime.serialnumber']==SERIAL
    assert tags['com.apple.quicktime.location.iso6709']==GPS
    assert page.evaluate("state.output.capturePrivacy.policy")==changes['livePrivacy']
    privacy={'export_kept_frozen_capture_policy':True,'registry_revision_saved_while_rendering':True,
             'live_assignment_version':changes['afterAssignment'],'live_privacy_policy':changes['livePrivacy'],
             'frozen_privacy_policy':terminal['capturePrivacy'],'frozen_capture_fields_written':terminal['captureTagsWritten']}
    (folder/'frozen-export-privacy.json').write_text(json.dumps(privacy,indent=2)+'\n',encoding='utf-8')
    picture=next(stream for stream in output['streams'] if stream['codec_type']=='video')
    video=[packet for packet in output['packets'] if packet['codec_type']=='video']
    expected_frames=repeats*expected_clip_frames
    observed={'width':picture['width'],'height':picture['height'],'average_rate':picture['avg_frame_rate'],
              'picture_frames':int(picture['nb_frames']),'video_packets':len(video)}
    expected={'width':256,'height':144,'average_rate':'30000/1001',
              'picture_frames':expected_frames,'video_packets':expected_frames}
    tick=Fraction(1001,30000)/Fraction(picture['time_base'])
    contiguous=tick.denominator==1 and all(packet['pts']==index*tick and packet['duration']==tick
                                           for index,packet in enumerate(video))
    picture_timing={'aligned_picture_control':aligned_picture,'observed':observed,'expected':expected,
                    'contiguous_rational_picture_pts':contiguous}
    (folder/'frozen-export-picture-timing.json').write_text(json.dumps(picture_timing,indent=2)+'\n',encoding='utf-8')
    assert observed==expected and contiguous,picture_timing
    return {**privacy,
            'output_frames':observed['picture_frames'],'contiguous_rational_picture_pts':True}


def verify(executable, folder, *, freeze, aligned_picture=False):
    folder.mkdir(parents=True,exist_ok=False)
    project,preferences,source,alias,legacy,profile=make_legacy_project(folder)
    original=digest(source)
    with patch.dict(os.environ,{'VLOGCRAFT_PREFERENCES_DIR':str(preferences),'VLOGCRAFT_QA_KEEP_VISIBLE':'1'}):
        with session(executable,folder/'legacy',offline=True,project_path=project) as (page,host,_,errors):
            page.set_default_timeout(20000)
            asset=page.evaluate("state.assets[0]")
            assert asset['id']==ASSET_ID and not asset['missing']
            assert asset['path']==str(legacy)
            for selection in (source,alias):
                page.click('#linkBtn')
                complete_dialog(native_dialog(host.pid),selection)
                page.wait_for_function("state.tracks.flatMap(track=>track.clips).length===2")
                state=page.evaluate('state')
                assert len(state['assets'])==1 and all(clip['assetId']==ASSET_ID for clip in clips(state))
                assert any(clip['id']==CLIP_ID for clip in clips(state))
                page.click('#undoBtn')
                page.wait_for_function("state.tracks.flatMap(track=>track.clips).length===1")
            page.evaluate('flushSave()')
            assert not errors,errors

        renamed=source.with_name('Moved original outside the legacy alias.mp4')
        source.rename(renamed)
        with session(executable,folder/'relink',offline=True,project_path=project) as (page,host,_,errors):
            assert page.evaluate("state.assets[0].missing")
            name=page.evaluate("state.assets[0].name")
            page.get_by_role('button',name='Relink '+name,exact=True).click()
            complete_dialog(native_dialog(host.pid),renamed)
            page.wait_for_function("path=>!state.assets[0].missing&&state.assets[0].path===path",arg=str(renamed))
            before=page.evaluate('state')
            assert [asset['id'] for asset in before['assets']]==[ASSET_ID]
            assert [(clip['id'],clip['assetId']) for clip in clips(before)]==[(CLIP_ID,ASSET_ID)]
            assert before['output']['mediaLibrary']['assignments'][ASSET_ID]['profile']['version']==1
            frozen=record_frozen_export(page,host,folder,profile,aligned_picture=aligned_picture) if freeze else None
            assert not errors,errors
    assert digest(renamed)==original
    for arm in ('legacy','relink'):
        owned=json.loads((folder/arm/'process-ownership.json').read_bytes())
        assert owned['remaining_owned_processes']==0 and owned['job_members_at_cleanup']==0
    report={'installed_exe_sha256':digest(executable),'actual_windows_83_alias':True,'extended_legacy_path_opened':True,
            'native_long_and_short_picker_reused_asset_identity':True,'relink_preserved_existing_clip_and_profile':True,
            'original_unchanged':True,'frozen_export':frozen,'owned_processes_remaining':0}
    (folder/'camera-identity.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(report),flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('executable',type=Path)
    parser.add_argument('results',type=Path)
    parser.add_argument('--freeze-export',action='store_true')
    parser.add_argument('--aligned-picture-control',action='store_true')
    args=parser.parse_args()
    if args.aligned_picture_control and not args.freeze_export:
        parser.error('--aligned-picture-control requires --freeze-export')
    verify(args.executable.resolve(),args.results.resolve(),freeze=args.freeze_export,
           aligned_picture=args.aligned_picture_control)

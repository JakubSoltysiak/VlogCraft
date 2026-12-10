"""Use the installed editor offline with synthetic camera and phone-staging fixtures."""
import argparse
import ctypes
from ctypes import wintypes
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys
from time import perf_counter
from unittest.mock import patch

from PIL import Image

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'benchmarks'),str(ROOT/'tests')]

import color_management
import server
import timing
from test_media_library import GPS, SERIAL, output_info, tagged_video
from test_studio import mark_sparse, sparse_length
from windows_export_workflow import complete_dialog, native_dialog
from windows_hdr10plus import wait_export
from windows_session import session


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream,'sha256').hexdigest()


def close_dialog(page, ident):
    page.locator(f'#{ident} .modal-close[data-close="{ident}"]').click()


def select_card(page, name):
    card=page.locator('.asset-card').filter(has_text=name)
    card.locator('[data-select]').click()
    return card


def choose_recursive_folder(page, host, folder, results):
    user=ctypes.windll.user32
    with page.expect_response(lambda response:response.url.endswith('/api/media/pick'),timeout=12000) as receipt:
        page.click('#mediaIngestFolder')
        dialog=native_dialog(host.pid)
        complete_dialog(dialog,folder)
        # A shell folder dialog can consume the first confirmation by navigating
        # to a typed absolute path. Its second confirmation selects that folder.
        page.wait_for_timeout(350)
        if user.IsWindow(wintypes.HWND(dialog)):
            assert user.PostMessageW(wintypes.HWND(dialog),0x0111,1,0)
    response=receipt.value.json()
    (results/'folder-picker-local.json').write_text(json.dumps(response,indent=2)+'\n',encoding='utf-8')
    assert response.get('selection') and Path(response['selection']).samefile(folder),response


def export(page, host, results, policy, source_id):
    page.click('#exportBtn')
    page.wait_for_function("!$('startRender').disabled")
    if page.locator('#capturePrivacyPanel').get_attribute('open') is None:
        page.locator('#capturePrivacyPanel summary').click()
    page.select_option('#capturePrivacy',policy)
    if policy=='copy':
        page.select_option('#capturePrivacySource',source_id)
    path=results/f'{policy}.mp4'
    page.click('#browseExport')
    complete_dialog(native_dialog(host.pid),path)
    page.wait_for_function("path=>$('exportPath').value===path",arg=str(path))
    page.click('#startRender')
    page.wait_for_function("""async path=>{
      const {export:job}=await request('jobs');
      return job.resumeDestination===path||job.path===path||job.capturePrivacy===$('capturePrivacy').value;
    }""",arg=str(path))
    job=wait_export(page)
    assert job['status']=='done',job
    assert job['capturePrivacy']==policy
    assert job['captureTagsWritten']==(0 if policy=='strip' else 4)
    if policy=='copy':
        page.locator('#exportModal .dialog').screenshot(path=str(results/'capture-privacy.png'),
          mask=[page.locator('#exportPath'),page.locator('#renderResult')],mask_color='#141414')
    close_dialog(page,'exportModal')
    info=output_info(path)
    tags={key.casefold():value for key,value in info['format'].get('tags',{}).items()}
    assert tags.get('com.apple.quicktime.serialnumber')==(None if policy=='strip' else SERIAL)
    assert tags.get('com.apple.quicktime.location.iso6709')==(None if policy=='strip' else GPS)
    return [{key:value for key,value in packet.items() if key!='pos'} for packet in info['packets']]


def cancel_copy(page, host, results, seed, local):
    source=results/'Large staged transfer.mp4'
    source.write_bytes(seed.read_bytes())
    mark_sparse(source)
    with source.open('r+b') as handle:
        sparse_length(handle,1536*1024**2)
    page.click('#dropBtn')
    page.select_option('#mediaIngestMode','copy')
    page.click('#mediaIngestFiles')
    complete_dialog(native_dialog(host.pid),source)
    began=perf_counter()
    page.click('#mediaJobCancel',timeout=8000)
    page.wait_for_function("!mediaTaskPending",timeout=12000)
    elapsed=perf_counter()-began
    assert page.evaluate("request('jobs').then(j=>j.media.status)")=='cancelled'
    assert page.evaluate("state.assets.every(a=>a.name!=='Large staged transfer.mp4')")
    assert not (local/source.name).exists()
    assert not list(local.glob('.vlogcraft-*.part'))
    assert source.stat().st_size==1536*1024**2
    return elapsed


def verify(executable, results):
    results.mkdir(parents=True,exist_ok=False)
    project=results/'Media study.vlogcraft'
    source=tagged_video(results/'Generated tagged video.mp4')
    unknown=tagged_video(results/'SM-S938B with no tags.mp4',tags=False)
    folder=results/'Recursive import'
    (folder/'Camera').mkdir(parents=True)
    conflict=tagged_video(folder/'Camera'/'Conflicting camera evidence.mkv',stream_model='Synthetic model B')
    (folder/'skip this note.txt').write_text('Synthetic folder fixture',encoding='utf-8')
    starter=server.default_state()
    starter['name']='Media study'
    starter['output'].update(width=160,height=90,fps='30000/1001',encoder='libx264',preset='ultrafast',
                             color={'version':1,'workingSpace':color_management.WORKING,
                                    'output':'sdr','sdrWhiteNits':100})
    project.write_text(json.dumps(timing.encode(starter)),encoding='utf-8')
    fingerprints={path:digest(path) for path in (source,unknown,conflict)}
    original_phone_files=results/'Generated phone staging'
    original_phone_files.mkdir()
    staged=original_phone_files/'IMG_fixture.jpg'
    Image.new('RGB',(90,160),'navy').save(staged)
    staged_digest=digest(staged)
    prefs=results/'preferences'
    receipts={}
    with patch.dict(os.environ,{'VLOGCRAFT_PREFERENCES_DIR':str(prefs)}):
        with session(executable,results/'editing',offline=True,project_path=project) as (page,host,_,errors):
            page.set_default_timeout(30_000)
            page.click('#linkBtn')
            complete_dialog(native_dialog(host.pid),source)
            page.wait_for_function("state.assets.length===1 && state.tracks.some(t=>t.clips.length)")
            page.wait_for_function("Object.values(libraryEvidence).some(hit=>hit.status==='high')")
            source_id=page.evaluate("state.assets[0].id")
            clip_id=page.evaluate("state.tracks.flatMap(track=>track.clips)[0].id")
            select_card(page,source.name)
            profiles_open=perf_counter()
            page.click('#cameraProfilesBtn')
            page.fill('#cameraProfileSearch','samsung s25 telephoto')
            page.get_by_text('Samsung Galaxy S25 Ultra',exact=True).wait_for()
            receipts['camera_profile_search_result_seconds']=round(perf_counter()-profiles_open,3)
            page.click('#cameraFavorite')
            page.wait_for_function("$('cameraFavorite').getAttribute('aria-pressed')==='true'")
            page.locator('#cameraProfileDetails summary').filter(has_text='Samsung Log').click()
            page.locator('#cameraProfilesModal .dialog').screenshot(path=str(results/'camera-profiles.png'))
            page.click('#cameraUseProfile')
            page.select_option('#metadataLens','tele-3')
            page.select_option('#metadataMode','uhd60')
            page.select_option('#metadataInput','rec709')
            page.select_option('#metadataRange','limited')
            page.check('#metadataExisting')
            page.click('#metadataApply')
            page.wait_for_function("asset=>state.output.mediaLibrary?.assignments[asset]?.input?.range==='limited'",arg=source_id)
            page.wait_for_function("state.tracks.flatMap(t=>t.clips).some(c=>c.inputColor?.profile==='rec709')")
            metadata_read=perf_counter()
            page.click('#metadataRefresh')
            page.wait_for_function("$('metadataStatus').textContent.includes('Inspected 1 asset')")
            page.get_by_text('Uniform packet cadence throughout',exact=True).wait_for()
            receipts['metadata_read_visible_seconds']=round(perf_counter()-metadata_read,3)
            page.locator('#mediaMetadataModal .dialog').screenshot(path=str(results/'media-metadata.png'))
            close_dialog(page,'mediaMetadataModal')
            page.click('#undoBtn')
            assert page.evaluate("!state.tracks.flatMap(t=>t.clips)[0].inputColor")
            page.click('#redoBtn')
            assert page.evaluate("state.tracks.flatMap(t=>t.clips)[0].inputColor.profile")=='rec709'
            page.locator('.asset-card').filter(has_text=source.name).locator('[data-add]').click()
            page.wait_for_function("state.tracks.flatMap(t=>t.clips).filter(c=>c.inputColor?.profile==='rec709').length===2")
            page.click('#undoBtn')
            receipts.update(real_native_file_picker=True, profile_search_and_favorite=True,
                            capture_confidence_and_rational_rate=True, interpretation_undo_redo=True,
                            new_placement_uses_asset_input=True)

            page.click('#cameraProfilesBtn')
            page.get_by_text('Create or edit a local profile',exact=True).click()
            page.fill('#cameraNewMake','Synthetic')
            page.fill('#cameraNewModel','Offline test body')
            page.click('#cameraCreateProfile')
            page.get_by_text('Synthetic Offline test body',exact=True).wait_for()
            exported_profile=results/'generated-camera.json'
            page.click('#cameraProfileExport')
            complete_dialog(native_dialog(host.pid),exported_profile)
            page.get_by_text('Profile exported as local JSON',exact=True).wait_for()
            assert json.loads(exported_profile.read_bytes())['schema']=='vlogcraft.camera-profile/1'
            with page.expect_file_chooser() as picker:
                page.click('#cameraProfileImport')
            picker.value.set_files(exported_profile)
            page.wait_for_function("$('cameraProfileStatus').textContent.includes('revision 1 selected')")
            close_dialog(page,'cameraProfilesModal')
            receipts['local_create_export_import']=True

            # Use the visible local-copy and USB staging workflows. The staged
            # JPEG represents an Explorer copy, not a physical MTP device.
            page.click('#dropBtn')
            page.select_option('#mediaIngestMode','copy')
            page.click('#mediaUseProjectFolder')
            page.wait_for_function("!!$('mediaIngestDestination').value")
            local=Path(page.locator('#mediaIngestDestination').input_value())
            page.click('#mediaIngestFiles')
            complete_dialog(native_dialog(host.pid),unknown)
            page.wait_for_function("state.assets.some(a=>a.ingest==='copy')")
            copied=Path(page.evaluate("state.assets.find(a=>a.ingest==='copy').path"))
            assert copied.parent.samefile(local) and digest(copied)==fingerprints[unknown]
            copied_id=page.evaluate("state.assets.find(a=>a.ingest==='copy').id")
            page.click('#linkBtn')
            complete_dialog(native_dialog(host.pid),local/copied.name)
            page.wait_for_function("id=>state.tracks.some(t=>t.clips.some(c=>c.assetId===id))",arg=copied_id)
            assert page.evaluate("state.assets.length")==2
            page.click('#undoBtn')
            page.wait_for_function("Object.values(libraryEvidence).some(hit=>hit.status==='unknown')")
            receipts['copy_picker_confirmation_to_cancelled_seconds']=round(cancel_copy(page,host,results,unknown,local),3)
            page.click('#dropBtn')
            page.select_option('#mediaIngestMode','phone')
            page.get_by_text('File transfer',exact=True).wait_for()
            simulated_phone_copy=local/staged.name
            shutil.copyfile(staged,simulated_phone_copy)
            page.click('#mediaIngestFiles')
            complete_dialog(native_dialog(host.pid),simulated_phone_copy)
            page.wait_for_function("state.assets.some(a=>a.ingest==='phone-copy')")
            assert digest(simulated_phone_copy)==staged_digest
            receipts.update(real_native_copy_file_picker=True, copied_path_reuses_asset_identity=True,
                            cancelled_copy_removed_partial=True,
                            phone_origin_staging=True, physical_mtp=False)

            page.click('#dropBtn')
            page.select_option('#mediaIngestMode','linked')
            choose_recursive_folder(page,host,folder,results)
            page.wait_for_function("Object.values(libraryEvidence).some(hit=>hit.status==='conflicting')")
            assert page.evaluate("state.assets.length")==4
            select_card(page,conflict.name)
            page.click('#mediaMetadata')
            page.get_by_text('Conflicting embedded camera identifiers',exact=True).wait_for()
            close_dialog(page,'mediaMetadataModal')
            receipts.update(missing_and_conflicting_capture_evidence=True,real_native_recursive_folder_picker=True)
            select_card(page,conflict.name)
            page.locator('.asset-card').filter(has_text=staged.name).locator('[data-select]').click(modifiers=['Control'])
            page.click('#mediaMetadata')
            profile=page.locator('#metadataProfile option').filter(has_text='Synthetic Offline test body').get_attribute('value')
            page.select_option('#metadataProfile',profile)
            assert page.locator('#metadataInput').is_disabled()
            page.click('#metadataApply')
            page.wait_for_function("""Object.values(mediaLibraryState().assignments)
                .filter(row=>row.profile?.model==='Offline test body').length===2""")
            close_dialog(page,'mediaMetadataModal')
            receipts['batch_camera_override_without_implicit_color']=True

            select_card(page,source.name)
            page.click('#mediaOrganize')
            page.fill('#mediaCollectionName','Camera originals')
            page.click('#mediaNewBin')
            close_dialog(page,'mediaOrganizeModal')
            page.select_option('#mediaCollection','all')
            select_card(page,source.name)
            page.click('#mediaOrganize')
            page.select_option('#mediaMoveDestination',label='Camera originals')
            page.click('#mediaMoveSelected')
            close_dialog(page,'mediaOrganizeModal')
            page.select_option('#mediaCollection',label='Camera originals')
            assert page.locator('.asset-card').count()==1
            page.select_option('#mediaCollection','all')
            page.click('#mediaOrganize')
            page.select_option('#mediaFilter-camera',label='Samsung Galaxy S25 Ultra')
            page.select_option('#mediaFilter-codec','h264')
            page.fill('#mediaCollectionName','Samsung H.264')
            page.click('#mediaNewSmart')
            page.select_option('#mediaFilter-sort','rate')
            page.check('#mediaFilter-descending')
            page.click('#mediaApplyAdvanced')
            close_dialog(page,'mediaOrganizeModal')
            page.fill('#searchAssets','unmatched')
            page.locator('#clearLibraryFilters').click()
            assert page.locator('.asset-card').count()==4
            page.select_option('#mediaCollection',label='Samsung H.264 · Smart')
            assert page.locator('.asset-card').count()==1
            page.locator('#mediaLibrary').screenshot(path=str(results/'media-library.png'))
            page.click('#mediaOrganize')
            page.select_option('#mediaFilter-sort','rate')
            page.check('#mediaFilter-descending')
            page.click('#mediaApplyAdvanced')
            close_dialog(page,'mediaOrganizeModal')
            receipts['bins_smart_combination_clear_and_sort']=True
            assert page.evaluate("state.tracks.flatMap(t=>t.clips)[0].id")==clip_id

            deliveries=[export(page,host,results,policy,source_id) for policy in ('strip','retain','copy')]
            assert deliveries[0]==deliveries[1]==deliveries[2]
            receipts['actual_privacy_delivery_packet_and_clock_equality']=True
            assert not errors,errors

        renamed=source.with_name('Reconnected generated video.mp4')
        source.rename(renamed)
        with session(executable,results/'reopen',offline=True,project_path=project) as (page,host,_,errors):
            assert page.evaluate("id=>assetById(id).missing",source_id)
            assert page.evaluate("state.tracks.flatMap(t=>t.clips)[0].id")==clip_id
            assert page.evaluate("mediaLibraryState().view.sort")=='rate'
            assert page.evaluate("mediaLibraryState().view.descending") is True
            assert page.locator('#mediaCollection option:checked').text_content()=='Samsung H.264 · Smart'
            assert page.evaluate("id=>mediaLibraryState().assignments[id].profile.version",source_id)==1
            page.get_by_role('button',name='Relink '+source.name,exact=True).click()
            complete_dialog(native_dialog(host.pid),renamed)
            page.wait_for_function("id=>!assetById(id).missing",arg=source_id)
            assert page.evaluate("state.tracks.flatMap(t=>t.clips)[0].assetId")==source_id
            assert page.evaluate("state.output.capturePrivacy.policy")=='copy'
            page.click('#cameraProfilesBtn')
            page.get_by_text('Samsung Galaxy S25 Ultra',exact=True).wait_for()
            assert page.locator('#cameraFavorite').get_attribute('aria-pressed')=='true'
            close_dialog(page,'cameraProfilesModal')
            assert not errors,errors
            receipts['relink_and_reopen_retains_ids_prefs_collections_interpretation']=True

    for location, expected in fingerprints.items():
        assert digest(renamed if location==source else location)==expected
    for group in ('editing','reopen'):
        owned=json.loads((results/group/'process-ownership.json').read_bytes())
        assert owned['remaining_owned_processes']==0
    receipts.update(offline=True, synthetic_sources_unchanged=True, owned_processes_released=True)
    (results/'camera-library.json').write_text(json.dumps(receipts,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(receipts),flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('executable',type=Path)
    parser.add_argument('results',type=Path)
    args=parser.parse_args()
    verify(args.executable.resolve(), args.results.resolve())

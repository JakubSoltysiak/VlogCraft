"""Project a preview range onto its render dependencies, excluding unrelated edits."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path

import managed_grade
import managed_grade_routes
import render_engine
import sequences
import timing
import timeline_transitions

FORMAT='program-preview/3.5.7/2'


def file_identity(path):
    path=Path(path)
    try:
        stat=path.stat()
        return [str(path.resolve()),stat.st_size,stat.st_mtime_ns,stat.st_ctime_ns,stat.st_ino]
    except FileNotFoundError:
        return [str(path.resolve()),None]


def project(state,first,last,width,proxy_paths=None,*,picture=False):
    if not state['output'].get('color'):
        managed_grade_routes.refuse(state, 'Legacy SDR preview')
    fps=timing.rate(state['output']['fps'])
    flat=sequences.playback(state)
    video,audio=render_engine.active_clips(flat,float(first/fps),float(last/fps))
    wanted={clip['id'] for _,clip in (video if picture else video+audio)}
    if timeline_transitions.present(flat):
        pictures,sounds=timeline_transitions.plan(flat)
        for pair in (pictures if picture else pictures+sounds):
            wanted.update((pair.left['id'],pair.right['id']))
    tracks=[]
    for track in flat['tracks']:
        # Retain empty solo tracks: global solo semantics still affect this range.
        item={k:deepcopy(track[k]) for k in ('id','type','hidden','muted','solo','volume') if k in track}
        item['clips']=[deepcopy(c) for c in track['clips'] if c['id'] in wanted]
        for clip in item['clips']:
            if managed_grade.FIELD in clip:
                managed_grade.validate_dependencies(clip,state.get('luts',{}))
                if clip[managed_grade.FIELD]['version'] == 1 and not managed_grade.active(clip):
                    del clip[managed_grade.FIELD]
            strength = clip.get('lutStrength')
            # Explicit full strength and the historical default have identical
            # render dependencies.
            if type(strength) in (float, int) and strength == 1:
                clip.pop('lutStrength')
        if track.get('role')=='captions' and not item['clips']:
            continue
        tracks.append(item)
    used={c['assetId'] for t in tracks for c in t['clips'] if c.get('assetId')}
    luts={c['lutId'] for t in tracks for c in t['clips'] if c.get('lutId')}
    for track in tracks:
        for clip in track['clips']:
            lut = clip.get(managed_grade.FIELD, {}).get('lut')
            if lut:
                luts.add(lut['id'])
    assets=[];files=[]
    for original in state['assets']:
        if original['id'] not in used:continue
        asset={key:deepcopy(value) for key,value in original.items()
               if key not in ('captureMetadata','sourceModifiedNs','ingest')}
        path=Path(asset['path']);identity=file_identity(path)
        proxy=(proxy_paths or {}).get(asset['id'])
        if proxy and not asset.get('hdr') and not state['output'].get('color'):
            candidate=Path(proxy)
            # An older derivative cannot represent a subsequently changed original.
            if candidate.is_file() and (not path.is_file() or candidate.stat().st_mtime_ns>=path.stat().st_mtime_ns):
                path=candidate;asset.update(path=str(path),hdr=False,colorTransfer='bt709')
        files.append([asset['id'],identity,file_identity(path)])
        assets.append(asset)
    output=state['output'];scale=min(1,width/(max(output['width'],output['height']) if state.get('_shotStatistics') else output['width']))
    snapshot={'output':{'width':max(2,round(output['width']*scale/2)*2),
                        'height':max(2,round(output['height']*scale/2)*2),'fps':str(fps)},
              'tracks':tracks,'assets':assets,
              'luts':{key:deepcopy(state.get('luts',{}).get(key)) for key in sorted(luts)}}
    if output.get('color'):snapshot['output']['color']=deepcopy(output['color'])
    from mastering_settings import active
    from mastering_dsp import VERSION as dsp_version
    payload=[FORMAT,first,last,snapshot,files]
    if picture:
        payload.append('paused-composited-png/1')
        if state.get('_shotStatistics'):payload.append('shot-statistics/1')
        if state.get('_selectionClip'):
            snapshot['_selectionClip']=state['_selectionClip']
            payload.append(snapshot['_selectionClip'])
    from hdr_layers import canvas_text, text_fonts_for
    font_pins=text_fonts_for(clip for track in tracks for clip in track['clips'])
    implementation=managed_grade_routes.implementation(tracks)
    if implementation:
        payload.append(implementation)
    if not output.get('color') and any(c.get('rotation',0) or c.get('keys',{}).get('rotation')
                                          for _,c in video):
        payload.append('legacy-sdr-rotation-transparent-coverage-v1')
    if font_pins:
        snapshot['_textCanvas']=[output['width'],output['height']]
        snapshot['_textFonts']=font_pins
    if not output.get('color') and any(clip['kind']=='title' and not canvas_text(clip)
                                       for track in tracks for clip in track['clips']):
        payload.append('legacy-sdr-title-frame-enable-v1')
    mastered=not picture and active(state)
    if mastered:
        # The picture projection may use proxies and only includes local clips.
        # Programme dynamics need original assets and preceding track history.
        from mastering_dsp import AdmissionError
        from programme_dependencies import audio_source_identity, recipe
        programme=recipe(state)
        try:
            originals=[audio_source_identity(asset['path']) for asset in programme['assets']]
        except OSError as error:
            raise AdmissionError('Could not inspect an original audio source. Check access or relink it in the Media Library.') from error
        payload.extend(['mastered-flac-and-pcm-v2',dsp_version,programme,originals])
    if output.get('color') and any(clip['kind']=='image' for track in tracks for clip in track['clips']):
        payload.append('managed-still-icc-v1')
    elif not output.get('color'):
        legacy_state={**snapshot,'_masteredClock':True} if mastered else snapshot
        if legacy_recipe:=render_engine.legacy_preview_recipe(legacy_state,first,last):
            payload.append(legacy_recipe)
    key=hashlib.sha256(json.dumps(payload,sort_keys=True,allow_nan=False).encode()).hexdigest()
    if mastered:
        snapshot['_programme']=programme
        snapshot['_programmeKey']=hashlib.sha256(json.dumps([dsp_version,programme,originals],
                                      sort_keys=True,allow_nan=False).encode()).hexdigest()
        snapshot['_masteredClock']=True
    return key,snapshot

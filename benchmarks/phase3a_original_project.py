"""Plan and qualify the original HDR10+ edit scene by scene, offline."""
import argparse
from fractions import Fraction
from hashlib import sha256
import json
from pathlib import Path
import shutil
import sys
import time

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from benchmarks.phase3a_segment_assembly import tile_durations
from benchmarks.phase3a_segment_resume import (
    MAX_PICTURES, Span, canonical, content_identity, qualify, read_record, reusable, stat_identity,
    subdivide, write_record,
)
from export_raster_options import constant_still
from export_scratch import lease, plain
import hdr10plus_master
from mixed_export import camera_clip
import render_engine
import sequences
import server
import timing


ROOT = Path(__file__).resolve().parents[1]
# Complete implementation pins for the published 4d3f6ca late-camera cohort
# and the 63340d3 convergence camera cohort.
QUALIFIED_IMPLEMENTATION_SHA256 = frozenset({
    'b6743655e76cfe36b303d7b8f80ec7cc91eb09643570b9ed611c19fea8f71950',
    '9b476fc1d3292cd8e1dde0e2b37dc017a3a79ccf3fa229b90d5c1c3e74a6af98',
})
# Keep the complete manifest required by the segment qualifier, including the
# renderer and independent auditor. The older cohort is admitted by exact digest.
SCENE_IMPLEMENTATION_FILES = frozenset({
    'benchmarks/phase3a_segment_resume.py', 'benchmarks/phase3a_segment_assembly.py',
    'benchmarks/phase3a_camera_range.py', 'animation.py', 'color_management.py', 'hdr_render.py',
    'hdr_layers.py', 'hdr10plus_authoring.py', 'hdr10plus_bitstream.py', 'hdr10plus_export.py',
    'hdr10plus_fast.py', 'hdr10plus_master.py', 'native_project_plan.py', 'native_project_render.py',
    'native_project_verification.py', 'render_engine.py', 'sequences.py', 'timeline_transitions.py',
    'timing.py', 'video_effects.py', 'mixed_export.py', 'export_raster_options.py',
    'native_source_seek.py', 'hdr10plus_index.py', 'audio_edit.py', 'grading.py',
    'encoders.py', 'server.py', 'project_store.py', 'export_scratch.py',
    'benchmarks/phase3a_segment_provider.py', 'benchmarks/phase3a_mixed_reference.py',
    'original_timeline_audio.py', 'main10_quality.py',
})


def describe(state, segment_frames):
    if not 1 <= segment_frames <= MAX_PICTURES:
        raise ValueError('Choose an admitted per-segment picture budget')
    flat = sequences.playback(state)
    count = hdr10plus_master.preflight(flat)
    output = flat['output']
    rate = timing.rate(output['fps'])
    authored = render_engine.frame_spans(flat,rate)
    tile_durations(authored,count,rate)
    assets = {asset['id']:asset for asset in flat['assets']}
    used = {clip['assetId'] for track in flat['tracks'] for clip in track['clips'] if clip.get('assetId')}
    sources = sorted({Path(assets[asset]['path']).resolve(strict=True) for asset in used})
    supported_profile = ((output['width'],output['height'],rate,output['encoder'],output['preset'],
                          output['crf'],output.get('bitrate')) == (3840,2160,60,'libx265','slow',20,60)
                         and 'maxCLL' in output['color'])
    flat_timeline = not any(clip.get('transitionIn') or clip['kind'] not in ('video','image','audio')
                            for track in flat['tracks'] for clip in track['clips'])
    scenes = []
    for index, (first,last) in enumerate(authored):
        route = 'managed-fallback-required'
        if supported_profile and flat_timeline:
            if camera_clip(flat,assets,first,last,rate,[]) is not None:
                route = 'indexed-camera'
            elif constant_still(flat,first,last,rate) and last-first<=MAX_PICTURES:
                route = 'managed-static-still'
        budget = segment_frames if route=='indexed-camera' else last-first
        spans = subdivide([(first,last)],first,last,budget,rate)
        scenes.append({'scene': index, 'frames': [first,last], 'route': route, 'segment_frame_budget': budget,
                       'segments': [span.binding for span in spans]})
    estimated_byte_rate = output.get('bitrate',0)*1_000_000//8
    scratch = 1024**3 + int(Fraction(count,1)/rate*(estimated_byte_rate*6+16*48000))
    return {'schema': 1, 'fps': str(rate), 'pictures': count, 'samples_per_channel': timing.sample_at(count,rate),
            'output': output, 'camera_segment_frame_budget': segment_frames, 'nominal_scratch_budget_bytes': scratch,
            'scenes': scenes}, sources


def load_plan(project, segment_frames):
    original = project.read_bytes()
    saved = json.loads(original)
    if saved.get('version') != 4:
        raise ValueError('Use the original pinned v4 document for exact source ticks')
    summary, sources = describe(server.validate_document(saved),segment_frames)
    summary['project_sha256'] = sha256(original).hexdigest()
    summary['source_count'] = len(sources)
    return summary, sources


def earlier_media_pin(project, sources, plan, session):
    """Use a previously verified material pin for a lightweight planning read."""
    pins = read_record(session).get('pins',{})
    snapshot = pins.get(str(project),{})
    if snapshot.get('sha256') != plan['project_sha256']:
        raise ValueError('The earlier media pin belongs to a different project snapshot')
    if any(not isinstance(pins.get(str(path)),dict) or
           pins[str(path)].get('stat') != stat_identity(path) or
           len(pins[str(path)].get('sha256','')) != 64 for path in sources):
        raise ValueError('An original media file no longer matches the earlier content pin')
    return {'content_pin_sources': len(sources), 'current_stat_identity_match': True}


def scene_store(directory):
    lane = directory/'serial'
    lock = directory/'.lease'
    if not lane.is_dir() or not plain(directory) or not plain(lane):
        return None, None
    if not lock.is_file() or not plain(lock) or lock.stat().st_nlink!=1 or lock.stat().st_size==0:
        return lane, None
    return lane, lock


def check_scene(directory, plan, pins, scene, cancelled):
    """Validate the exact future assembly inputs without constructing a full master."""
    first,last = scene['frames']
    lane,lock = scene_store(directory)
    if lane is None:
        return {'scene': scene['scene'], 'frames': [first,last], 'missing_or_invalid': [span['frame_range']
                                                                                     for span in scene['segments']]}
    if lock is None:
        return {'scene': scene['scene'], 'frames': [first,last], 'error': 'Invalid or missing scene lease'}
    with lease(lock) as owned:
        if not owned:
            return {'scene': scene['scene'], 'frames': [first,last], 'error': 'Scene qualification has an active owner'}
        return check_checkpoints(lane,read_record(directory/'session.json'),plan,pins,scene,cancelled)


def scene_session_error(session, plan, pins, scene):
    camera = scene['route']=='indexed-camera'
    session_pins = session.get('pins',{})
    if (not session.get('raw_input_gate') or session.get('accumulate_camera') != camera or
            session.get('reference') is not None or session.get('continuous_reference') is not None or
            session.get('output') != plan['output'] or session.get('frame_rate') != plan['fps'] or
            session.get('segment_frame_budget') != scene['segment_frame_budget'] or
            session.get('spans') != scene['segments'] or
            not isinstance(session_pins,dict) or any(session_pins.get(k)!=v for k,v in pins.items())):
        return 'Incompatible or stale scene session'
    implementation = session.get('implementation',{})
    if not isinstance(implementation,dict):
        return 'Missing scene implementation provenance'
    if sha256(canonical(implementation)).hexdigest() not in QUALIFIED_IMPLEMENTATION_SHA256:
        if implementation.keys() != SCENE_IMPLEMENTATION_FILES:
            return 'Incomplete scene implementation manifest'
        for name,digest in implementation.items():
            path = (ROOT/name).resolve()
            if (not path.is_relative_to(ROOT) or not path.is_file() or path.suffix!='.py' or
                    sha256(path.read_bytes()).hexdigest()!=digest):
                return 'Incompatible or stale scene implementation'
    return None


def checkpoint_binding(session_digest, expected):
    return {'spec_sha256': session_digest, 'workers': 1, 'raw_input_gate': True,
            'exact_master': False, **expected}


def check_checkpoints(lane, session, plan, pins, scene, cancelled):
    first,last = scene['frames']
    if error := scene_session_error(session,plan,pins,scene):
        return {'scene': scene['scene'], 'frames': [first,last], 'error': error}
    digest = sha256(canonical(session)).hexdigest()
    missing, verified, codecs = [], [], set()
    for index, expected in enumerate(scene['segments']):
        a,b = expected['frame_range']
        part = lane/f'video-{index:03d}.mp4'
        binding = checkpoint_binding(digest,expected)
        try:
            proof = reusable(part,part.with_suffix('.json'),binding,b-a,cancelled)
        except (AttributeError,TypeError,ValueError,OSError):
            proof = None
        if proof:
            codecs.add(proof['codec_configuration_sha256'])
            verified.append([a,b])
        else:
            missing.append([a,b])
    return {'scene': scene['scene'], 'frames': [first,last], 'missing_or_invalid': missing, 'verified_ranges': verified,
            'codec_configurations': sorted(codecs)}


def readiness(folder, plan, pins, cancelled, *, scene_stores=None):
    rate = Fraction(plan['fps'])
    if timing.sample_at(plan['pictures'],rate)!=plan['samples_per_channel']:
        raise ValueError('The full original audio endpoint does not match the frame plan')
    tile_durations([tuple(scene['frames']) for scene in plan['scenes']],plan['pictures'],rate)
    rows = []
    codecs = set()
    scene_stores = scene_stores or {}
    for scene in plan['scenes']:
        first,last = scene['frames']
        spans = [Span(*binding['frame_range'],first,rate) for binding in scene['segments']]
        tile_durations([span.relative for span in spans],last-first,rate)
        if any(span.binding!=binding for span,binding in zip(spans,scene['segments'],strict=True)):
            raise ValueError('A scene has an inconsistent original frame or audio sample binding')
        index = scene['scene']
        directory = scene_stores.get(index,folder/f'scene-{index:02d}')
        row = (check_scene(directory,plan,pins,scene,cancelled) if scene['route']!='managed-fallback-required' else
               {'scene': scene['scene'], 'frames': scene['frames'], 'error': 'Managed fallback qualification required'})
        row['external_scene_store'] = index in scene_stores
        rows.append(row)
        codecs.update(row.get('codec_configurations',[]))
    free = shutil.disk_usage(folder).free
    all_verified = all(not row.get('error') and not row.get('missing_or_invalid') for row in rows)
    compatible = all_verified and len(codecs)==1
    headroom = free>=plan['nominal_scratch_budget_bytes']
    return {'all_project_checkpoints_verified': all_verified, 'exact_project_frame_and_audio_plan': True,
            'compatible_codec_configuration': compatible, 'ready_for_separate_assembly_qualification': compatible and headroom,
            'nominal_scratch_headroom': headroom, 'free_bytes': free,
            'pictures': plan['pictures'], 'samples_per_channel': plan['samples_per_channel'],
            'verified_pictures': sum(b-a for row in rows for a,b in row.get('verified_ranges',())), 'scenes': rows}


def mapped_stores(plan, folder, entries):
    result = {}
    for index,location in entries:
        index = int(index)
        local = Path(location).absolute()
        if (not 0<=index<len(plan['scenes']) or index in result or not local.is_dir() or not plain(local)):
            raise ValueError('Choose one existing local store per authored scene')
        path = local.resolve(strict=True)
        if path==folder or path in result.values():
            raise ValueError('Each mapped scene requires a separate checkpoint store')
        result[index] = path
    return result


def coordinate(project, folder, plan, sources, worker, runtime, author_dll, scene, frames, scene_stores=(),
               cancelled=lambda: False, *, join=None):
    worker,runtime,author_dll = (path.resolve(strict=True) for path in (worker,runtime,author_dll))
    if not worker.is_file() or not runtime.is_dir() or not author_dll.is_file():
        raise ValueError('Supply the qualified worker, FFmpeg runtime directory and HDR author executable dependencies')
    tools = [Path(shutil.which(name)).resolve(strict=True) for name in ('ffmpeg','ffprobe')]
    paths = {project,worker,author_dll,*sources,*tools,*runtime.glob('*.dll')}
    if any(path.is_relative_to(folder) for path in paths):
        raise ValueError('Use a separate project qualification folder outside the pinned inputs')
    scene_stores = mapped_stores(plan,folder,scene_stores)
    if join is not None and (scene is not None or frames is not None):
        raise ValueError('Select either one scene to qualify or an existing checkpoint range to join')
    if scene in scene_stores:
        raise ValueError('The coordinator uses mapped existing scene stores read-only')
    folder.mkdir(parents=True,exist_ok=True)
    if not folder.is_dir() or not plain(folder):
        raise ValueError('Use a local project qualification folder')
    lock = folder/'.lease'
    if (lock.exists() or lock.is_symlink()) and (not plain(lock) or not lock.is_file() or lock.stat().st_nlink!=1):
        raise ValueError('The project qualification lock is invalid')
    with lease(lock) as owned:
        if not owned:
            raise ValueError('The project qualification already has an active owner')
        started = time.perf_counter()
        pins = {str(path):content_identity(path,cancelled) for path in sorted(paths)}
        pinning_seconds = time.perf_counter()-started
        if pins[str(project)]['sha256'] != plan['project_sha256']:
            raise ValueError('The original project changed during planning')
        record = folder/'original-plan.json'
        expected = {'plan': plan,'pins':pins, 'scene_stores': {str(k):str(v) for k,v in scene_stores.items()}}
        if not record.exists():
            if set(folder.iterdir())!={lock}:
                raise ValueError('Use a new directory for a project qualification plan')
            write_record(record,expected)
        if read_record(record)!=expected:
            raise ValueError('The original project plan, media or runtime changed')
        if join is not None:
            from benchmarks.phase3a_mixed_join import publish_join
            return publish_join(project,folder,plan,pins,author_dll,join,scene_stores,cancelled,
                                progress=lambda message:print(message,flush=True),pinning_seconds=pinning_seconds)
        if scene is None:
            return readiness(folder,plan,pins,cancelled,scene_stores=scene_stores)
        if not 0<=scene<len(plan['scenes']):
            raise ValueError('Select an authored scene from the original plan')
        selected = plan['scenes'][scene]
        if selected['route']=='managed-fallback-required':
            raise ValueError('This scene needs an independently qualified managed fallback')
        first,last = frames or selected['frames']
        if not selected['frames'][0]<=first<last<=selected['frames'][1]:
            raise ValueError('Select a window within the requested authored scene')
        camera = selected['route']=='indexed-camera'
        if not camera and [first,last]!=selected['frames']:
            raise ValueError('Qualify the complete original still interval')
        return qualify(project,folder/f'scene-{scene:02d}',first,last,mixed_worker=worker,runtime=runtime,
                       author_dll=author_dll,segment_frames=selected['segment_frame_budget'],
                       accumulate_camera=camera,checkpoints_only=camera,cancelled=cancelled,
                       progress=lambda message:print(message,flush=True))


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('project',type=Path)
    parser.add_argument('work',type=Path,nargs='?')
    parser.add_argument('--segment-frames',type=int,default=600)
    parser.add_argument('--pinned-session',type=Path,help='Reuse an earlier session pin for the planning-only inventory')
    parser.add_argument('--scene-store',action='append',nargs=2,default=[],metavar=('SCENE','PATH'),
                        help='Inspect an existing scene cohort at its original storage location')
    parser.add_argument('--scene',type=int,help='Qualify this zero-based authored scene instead of checking assembly readiness')
    parser.add_argument('--frames',type=int,nargs=2,metavar=('FIRST','LAST'),help='Qualify an aligned window within the selected camera scene')
    parser.add_argument('--join',type=int,nargs=2,metavar=('FIRST','LAST'),
                        help='Publish a bounded camera and still range from verified scene checkpoints')
    parser.add_argument('--worker',type=Path)
    parser.add_argument('--runtime',type=Path)
    parser.add_argument('--author-dll',type=Path)
    args = parser.parse_args()
    project = args.project.resolve(strict=True)
    plan,sources = load_plan(project,args.segment_frames)
    if args.work:
        if not all((args.worker,args.runtime,args.author_dll)) or (args.frames and args.scene is None) or args.pinned_session:
            parser.error('Qualification requires the worker, runtime and HDR author paths, and windows require a scene')
        report = coordinate(project,args.work.resolve(),plan,sources,args.worker,args.runtime,args.author_dll,
                            args.scene,args.frames,args.scene_store,join=args.join)
    else:
        if args.scene is not None or args.frames or args.join or args.scene_store:
            parser.error('A qualification work directory is required for a selected scene')
        report = plan
        if args.pinned_session:
            report['earlier_media_pin'] = earlier_media_pin(project,sources,plan,args.pinned_session)
    print(json.dumps(report))

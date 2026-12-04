"""Publish a bounded original camera-and-still range from verified scene checkpoints."""
from fractions import Fraction
from hashlib import sha256
from importlib.metadata import version
import json
import os
from pathlib import Path
import shutil
import tempfile
import time

from benchmarks.phase3a_original_project import checkpoint_binding, scene_session_error, scene_store
from benchmarks.phase3a_segment_assembly import tile_durations
from benchmarks.phase3a_segment_resume import (
    MAX_PICTURES, MAX_SPANS, MIN_PSNR, TIMESCALE, VERSION, Span, assemble, canonical, check_cancelled,
    content_identity, published, read_record, require, reusable, stat_identity, write_record,
)
from export_scratch import lease, plain
from hdr10plus_fast import author_options
from main10_quality import quality_report
from native_project_plan import run_capture
import color_management
import sequences
import server


def select_slots(plan, frame_range):
    first,last = frame_range
    require(0 <= first < last <= plan['pictures'] and last-first <= MAX_PICTURES,
            f'Select a valid range of up to {MAX_PICTURES} original pictures')
    rate = Fraction(plan['fps'])
    selected = []
    routes = set()
    for scene in plan['scenes']:
        start,end = scene['frames']
        if end <= first or start >= last:
            continue
        route = scene['route']
        require(route in {'indexed-camera', 'managed-static-still'},
                'This scene requires separate managed fallback qualification')
        routes.add(route)
        slots = []
        for index,binding in enumerate(scene['segments']):
            a,b = binding['frame_range']
            if b <= first or a >= last:
                continue
            require(first <= a < b <= last, 'Align the range to complete original checkpoint slots')
            require(start <= a < b <= end and Span(a,b,start,rate).binding == binding,
                    'A scene has an inconsistent original checkpoint binding')
            slots.append((index,binding,Span(a,b,first,rate)))
        require(slots, 'A selected scene has no original checkpoint slots')
        selected.append((scene,slots))
    require(len(routes) == 2, 'Select an original range crossing a camera and still edit')
    spans = [span for _,slots in selected for _,_,span in slots]
    require(2 <= len(spans) <= MAX_SPANS, f'Select between 2 and {MAX_SPANS} original checkpoint slots')
    tile_durations([span.relative for span in spans],last-first,rate)
    return selected, spans


def publication_settings(plan, cancelled):
    tools = [Path(shutil.which(name)).resolve(strict=True) for name in ('ffmpeg','ffprobe')]
    versions = [run_capture([path,'-version'],cancelled=cancelled)[0].decode().splitlines()[0] for path in tools]
    return {'version': VERSION, 'raw_input_gate': True, 'quality_floor_db': MIN_PSNR, 'time_base': f'1/{TIMESCALE}',
            'picture_provider': 'indexed-camera-and-prepared-stills', 'filter_threads_per_worker': min(4,os.cpu_count() or 1),
            'pillow_version': version('pillow'), 'numpy_version': version('numpy'), 'tool_versions': versions,
            'x265_parameters': color_management.x265_metadata(plan['output']['color'])}


def encoder_options(output, settings):
    return ['-c:v','libx265','-preset',output['preset'],'-crf',str(output['crf']),
            '-profile:v','main10','-pix_fmt','yuv420p10le','-x265-params',settings['x265_parameters']+':log-level=0',
            '-color_primaries','bt2020','-color_trc','smpte2084','-colorspace','bt2020nc','-color_range','tv',
            '-tag:v','hvc1','-b:v',str(round(output['bitrate']*1_000_000)),'-threads','4',
            '-movie_timescale',str(TIMESCALE),'-video_track_timescale',str(TIMESCALE),'-movflags','+faststart']


def stage_checkpoint(source, target, binding, span, route, output, options, budget, cancelled):
    require(source.is_file() and plain(source), f'Missing checkpoint for {span.first}:{span.last}')
    identity = stat_identity(source)
    require(shutil.disk_usage(target.parent).free >= budget+identity[2],
            'Insufficient local scratch to stage the next verified checkpoint')
    # Keep the store immutable and verify the exact bytes that assembly will open.
    digest = sha256()
    with source.open('rb') as original, target.open('xb') as copy:
        remaining = identity[2]
        while remaining:
            check_cancelled(cancelled)
            block = original.read(min(remaining, 1024*1024))
            require(block, 'Checkpoint changed during staging')
            copy.write(block)
            digest.update(block)
            remaining -= len(block)
        require(not original.read(1) and stat_identity(source) == identity, 'Checkpoint changed during staging')
    receipt = source.with_suffix('.json')
    require(read_record(receipt).get('encoder_options') == options, 'Original checkpoint encoder settings differ')
    try:
        proof = reusable(target,receipt,binding,span.pictures,cancelled)
    except (AttributeError,TypeError,ValueError,OSError) as error:
        raise ValueError(f'Invalid checkpoint receipt for {span.first}:{span.last}') from error
    require(proof, f'Invalid checkpoint receipt for {span.first}:{span.last}')
    quality = proof['raw_input_quality']
    errors = quality['per_frame_squared_error']
    require(all(type(error) is int and error >= 0 for error in errors), 'Invalid original quality errors')
    scores = quality_report(errors,output['width'],output['height'],[(0,span.pictures)])
    require(scores['passed'], 'A staged original checkpoint is below the minimum per-picture PSNR')
    clock = proof.get('source_clock')
    if route == 'indexed-camera':
        require(proof.get('provider') == route and isinstance(clock,dict) and
                proof.get('verified_source_pictures') == quality.get('encoder_input_hashes_checked') == span.pictures and
                all(len(clock.get(key,())) == span.pictures and all(type(value) is int for value in clock[key])
                    for key in ('source_pts','source_dts')) and clock.get('source_time_base'),
                'The staged camera checkpoint is missing exact original packet times or encoder-input verification')
    else:
        require(proof.get('provider') in {'prepared-still','managed-still'},
                'The staged still checkpoint is missing original still verification')
    return proof, scores, clock, digest.hexdigest()


def stage_scene(project, directory, plan, pins, scene, slots, work, settings, options, budget, cancelled):
    lane,lock = scene_store(directory)
    require(lock is not None, f"Missing or invalid checkpoint store for scene {scene['scene']}")
    with lease(lock) as owned:
        require(owned, f"Scene {scene['scene']} checkpoint store has an active owner")
        session = read_record(directory/'session.json')
        error = scene_session_error(session,plan,pins,scene)
        require(not error, f"Scene {scene['scene']}: {error}")
        require(session.get('project') == str(project) and session.get('pins') == pins,
                f"Scene {scene['scene']} checkpoint material pins differ from the original")
        require(all(session.get(key) == value for key,value in settings.items()),
                f"Scene {scene['scene']} checkpoint configuration or runtime differs")
        session_digest = sha256(canonical(session)).hexdigest()
        for index,binding,span in slots:
            source = lane/f'video-{index:03d}.mp4'
            target = work/f'picture-{span.first}.mp4'
            proof,scores,clock,digest = stage_checkpoint(source,target,checkpoint_binding(session_digest,binding),
                                                        span,scene['route'],plan['output'],options,budget,cancelled)
            record = {'scene': scene['scene'], 'slot': index, 'route': scene['route'], 'reused': True,
                      'frame_range': binding['frame_range'], 'original_audio_sample_range': binding['audio_sample_range'],
                      'session_sha256': session_digest, 'checkpoint_sha256': digest,
                      'codec_configuration_sha256': proof['codec_configuration_sha256'],
                      'decoded_picture_chain_sha256': sha256(canonical(proof['decoded_sha256'])).hexdigest(),
                      'minimum_psnr_db': scores['minimum_psnr_db'],
                      'minimum_psnr_frame': span.first+scores['minimum_psnr_frame'], 'source_clock': clock,
                      'saved_encode_and_verify_seconds': proof['encode_seconds']+proof['verify_seconds']}
            yield (target,proof,True), record


def publish_join(project, folder, plan, pins, author_dll, frame_range, stores, cancelled, progress=print, *,
                 pinning_seconds=None):
    started = time.perf_counter()
    selected,spans = select_slots(plan,frame_range)
    first,last = frame_range
    project_bytes = project.read_bytes()
    require(sha256(project_bytes).hexdigest() == plan['project_sha256'], 'The original project changed after pinning')
    state = sequences.playback(server.validate_document(json.loads(project_bytes)))
    for asset in state['assets']:
        resolved = str(Path(asset['path']).resolve())
        if resolved in pins:
            asset['path'] = resolved
    lane = folder/f'joined-{first}-{last}'
    lane.mkdir(exist_ok=True)
    require(plain(lane) and lane.is_dir(), 'Use a local joined delivery directory')
    final = lane/'verified.mp4'
    free = shutil.disk_usage(lane).free
    byte_rate = plan['output']['bitrate']*1_000_000//8
    budget = 1024**3+int(Fraction(last-first,1)/spans[0].rate*(byte_rate*6+16*48000))
    require(free >= budget, 'Insufficient local scratch for original audio and bounded assembly')
    report = {'state': 'running', 'original_frame_range': [first,last], 'frames': last-first,
              'encoder_mode': 'verified-scene-checkpoints', 'preflight_free_scratch_bytes': free,
              'preflight_scratch_budget_bytes': budget, 'source_pin_seconds': pinning_seconds}
    running_written = False
    try:
        with tempfile.TemporaryDirectory(prefix='assembly-', dir=lane) as directory:
            work = Path(directory)
            settings = publication_settings(plan,cancelled)
            options = encoder_options(plan['output'],settings)
            verified = []
            for scene,slots in selected:
                check_cancelled(cancelled)
                store = stores.get(scene['scene'],folder/f"scene-{scene['scene']:02d}")
                verified.extend(stage_scene(project,store,plan,pins,scene,slots,work,settings,options,budget,cancelled))
            results,records = zip(*verified,strict=True)
            require(len({record['codec_configuration_sha256'] for record in records}) == 1,
                    'Encoded scenes have incompatible HEVC codec configurations')
            implementation = sha256(Path(__file__).read_bytes()).hexdigest()
            spec = {'project_sha256': plan['project_sha256'], 'original_frame_range': [first,last],
                    'join_implementation_sha256': implementation, 'checkpoint_attestations': records}
            spec_digest = sha256(canonical(spec)).hexdigest()
            if receipt := published(lane,spec_digest,cancelled,frame_range):
                return receipt
            require(not final.exists() and not final.is_symlink(), 'The existing joined artifact failed its receipt')
            if prior := read_record(lane/'run.json'):
                write_record(lane/f'attempt-{time.time_ns()}.json',prior)
            report.update(spec_sha256=spec_digest, segments=list(records),
                          checkpoint_stage_seconds=time.perf_counter()-started,
                          reused_checkpoints=len(records),
                          saved_checkpoint_encode_and_verify_seconds=sum(item['saved_encode_and_verify_seconds']
                                                                        for item in records))
            write_record(lane/'run.json',report)
            running_written = True
            candidate = assemble(state,spans,results,work,work,author_options(author_dll),cancelled,report,progress,
                                 original_audio=True)
            began = time.perf_counter()
            require(all(content_identity(Path(path),cancelled) == identity for path,identity in pins.items()),
                    'A pinned original input or tool changed while joining scenes')
            report['source_recheck_seconds'] = time.perf_counter()-began
            report['output_sha256'] = content_identity(candidate,cancelled)['sha256']
            report['presentation_time_base'] = f'1/{TIMESCALE}'
            report['seam_presentation_ticks'] = [
                [int(Fraction(frame-first,1)*TIMESCALE/span.rate) for frame in (span.first-1,span.first)]
                for span in spans[1:]]
            with candidate.open('r+b') as artifact:
                os.fsync(artifact.fileno())
            report.update(state='passed',total_seconds=time.perf_counter()-started)
            check_cancelled(cancelled)
            write_record(lane/'run.json',report)
            check_cancelled(cancelled)
            os.link(candidate,final)
    except BaseException as error:
        if not final.exists() and not final.is_symlink():
            report.update(state='cancelled' if cancelled() or isinstance(error,KeyboardInterrupt) else 'rejected',
                          error=str(error),total_seconds=time.perf_counter()-started)
            if not running_written:
                if prior := read_record(lane/'run.json'):
                    write_record(lane/f'attempt-{time.time_ns()}.json',prior)
            write_record(lane/'run.json',report)
        raise
    return report

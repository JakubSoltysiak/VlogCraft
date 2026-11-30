"""Reproduce an original camera checkpoint rejection and test an explicit picture repair."""
import argparse
from fractions import Fraction
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
from time import perf_counter
from types import SimpleNamespace
import wave

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from benchmarks.phase3a_segment_resume import (
    ENCODE_TIMEOUT, Span, assemble, canonical, check_cancelled, content_identity, read_record, require,
    verify_video, video_packets, write_record,
)
from hdr10plus_bitstream import codec_configuration, packet_records
import hdr10plus_export
from hdr10plus_fast import author_options
import hdr_render
from main10_quality import (
    canonical_command, decode_command, main10_errors, quality_report, raw_stream, read_picture, read_raster_hashes,
)
from mixed_export import camera_clip
from native_project_plan import run_capture
from native_project_render import PQ_TAGS, raw_input
from native_project_verification import source_ids, source_snapshot
from original_timeline_audio import checked_wave, samples
import render_engine
import sequences
import server


REPAIRS = ('roi-10', 'qpmax-24')
MAX_TRIAL_PICTURES = 120


def retained_binding(session_file, rejection, retained):
    require(rejection.parent == retained.parent.parent == session_file.parent / 'serial',
            'Each rejected candidate must come from its original checkpoint session')
    session = read_record(session_file)
    record = read_record(rejection)
    binding, verification = record['binding'], record['verification']
    raw_quality = verification['raw_input_quality']
    start, end = binding['frame_range']
    require(0 <= start < end <= start + MAX_TRIAL_PICTURES and session['frame_rate'] == '60' and
            binding['raw_input_gate'] is True and not binding['exact_master'] and
            binding['spec_sha256'] == sha256(canonical(session)).hexdigest() and
            any(entry['frame_range'] == [start, end] for entry in session['spans']) and
            not raw_quality['passed'] and verification['provider'] == 'indexed-camera' and
            verification['verified_source_pictures'] == raw_quality['encoder_input_hashes_checked'] == end - start,
            'Each slot requires a complete original indexed-camera rejection binding')
    attestation = retained.with_name('raster-0.sha256')
    hashes = read_raster_hashes(attestation, end - start)
    chain = sha256(b''.join(map(bytes.fromhex, hashes))).hexdigest()
    require(chain == raw_quality['encoder_input_hash_chain'], 'A retained encoder-input attestation changed')
    return session, (start, end), verification, attestation, hashes, chain


def direct_managed_arguments(state, span, clock, target, work):
    """Run the full managed composition and encoder in a matched closed context."""
    origin = span.first - clock['independent_prefix_frames']
    seek = Fraction(clock['independent_seek'])
    command = hdr_render.command(state, *span.seconds, target, work, camera_context=origin, camera_seek=seek)
    command[command.index('-x265-params') + 1] += ':log-level=0'
    return [command[0], '-benchmark', '-nostats', '-xerror', *command[1:]]


def encoder_arguments(state, span, raw, target, work, repair=None):
    """Keep the saved x265 profile and record the scoped extra quality input."""
    require(repair is None or repair in REPAIRS, 'Unknown bounded picture repair')
    width, height = state['output']['width'], state['output']['height']
    managed = render_engine.segment_command(state, *span.seconds, target, work, 'final', 'video')
    params = managed.index('-x265-params') + 1
    managed[params] += ':log-level=0'
    if repair == 'qpmax-24':
        managed[params] += ':qpmax=24'
    encoder = raw_input(width, height, str(span.rate))
    encoder[encoder.index('pipe:0')] = str(raw)
    feed = 'setsar=1,' + PQ_TAGS
    if repair == 'roi-10':
        feed += ',addroi=x=0:y=0:w=iw:h=ih:qoffset=-1/10:clear=1'
    suffix = managed[managed.index('-an', managed.index('-/filter_complex')):]
    return [encoder[0], '-benchmark', '-nostats', '-xerror', *encoder[1:],
            '-map', '0:v:0', '-vf', feed, *suffix]


def capture_raster(state, span, clock, expected, raw, work, cancelled):
    """Attest each independently regenerated Main10 picture before encoding."""
    start = span.first - clock['independent_prefix_frames']
    seek = Fraction(clock['independent_seek'])
    output = state['output']
    picture = memoryview(bytearray(output['width'] * output['height'] * 3))
    whole = sha256()
    command = canonical_command(state, span.first, span.last, span.rate, work,
                                origin=start, seek=seek, opaque_camera=True)
    with raw.open('xb') as writer, raw_stream(command, work, cancelled) as feed:
        for index, digest in enumerate(expected):
            check_cancelled(cancelled)
            read_picture(feed, picture, index, 'managed Main10 input')
            require(sha256(picture).hexdigest() == digest,
                    f'The managed Main10 input differs at original picture {span.first + index}')
            whole.update(picture)
            writer.write(picture)
        require(not feed.read(1), 'The managed raster contained additional pictures')
    return whole.hexdigest()


def inspect_pictures(path, raw, raw_sha, output, span, work, cancelled, *, input_hashes=None):
    video, = hdr10plus_export.media(path)
    verify_video(path, video, output, span.rate, span.pictures, cancelled)
    packets = video_packets(path, video, span.rate, span.pictures, cancelled, independent=True)
    config = sha256(codec_configuration(video)).hexdigest()
    with raw.open('rb') as original, raw_stream(decode_command(path), work, cancelled) as decoded:
        errors, hashes = main10_errors(original, decoded, output['width'], output['height'], span.pictures,
                                     raw_sha, input_hashes=input_hashes, cancelled=cancelled)
    return {'codec_configuration_sha256': config, 'packet_sha256': packets,
            'decoded_sha256': [item.hex() for item in hashes],
            'quality': quality_report(errors, output['width'], output['height'], [(0, span.pictures)])}


def verify_original_clock(source, clock, span, cancelled):
    points = clock['source_pts']
    pairs = list(zip(points, clock['source_dts'], strict=True))
    desired = dict(pairs)
    require(len(points) == span.pictures and points == sorted(points) and
            all(type(pts) is int and type(dts) is int and desired[pts] == dts for pts, dts in pairs),
            'The retained source clock is incomplete or inconsistent')
    last_pts = points[-1]
    with packet_records(source, 'v:0') as packets:
        for packet in packets:
            check_cancelled(cancelled)
            pts = int(packet[b'pts'])
            last_pts = max(last_pts, pts)
            if pts in desired:
                require(int(packet[b'dts']) == desired.pop(pts), 'An original packet decode timestamp changed')
    require(not desired, 'Original camera packet timestamps could not be reproduced')
    prefix = clock['independent_prefix_frames']
    seek = Fraction(clock['independent_seek'])
    base, origin = Fraction(clock['source_time_base']), Fraction(clock['format_start'])
    final_request = Fraction(clock['first_request']) + (span.pictures - 1) / span.rate
    terminal = last_pts if final_request + origin >= last_pts * base else None
    selection = source_ids(SimpleNamespace(path=source), seek, span.rate, prefix + span.pictures, base,
                           origin, cancelled, terminal_pts=terminal)[prefix:]
    require(selection == points, 'The independently repeated source selection differs from the retained clock')
    repeated = sum(a == b for a, b in zip(selection, selection[1:]))
    require(repeated == clock['repeated_selections'], 'The original repeated-picture count differs')
    return {'verified_source_pictures': len(selection), 'repeated_source_selections': repeated}


def verify_original_pcm(path, expected_pcm_sha, expected_excerpt, cancelled):
    with wave.open(str(path), 'rb') as source:
        checked_wave(source)
        full = sha256()
        for block in samples(source, 0, source.getnframes()):
            check_cancelled(cancelled)
            full.update(block)
        require(full.hexdigest() == expected_pcm_sha, 'The independently qualified original PCM changed')
        excerpt = sha256()
        for block in samples(source, *expected_excerpt['original_sample_range']):
            check_cancelled(cancelled)
            excerpt.update(block)
    require(excerpt.hexdigest() == expected_excerpt['pcm_sha256'],
            'The repaired excerpt does not contain the independent original PCM positions')


def retain_reaudit_inputs(raw, repaired, work, folder, cancelled):
    """Publish both checked transient inputs together after verification."""
    require(raw.parent == repaired.parent == work, 'Only trial-owned scratch inputs can be retained')
    staged = work / 're-audit-inputs'
    target = folder / staged.name
    require(not target.exists() and not target.is_symlink(), 'The re-audit input directory already exists')
    staged.mkdir()
    for source, name in ((raw, 'managed-main10.yuv'), (repaired, 'repaired-video.mp4')):
        with source.open('r+b') as file:
            os.fsync(file.fileno())
        os.link(source, staged / name)
    check_cancelled(cancelled)
    os.rename(staged, target)


def run_trial(project, session_file, rejection, retained, folder, *, repair=None, compare_direct=False,
              retain_repair_inputs=False, author_dll=None, original_pcm=None, original_pcm_sha256=None,
              cancelled=lambda: False):
    """Check one original slot and verify an optional standalone repair."""
    require(repair is None or repair in REPAIRS, 'Unknown bounded picture repair')
    require(repair is None or (author_dll and original_pcm and original_pcm_sha256),
            'A repair requires the HDR10+ author and the independently qualified original PCM and its SHA-256')
    require(not retain_repair_inputs or repair, 'Retaining re-audit inputs requires an explicit repair')
    project, session_file, rejection, retained = (path.resolve(strict=True)
                                                   for path in (project, session_file, rejection, retained))
    session, (first, last), verification, raster, raster_hashes, chain = retained_binding(
        session_file, rejection, retained)
    span = Span(first, last, first, Fraction(60))
    baseline = verification['raw_input_quality']
    clock = verification['source_clock']
    folder = folder.resolve()
    require(not any(path.is_relative_to(folder) for path in (project, session_file, rejection, retained)),
            'Use a new private trial folder outside the original and retained files')
    started = perf_counter()
    stop = lambda: cancelled() or perf_counter() - started > ENCODE_TIMEOUT
    document = project.read_bytes()
    parsed = json.loads(document)
    require(parsed.get('version') == 4, 'Use the exact original project with source ticks')
    state = sequences.playback(server.validate_document(parsed))
    output = state['output']
    require((output['width'], output['height'], output['encoder'], output['preset'], output['crf'],
             output['bitrate']) == (3840, 2160, 'libx265', 'slow', 20, 60) and
            output == session['output'] and session['project'] == str(project),
            'Use the retained original UHD60 x265 Slow CRF 20 project')
    assets = {asset['id']: asset for asset in state['assets']}
    clip = camera_clip(state, assets, first, last, span.rate, [])
    require(clip is not None, 'The original range is not an eligible camera slot')
    source = Path(assets[clip['assetId']]['path']).resolve(strict=True)
    tools = [Path(shutil.which(name)).resolve(strict=True) for name in ('ffmpeg', 'ffprobe')]
    sources = source_snapshot(state, include_hidden_audio=True) if repair else {source}
    material = [project, *sources, *tools]
    if repair:
        material.append(author_dll.resolve(strict=True))
    pins = {path: content_identity(path, stop) for path in material}
    require(sha256(document).hexdigest() == pins[project]['sha256'] and
            all(identity == session['pins'].get(str(path)) for path, identity in pins.items()),
            'Original source, project or runtime identity differs from the retained session')
    for asset in state['assets']:
        path = Path(asset['path']).resolve()
        if path in pins:
            asset['path'] = str(path)
    retained_pins = {path: content_identity(path, stop) for path in (session_file, rejection, retained, raster)}
    original_clock = verify_original_clock(source, clock, span, stop)
    folder.mkdir(parents=True, exist_ok=False)
    report = {'state': 'running', 'absolute_range': [first, last], 'source_sha256': pins[source]['sha256'],
              'project_sha256': pins[project]['sha256'], 'source_clock': clock, 'encoder_input_hash_chain': chain,
              'original_clock_verification': original_clock,
              'retained_rejection_sha256': retained_pins[rejection]['sha256'],
              'retained_artifact_sha256': retained_pins[retained]['sha256']}
    try:
        with tempfile.TemporaryDirectory(prefix='study-', dir=folder) as temp:
            work = Path(temp)
            require(shutil.disk_usage(work).free >= span.pictures * output['width'] * output['height'] * 3 + 1024**3,
                    'Insufficient scratch for the original Main10 raster')
            raw = work / 'managed-main10.yuv'
            began = perf_counter()
            raw_sha = capture_raster(state, span, clock, raster_hashes, raw, work, stop)
            report.update(raster_seconds=perf_counter() - began, managed_raster_sha256=raw_sha,
                          exact_encoder_input_pictures=span.pictures)
            accelerated = inspect_pictures(retained, raw, raw_sha, output, span, work, stop)
            require(accelerated['quality']['per_frame_squared_error'] == baseline['per_frame_squared_error'],
                    'The retained below-floor picture errors did not reproduce')
            report['retained_quality'] = accelerated
            variants = [('managed-control', None)]
            if compare_direct:
                variants.append(('managed-direct', None))
            if repair:
                variants.append(('explicit-repair', repair))
            for label, adjustment in variants:
                part = work / f'{label}.mp4'
                command = (direct_managed_arguments(state, span, clock, part, work) if label == 'managed-direct'
                           else encoder_arguments(state, span, raw, part, work, adjustment))
                began = perf_counter()
                run_capture(command, cwd=work, timeout=ENCODE_TIMEOUT, cancelled=stop)
                encoded = perf_counter()
                proof = inspect_pictures(part, raw, raw_sha, output, span, work, stop)
                artifact = content_identity(part, stop)
                report[label] = {**proof, 'encode_seconds': encoded - began,
                                 'audit_seconds': perf_counter() - encoded, 'encoded_bytes': artifact['stat'][2],
                                 'artifact_sha256': artifact['sha256'],
                                 'encoder_feed': command[command.index('-vf') + 1] if '-vf' in command else None,
                                 'crf': command[command.index('-crf') + 1],
                                 'preset': command[command.index('-preset') + 1],
                                 'x265_parameters': command[command.index('-x265-params') + 1],
                                 'complete_codec_configuration_matches_retained':
                                     proof['codec_configuration_sha256'] == accelerated['codec_configuration_sha256'],
                                 'matched_retained': proof == accelerated}
                if label == 'managed-control':
                    require(proof == accelerated, 'Matched managed encoding did not reproduce the retained output')
                elif label == 'managed-direct':
                    report[label]['comparison_state'] = 'matched' if proof == accelerated else 'distinct'
            if repair:
                require(proof['quality']['passed'], 'The explicit repair failed the unchanged picture floor')
                delivery = report['isolated_delivery'] = {'repair': repair, 'ordinary_checkpoint': False}
                author = author_options(author_dll)
                completed = assemble(state, [span], [(part, proof, False)], work, work, author, stop,
                                     delivery, lambda *_: None, original_audio=True)
                final_video, _ = hdr10plus_export.media(completed)
                pre_author, = hdr10plus_export.media(part)
                require(codec_configuration(final_video) == codec_configuration(pre_author),
                        'Final authoring changed the complete repaired HEVC codec configuration')
                delivery['complete_codec_configuration_matches_pre_author'] = True
                with raw.open('rb') as original, raw_stream(decode_command(completed), work, stop) as decoded:
                    errors, hashes = main10_errors(original, decoded, output['width'], output['height'], span.pictures,
                                                 raw_sha, cancelled=stop)
                require(errors == proof['quality']['per_frame_squared_error'] and
                        [value.hex() for value in hashes] == proof['decoded_sha256'] and
                        delivery['verified_hdr10plus_records'] == span.pictures,
                        'Final authoring changed repaired pictures or failed HDR10+ verification')
                verify_original_pcm(original_pcm, original_pcm_sha256, delivery['original_audio'], stop)
                delivery['output_sha256'] = content_identity(completed, stop)['sha256']
            require(all(content_identity(path, stop) == identity for path, identity in (pins | retained_pins).items()),
                    'An original input or retained artifact changed during verification')
            if repair:
                with completed.open('r+b') as file:
                    os.fsync(file.fileno())
                check_cancelled(stop)
                if retain_repair_inputs:
                    retain_reaudit_inputs(raw, part, work, folder, stop)
                    delivery['retained_reaudit_inputs'] = True
                os.link(completed, folder / 'standalone-verified.mp4')
            report['state'] = 'passed'
    except (OSError, ValueError, RuntimeError) as error:
        report.update(state='rejected', error=str(error))
        raise
    finally:
        report['total_seconds'] = perf_counter() - started
        write_record(folder / 'quality-context.json', report)
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ('project', 'session_file', 'rejection', 'retained', 'folder'):
        parser.add_argument(arg, type=Path)
    parser.add_argument('--repair', choices=REPAIRS)
    parser.add_argument('--compare-direct', action='store_true')
    parser.add_argument('--retain-repair-inputs', action='store_true')
    parser.add_argument('--author-dll', type=Path)
    parser.add_argument('--original-pcm', type=Path)
    parser.add_argument('--original-pcm-sha256')
    print(json.dumps(run_trial(**vars(parser.parse_args()))))

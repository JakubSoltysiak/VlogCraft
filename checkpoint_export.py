"""Restartable Main10/HDR10+ editor export on the original timeline."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager, nullcontext
from dataclasses import dataclass
from fractions import Fraction
from hashlib import sha256
import json
import marshal
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from threading import Event
from time import perf_counter, time_ns
from types import CodeType

import numpy
import PIL
from PIL import Image

from export_raster_options import constant_still_clip, hold_quantized_picture
from export_scratch import create, lease, plain
from hdr_layers import TEXT_RENDERER, canvas_text, project_text_fonts, title_font_path
from hdr10plus_bitstream import codec_configuration, conformance_issues, length_size, packet_records, sample_metadata
from main10_quality import canonical_command, decode_command, main10_errors, quality_report, raw_stream, read_picture, read_raster_hashes
from mixed_export import camera_clip, first_picture_is_idr
from native_project_plan import Ineligible, compile_project, run_capture, write_plan, write_sources
from native_project_render import NativeFailure, PQ_TAGS, ProjectVideo, parallel_camera_x265, probe_frames, raw_input
from native_project_verification import original_seek_window, verify_source_clocks, verify_static
from original_timeline_audio import encode_aac, render_pcm, verify_aac
from project_store import atomic_write, io_path
import hdr10plus_export
import managed_grade_routes
import hdr10plus_master
import hdr_render
import render_engine
import sequences
import timeline_transitions
import timing


RATE = Fraction(60)
TIMESCALE = 120000
TICKS = 2000
GRID = 120
X265_POOLS = (2, 8)
TIMEOUT = 40 * 60
# The retained indexed and prepared UHD trials peak around 4.3 and 3.9 GiB
# for their respective process trees. Admission leaves room for both workloads.
OVERLAP_HEADROOM_BYTES = 8 * 1024**3
POLICY = 'main10-all-pictures-roi-v1'
ROI = 'addroi=x=0:y=0:w=iw:h=ih:qoffset=-1/10:clear=1'
HEX = re.compile('[0-9a-f]{64}')
PACKET_HASH = re.compile('SHA256:[0-9a-fA-F]{64}')
AUDIO_CLIP_KEYS = {'volume', 'audioDetached', 'bass', 'treble', 'pan', 'compress', 'mastering'}
ENCODE_FIELDS = ('width', 'height', 'fps', 'encoder', 'preset', 'crf', 'bitrate', 'color')
VIDEO_MODULES = (
    'checkpoint_export', 'main10_quality', 'animation', 'color_management', 'grading', 'hdr_layers',
    'hdr_render', 'hdr10plus_bitstream', 'hdr10plus_export', 'mixed_export', 'native_project_plan',
    'native_project_render', 'native_project_verification', 'native_source_seek', 'render_engine',
    'sequences', 'timeline_transitions', 'timing', 'video_effects', 'export_raster_options',
)
AUDIO_MODULES = ('original_timeline_audio', 'render_engine', 'audio_edit', 'animation', 'sequences',
                 'timeline_transitions', 'timing', 'native_project_plan', 'hdr10plus_bitstream')
ASSEMBLY_MODULES = ('checkpoint_export', 'hdr10plus_master', 'hdr10plus_authoring',
                    'hdr10plus_fast', 'hdr_render', 'hdr10plus_export', 'hdr10plus_bitstream')


def require(condition, message):
    if not condition:
        raise ValueError(message)


def check(cancelled):
    if cancelled():
        raise RuntimeError('Checkpoint export cancelled')


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False,
                      separators=(',', ':')).encode('utf-8')


def identity(value):
    return sha256(canonical(value)).hexdigest()


def file_stamp(info):
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def hash_file(path, cancelled, target=None):
    """Hash the bytes read and, if requested, copy those exact bytes into owned staging."""
    digest = sha256()
    before_path = file_stamp(path.stat())
    with path.open('rb') as source:
        before = file_stamp(os.fstat(source.fileno()))
        # Windows CPython can use different volume/file-ID representations for
        # a pathname and an open CRT descriptor. Compare each clock to itself.
        require(before[2] == before_path[2] and (os.name == 'nt' or before == before_path),
                'An export dependency changed while opening it')
        remaining = before[2]
        while remaining:
            check(cancelled)
            data = source.read(min(1024*1024, remaining))
            require(data, 'An export dependency changed while reading it')
            digest.update(data)
            if target is not None:
                require(target.write(data) == len(data), 'An export artifact was only partially written')
            remaining -= len(data)
        require(not source.read(1) and before == file_stamp(os.fstat(source.fileno())) and
                before_path == file_stamp(path.stat()),
                'An export dependency changed while reading it')
    return digest.hexdigest()


def stable_code(code):
    return code.replace(co_filename='', co_consts=tuple(stable_code(value) if isinstance(value, CodeType) else value
                                                        for value in code.co_consts))


def module_pins(names):
    # The frozen and source editor both load Python code. Checkout and installed
    # paths must not influence the fingerprint of otherwise identical code.
    import importlib
    result = {}
    for name in names:
        module = importlib.import_module(name)
        source = Path(module.__file__)
        code = (compile(source.read_bytes(), '', 'exec', dont_inherit=True)
                if not getattr(sys, 'frozen', False) and source.suffix == '.py' and source.is_file()
                else module.__spec__.loader.get_code(name))
        require(isinstance(code, CodeType), f'Could not fingerprint the export dependency {name}')
        result[name] = sha256(marshal.dumps(stable_code(code))).hexdigest()
    return result


def pin_files(paths, cancelled):
    return {str(path): hash_file(path, cancelled) for path in sorted(set(paths))}


@contextmanager
def locked_dependencies(paths):
    """Keep FFmpeg inputs on their pinned Windows files until publication."""
    if os.name != 'nt':
        yield
        return
    import ctypes
    from ctypes import wintypes

    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    open_file = kernel.CreateFileW
    open_file.argtypes = (wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
                          wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE)
    open_file.restype = wintypes.HANDLE
    close = kernel.CloseHandle
    close.argtypes = (wintypes.HANDLE,)
    close.restype = wintypes.BOOL
    invalid = ctypes.c_void_p(-1).value
    with ExitStack() as owners:
        for path in paths:
            handle = open_file(str(io_path(path)), 0x80000000, 1, None, 3, 0x80, None)
            if handle == invalid:
                raise OSError(ctypes.get_last_error(), f'Could not hold export input {path.name} open for reading')
            owners.callback(close, handle)
        yield


def read_record(path, limit=2*1024*1024):
    path = io_path(path)
    try:
        if not plain(path) or not path.is_file() or path.stat().st_nlink != 1 or path.stat().st_size > limit:
            return None
        record = json.loads(path.read_bytes())
        payload = record['payload']
        if record['sha256'] == identity(payload):
            return payload
    except (OSError, KeyError, TypeError, ValueError):
        pass
    return None


def write_record(path, payload):
    atomic_write(path, canonical({'sha256': identity(payload), 'payload': payload}))


def local_directory(path):
    path.mkdir(exist_ok=True)
    require(plain(path) and path.is_dir(), 'Use a local checkpoint directory owned by VlogCraft')
    return path


def store_root(profile):
    return io_path(Path(profile)/'export-checkpoints')


@dataclass(frozen=True)
class Slot:
    scene_first: int
    scene_last: int
    first: int
    last: int

    @property
    def count(self):
        return self.last-self.first


def preflight(state):
    managed_grade_routes.refuse(state, "Checkpoint export")
    count = hdr10plus_master.preflight(state)
    settings = state['output']
    require((settings['width'], settings['height'], timing.rate(settings['fps']), settings.get('encoder'),
             settings.get('preset'), settings.get('crf'), settings.get('bitrate')) ==
            (3840, 2160, RATE, 'libx265', 'slow', 20, 60) and 'maxCLL' in settings['color'],
            'Checkpoint export requires UHD60, HEVC Slow CRF 20, 60 Mb/s and complete HDR mastering metadata')
    return count


def picture_project(state):
    tracks = []
    for track in state['tracks']:
        if track['type'] != 'video' or track.get('hidden'):
            continue
        clips = []
        for clip in track['clips']:
            picture = {name: value for name, value in clip.items() if name not in AUDIO_CLIP_KEYS}
            if 'keys' in picture:
                keys = {name: points for name, points in picture.pop('keys').items() if name != 'volume'}
                if keys:
                    picture['keys'] = keys
            if picture.get('transitionIn'):
                picture['transitionIn'] = {name: value for name, value in picture['transitionIn'].items()
                                           if name != 'audio'}
            clips.append(picture)
        tracks.append({'id': track['id'], 'type': 'video', 'clips': clips})
    output={key:value for key,value in state['output'].items() if key!='mastering'}
    projected={**state, 'output':output, 'tracks':tracks}
    if render_engine.mastered_clock(state):
        projected['_masteredClock']=True
    return projected


def output_range(count, frame_range):
    if frame_range is None:
        return 0, count
    require(isinstance(frame_range, (list, tuple)) and len(frame_range) == 2 and
            all(type(value) is int for value in frame_range), 'Choose an original picture range')
    first, last = frame_range
    require(0 <= first < last <= count, 'Choose a range on the original edit')
    return first, last


def slots_for(state, count, frame_range=None, grid=GRID):
    require(type(grid) is int and grid in (120, 600), 'Choose a 120- or 600-picture checkpoint grid')
    first, last = output_range(count, frame_range)
    scenes = render_engine.frame_spans(state, RATE)
    covered = scenes[-1][1] if scenes else 0
    if covered < count:
        scenes.append((covered, count))
    selected = []
    for a, b in scenes:
        for start in range(a, b, grid):
            end = min(start+grid, b)
            if end <= first or start >= last:
                continue
            selected.append(Slot(a, b, max(first, start), min(last, end)))
    require(selected and selected[0].first == first and selected[-1].last == last,
            'Original checkpoints do not cover the requested timeline')
    return selected


def slot_tracks(state, slot, transitions):
    tracks = []
    # A managed subdivided graph can depend on the complete authored scene.
    start, stop = float(slot.scene_first/RATE), float(slot.scene_last/RATE)
    active, _ = render_engine.active_clips(state, start, stop)
    for track in state['tracks']:
        clips = [clip for owner, clip in active if owner is track]
        for pair in transitions:
            if pair.track is track and pair.start < slot.scene_last and pair.end > slot.scene_first:
                clips.extend(clip for clip in (pair.left, pair.right) if clip not in clips)
        if clips:
            tracks.append({'id': track['id'], 'clips': clips})
    return tracks


def title_fonts(tracks_by_slot):
    names = {}
    for tracks in tracks_by_slot:
        for track in tracks:
            for clip in track['clips']:
                if clip['kind'] == 'title':
                    name = clip.get('titleFont', 'segoe')
                    names[name] = names.get(name, False) or canvas_text(clip)
    return {name: path for name, required in names.items()
            if (path := title_font_path(name, required=required)) is not None}


def slot_recipe(state, slot, tracks, pins, fonts, tools, native, grid, camera_route, x265_pool=2):
    assets = {asset['id']: asset for asset in state['assets']}
    asset_ids = {clip['assetId'] for track in tracks for clip in track['clips'] if clip.get('assetId')}
    dependency = [{'asset': assets[asset_id], 'sha256': pins[assets[asset_id]['path']]}
                  for asset_id in sorted(asset_ids)]
    font_paths = {fonts[clip.get('titleFont', 'segoe')] for track in tracks for clip in track['clips']
                  if clip['kind'] == 'title' and clip.get('titleFont', 'segoe') in fonts}
    recipe = {'policy': POLICY, 'grid': grid, 'scene': [slot.scene_first, slot.scene_last],
            'range': [slot.first, slot.last], 'output': {key: state['output'][key] for key in ENCODE_FIELDS},
            'tracks': tracks, 'fonts': {str(path): pins[str(path)] for path in sorted(font_paths)},
            'assets': dependency, 'tools': tools, 'native': native, 'camera_route': camera_route}
    # Positive-strength creative grades are refused in preflight. A bypassed
    # assignment still references the hash of validated embedded LUT samples.
    transform = managed_grade_routes.implementation(tracks)
    if transform:
        recipe['managedCreativeTransform'] = transform
    if any(canvas_text(clip) for track in tracks for clip in track['clips']):
        recipe['text_renderer'] = list(TEXT_RENDERER)
    if x265_pool != 2:
        recipe['x265_pool'] = x265_pool
    return recipe


def run(command, work, cancelled, timeout=TIMEOUT):
    check(cancelled)
    try:
        return run_capture(command, cwd=work, cancelled=cancelled, timeout=timeout)
    except subprocess.CalledProcessError as error:
        details = error.stderr[-3000:].decode('utf-8', errors='replace').strip()
        raise RuntimeError('Checkpoint media tool failed' + (': '+details if details else '')) from error


def camera_source_clock(program, clocks, cancelled):
    base, origin, stamps, selected = clocks[0]
    points = [stamps[index] for index in selected]
    source = program.sources[0]
    remaining, decode = set(points), {}
    with packet_records(source.path, 'v:0') as packets:
        for packet in packets:
            check(cancelled)
            stamp = int(packet[b'pts'])
            if stamp in remaining:
                decode[stamp] = int(packet[b'dts'])
                remaining.remove(stamp)
                if not remaining:
                    break
    require(not remaining, 'The indexed selection has no matching original decode timestamps')
    anchor, skip = program.source_contexts.get((0, 0), (source.requests[0], 0))
    seek, prefix = original_seek_window(anchor, skip, program.fps, base, origin, stamps[-1])
    return {'source_path': str(source.path), 'source_time_base': str(base), 'format_start': str(origin),
            'source_pts': points, 'source_dts': [decode[point] for point in points],
            'orientation': source.orientation, 'dimensions': list(source.size),
            'interpretation': list(source.interpretation), 'original_anchor': str(anchor),
            'original_prefix_frames': skip, 'seek': str(seek), 'prefix': prefix}


def plan_camera_source(state, slot, work, cancelled):
    program = compile_project(state, work, camera_raster=True, camera_spans=[(slot.first, slot.last)])
    clocks = write_sources(work/'sources.bin', program, cancelled, first_time=True, camera_range=True,
                           keyframe_seek=True, camera_raster=True)
    return program, clocks


def verify_camera_source(program, clocks, slot, cancelled):
    require(verify_source_clocks(program, clocks, cancelled, camera_raster=True) == slot.count,
            'The indexed source selection did not cover every picture')
    return camera_source_clock(program, clocks, cancelled)


def indexed_base(state, slot, command, work, runtime, cancelled, start_raster=None):
    began = perf_counter()
    program, clocks = plan_camera_source(state, slot, work, cancelled)
    write_plan(work/'plan.bin', program)
    prepared = perf_counter()
    clock = None
    if start_raster is not None:
        clock = verify_camera_source(program, clocks, slot, cancelled)
        start_raster(clock)
    encoding = perf_counter()
    with ProjectVideo(program, work, runtime/'VlogCraftProject.exe', runtime, TIMEOUT, cancelled,
                      'gpu32-camera-raster', None, direct_pipe=True, fast_raster=True) as owned:
        owned(command, work)
        native = owned.receipt()
        if native.get('adapter') != 'AMD Radeon(TM) 890M Graphics':
            raise Ineligible('The adapter is outside the qualified indexed-camera route')
    encoded = perf_counter()
    if clock is None:
        clock = verify_camera_source(program, clocks, slot, cancelled)
    checked = perf_counter()
    return clock, {'preparation_seconds': prepared-began, 'encode_seconds': encoded-encoding,
                   'encoder_feed_seconds': owned.encoder_seconds, 'encoder_cpu_seconds': owned.encoder_cpu_seconds,
                   'source_clock_seconds': (encoding-prepared if start_raster is not None else checked-encoded),
                   'worker_seconds': native['wall_ms']/1000,
                   'worker_readback_ms': native.get('readback_ms'), 'worker_write_ms': native.get('write_ms'),
                   'resident_sources': native.get('resident_sources'),
                   'peak_worker_bytes': native['peak_rss_bytes'], 'peak_gpu_local_bytes': native['gpu_local_bytes'],
                   'peak_gpu_shared_bytes': native['gpu_nonlocal_bytes']}


def raster_command(state, slot, work, clock):
    if clock:
        return canonical_command(state, slot.first, slot.last, RATE, work, origin=slot.first-clock['prefix'],
                                 seek=Fraction(clock['seek']), opaque_camera=True)
    still = constant_still_clip(state, slot.scene_first, slot.scene_last, RATE)
    if still is not None:
        asset = next(a for a in state['assets'] if a['id'] == still['assetId'])
        if Path(asset['path']).suffix.lower() in ('.jpg', '.jpeg', '.png'):
            try:
                with Image.open(asset['path']) as image:
                    single = image.format in ('JPEG', 'PNG') and getattr(image, 'n_frames', 1) == 1
            except (OSError, Image.DecompressionBombError):
                single = False
            if single:
                # The complete scene has one unchanging still. Begin at its
                # authored origin, preserving the managed graph and quantizer.
                command = canonical_command(state, slot.scene_first, slot.scene_first+slot.count, RATE, work)
                return hold_quantized_picture(command, slot.count, RATE, work)
    # Render the original scene clock, then trim its canonical output. Restarting
    # the effect/source graph at each checkpoint can change VFR and effect phase.
    command = canonical_command(state, slot.scene_first, slot.scene_last, RATE, work)
    graph = Path(command[command.index('-/filter_complex')+1])
    if slot.first != slot.scene_first or slot.last != slot.scene_last:
        source = graph.read_text(encoding='utf-8').rstrip()
        require(source.endswith('[finished]'), 'Unexpected canonical picture graph')
        origin = slot.first-slot.scene_first
        graph.write_text(source.removesuffix('[finished]') +
                         f'[canonical];\n[canonical]trim=start_frame={origin}:end_frame={origin+slot.count},'
                         'setpts=PTS-STARTPTS[finished]\n', encoding='utf-8')
        command[command.index('-frames:v')+1] = str(slot.count)
    return command


def capture_raster(state, slot, raster, work, clock, cancelled):
    began = perf_counter()
    check(cancelled)
    output = state['output']
    size = output['width']*output['height']*3
    require(shutil.disk_usage(work).free > size*slot.count+512*1024**2,
            'Insufficient export scratch for one canonical Main10 checkpoint')
    buffer = memoryview(bytearray(size))
    hashes = []
    whole = sha256()
    with raster.open('xb') as writer, raw_stream(raster_command(state, slot, work, clock), work, cancelled) as feed:
        for frame in range(slot.count):
            check(cancelled)
            read_picture(feed, buffer, frame, 'canonical Main10 raster')
            hashes.append(sha256(buffer).hexdigest())
            whole.update(buffer)
            require(writer.write(buffer) == size, 'The canonical raster could not be written completely')
        require(not feed.read(1), 'The canonical Main10 raster contains extra pictures')
    return {'canonical_raster_sha256': whole.hexdigest(), 'canonical_picture_sha256': hashes,
            'raster_seconds': perf_counter()-began, 'canonical_raster_bytes': raster.stat().st_size}


def raster_overlap_admission():
    if os.name != 'nt':
        return {'enabled': False, 'reason': 'Windows capacity measurement unavailable'}
    import ctypes as ct
    from ctypes import wintypes as wt

    class PerformanceInformation(ct.Structure):
        _fields_ = [('cb', wt.DWORD), *[(name, ct.c_size_t) for name in
                    ('CommitTotal', 'CommitLimit', 'CommitPeak', 'PhysicalTotal', 'PhysicalAvailable',
                     'SystemCache', 'KernelTotal', 'KernelPaged', 'KernelNonpaged', 'PageSize')],
                    *[(name, wt.DWORD) for name in ('HandleCount', 'ProcessCount', 'ThreadCount')]]

    stats = PerformanceInformation()
    stats.cb = ct.sizeof(stats)
    if not ct.windll.psapi.GetPerformanceInfo(ct.byref(stats), stats.cb):
        return {'enabled': False, 'reason': 'Windows capacity measurement unavailable'}
    physical = stats.PhysicalAvailable * stats.PageSize
    commit = (stats.CommitLimit - stats.CommitTotal) * stats.PageSize
    enabled = min(physical, commit) >= OVERLAP_HEADROOM_BYTES
    return {'enabled': enabled, 'reason': 'capacity available' if enabled else 'insufficient memory headroom',
            'available_physical_bytes': physical, 'available_commit_bytes': commit,
            'required_headroom_bytes': OVERLAP_HEADROOM_BYTES}


def indexed_checkpoint(state, slot, command, work, runtime, raster, cancelled, admission):
    overlapped = bool(admission and admission['enabled'])
    stop = Event()
    raster_failed = Event()
    future = None
    overlap_start = None
    with (ThreadPoolExecutor(max_workers=1) if overlapped else nullcontext()) as executor:
        def watch_raster(result):
            if not stop.is_set() and not cancelled() and result.exception() is not None:
                raster_failed.set()

        def start_raster(clock):
            nonlocal future, overlap_start
            overlap_start = perf_counter()
            future = executor.submit(capture_raster, state, slot, raster, work, clock,
                                     lambda: stop.is_set() or cancelled())
            future.add_done_callback(watch_raster)

        indexed = None
        try:
            native_cancelled = (lambda: raster_failed.is_set() or cancelled()) if overlapped else cancelled
            indexed = indexed_base(state, slot, command, work, runtime, native_cancelled,
                                   start_raster if overlapped else None)
        except (Ineligible, NativeFailure, OSError, subprocess.SubprocessError) as error:
            if future is not None and future.done() and not cancelled():
                # The native worker scope has drained. Raise the original
                # independent producer failure instead of retrying managed.
                future.result()
            fallback = str(error)[-1500:]
        finally:
            if indexed is None:
                stop.set()
        if indexed is not None:
            captured = future.result() if future is not None else None
            if captured is not None:
                admission.update(outcome='overlapped', base_and_raster_wall_seconds=perf_counter()-overlap_start)
            clock, stats = indexed
            return clock, stats, captured, None
    # Drain the overlapped writer before replacing a partial raster. Independent
    # raster and attestation failures after a successful native encode propagate.
    check(cancelled)
    raster.unlink(missing_ok=True)
    if admission is not None:
        admission['outcome'] = 'native fallback'
    return None, None, None, fallback


def encoder_arguments(output, managed, raster, target, repair):
    command = raw_input(output['width'], output['height'], str(RATE))
    command[command.index('pipe:0')] = str(raster)
    feed = 'setsar=1,'+PQ_TAGS+(','+ROI if repair else '')
    suffix = managed[managed.index('-an', managed.index('-/filter_complex')):]
    suffix[-1] = str(target)
    return [command[0], '-benchmark', '-nostats', '-xerror',
            *command[1:], '-map', '0:v:0', '-vf', feed, *suffix]


def packet_timeline(path, video, count, cancelled, *, hdr10plus=False):
    base = Fraction(video['time_base'])
    require(base == Fraction(1, TIMESCALE), 'The video has an unexpected time base')
    hashes = [None]*count
    first_dts = None
    with path.open('rb') as source, packet_records(path, 'v:0', hashes=True) as packets:
        width = length_size(video)
        for index, packet in enumerate(packets):
            check(cancelled)
            frame = hdr10plus_master.picture_number(packet, base, RATE, count)
            dts = int(packet[b'dts'])
            if first_dts is None:
                require(frame == 0 and b'K' in packet[b'flags'] and first_picture_is_idr(source, packet, width),
                        'The checkpoint does not begin with an independent HEVC IDR')
                first_dts = dts
            require(hashes[frame] is None and int(packet[b'duration']) == TICKS and
                    dts == first_dts+index*TICKS and dts <= int(packet[b'pts']),
                    'The video decode and presentation timestamps are incomplete or discontinuous')
            if hdr10plus:
                block = sample_metadata(source, int(packet[b'pos']), int(packet[b'size']), width)
                require(block is not None and not conformance_issues(block),
                        'The final delivery has an invalid HDR10+ picture record')
            hashes[frame] = packet[b'data_hash'].decode('ascii')
    require(all(hashes), 'The video has missing presentation pictures')
    return hashes


def check_video(video, output, count):
    require((video['width'], video['height'], video['time_base'], int(video['start_pts']),
             int(video['duration_ts']), int(video['nb_frames']), Fraction(video['avg_frame_rate']),
             video.get('chroma_location'), video.get('codec_tag_string')) ==
            (output['width'], output['height'], '1/120000', 0, count*TICKS, count, RATE, 'left', 'hvc1'),
            'The Main10 video declarations or presentation endpoint differ from the original edit')


def audit_attempt(path, output, slot, raster, raster_sha, work, cancelled, x265_pool=2):
    began = perf_counter()
    video, = hdr10plus_export.media(path)
    check_video(video, output, slot.count)
    codec = codec_configuration(video)
    if x265_pool != 2:
        settings = {f'numa-pools={x265_pool}'.encode('ascii'), b'frame-threads=2', b'rc=crf', b'crf=20.0'}
        require(settings <= set(codec.split(b' ')), 'The checkpoint does not declare the requested x265 configuration')
    packets = packet_timeline(path, video, slot.count, cancelled)
    frames = probe_frames(path, cancelled, TIMEOUT)
    require(len(frames) == slot.count and all(int(row['pts']) == index*TICKS for index, row in enumerate(frames))
            and verify_static(frames, output['color']) and verify_static(frames[:1], output['color']),
            'The checkpoint did not decode at every expected timestamp with the specified static HDR')
    declarations_verified = perf_counter()
    with raster.open('rb') as raw, raw_stream(decode_command(path), work, cancelled) as decoded:
        errors, pictures = main10_errors(raw, decoded, output['width'], output['height'], slot.count,
                                        raster_sha, cancelled=cancelled)
    quality = quality_report(errors, output['width'], output['height'], [(0, slot.count)])
    return {'picture_count': slot.count, 'closed_idr': True, 'exact_video_pts': True, 'static_hdr_matches': True,
            'packet_and_static_verify_seconds': declarations_verified-began,
            'reconstruction_verify_seconds': perf_counter()-declarations_verified,
            **({'verified_x265_pool': x265_pool} if x265_pool != 2 else {}),
            'codec_sha256': sha256(codec).hexdigest(), 'packet_sha256': packets,
            'decoded_sha256': [digest.hex() for digest in pictures], 'quality': quality}


def hashes_cover(values, count, pattern=HEX):
    return (isinstance(values, list) and len(values) == count and
            all(isinstance(value, str) and pattern.fullmatch(value) for value in values))


def valid_proof(proof, recipe, slot):
    if not isinstance(proof, dict) or proof.get('recipe') != recipe:
        return False
    try:
        attempts, result = proof['attempts'], proof['attempts'][-1]
        repaired = len(attempts) == 2
        if not (len(attempts) in (1, 2) and attempts[0]['roi'] is None and
                (not repaired or (attempts[0]['state'] == 'rejected' and result['roi'] == ROI and
                                  result['roi_effective'] is True and result['config_matches_base'] is True and
                                  attempts[0]['quality']['passed'] is False)) and
                result['state'] == 'passed' and result['picture_count'] == slot.count and
                all(result.get(field) is True for field in ('closed_idr', 'exact_video_pts', 'static_hdr_matches')) and
                HEX.fullmatch(result['sha256']) and HEX.fullmatch(result['codec_sha256']) and
                HEX.fullmatch(proof['canonical_raster_sha256']) and
                hashes_cover(proof['canonical_picture_sha256'], slot.count) and
                hashes_cover(result['decoded_sha256'], slot.count) and
                hashes_cover(result['packet_sha256'], slot.count, PACKET_HASH)):
            return False
        if repaired and (attempts[0]['decoded_sha256'] == result['decoded_sha256'] or
                         attempts[0]['codec_sha256'] != result['codec_sha256'] or
                         attempts[0]['sha256'] == result['sha256']):
            return False
        if 'x265_pool' in recipe and (recipe['x265_pool'] != 8 or
                not all(attempt.get('verified_x265_pool') == recipe['x265_pool'] for attempt in attempts)):
            return False
        for attempt in attempts:
            errors = attempt['quality']['per_frame_squared_error']
            if (not isinstance(errors, list) or len(errors) != slot.count or
                    any(type(value) is not int or value < 0 for value in errors)):
                return False
            output = recipe['output']
            if quality_report(errors, output['width'], output['height'], [(0, slot.count)]) != attempt['quality']:
                return False
        if not result['quality']['passed']:
            return False
        providers = {'managed': ('managed',), 'indexed-camera': ('indexed-camera', 'managed'),
                     'prepared-camera': ('prepared-camera',)}
        # Older local receipts can still be audited by the standalone verifier.
        eligible = providers[recipe['camera_route']] if 'camera_route' in recipe else ('indexed-camera', 'managed')
        if proof['provider'] not in eligible:
            return False
        if proof['provider'] in ('indexed-camera', 'prepared-camera'):
            clock = proof['source_clock']
            if (not clock['source_time_base'] or not all(
                    isinstance(clock.get(field), list) and len(clock[field]) == slot.count and
                    all(type(tick) is int for tick in clock[field]) for field in ('source_pts', 'source_dts'))):
                return False
        return True
    except (AttributeError, IndexError, KeyError, TypeError, ValueError):
        return False


def copy_checked(source, target, expected, cancelled):
    copied = opened = False
    try:
        if not plain(source) or not source.is_file() or source.stat().st_nlink != 1:
            return False
        with target.open('xb') as copy:
            opened = True
            copied = hash_file(source, cancelled, copy) == expected
    except FileNotFoundError:
        return False
    finally:
        # Delete only a file we created, never an existing destination.
        if opened and not copied:
            target.unlink(missing_ok=True)
    return copied


def stage_existing(folder, recipe, slot, staged, cancelled):
    folder = io_path(folder)
    proof = read_record(folder/'receipt.json')
    if valid_proof(proof, recipe, slot):
        attempt = proof['attempts'][-1]
        artifact = folder/f"{attempt['sha256']}.mp4"
        try:
            if artifact.stat().st_size == attempt['bytes'] and copy_checked(artifact, staged, attempt['sha256'], cancelled):
                return proof
        except FileNotFoundError:
            pass
    return None


def commit_checkpoint(folder, source, proof, cancelled):
    """Make independently verified bytes durable before publishing their receipt."""
    folder = io_path(folder)
    digest = proof['attempts'][-1]['sha256']
    artifact = folder/f'{digest}.mp4'
    pending = folder/f'.checkpoint-{time_ns()}.partial'
    try:
        if artifact.exists() or artifact.is_symlink():
            require(plain(artifact) and artifact.is_file() and artifact.stat().st_nlink == 1,
                    'The checkpoint store contains an unexpected artifact')
        require(copy_checked(source, pending, digest, cancelled), 'The encoded checkpoint changed')
        with pending.open('r+b') as handle:
            os.fsync(handle.fileno())
        check(cancelled)
        os.replace(pending, artifact)
        check(cancelled)
        write_record(folder/'receipt.json', proof)
        return artifact
    finally:
        pending.unlink(missing_ok=True)


def build_slot(state, slot, folder, recipe, staged, profile, destination, runtime, cancelled, progress,
               verify_dependencies, required_codec, raster_overlap=False):
    # Give each encoder/renderer attempt its own catalogued scratch. Following a
    # process exit, the only reusable entry is the independently verified receipt.
    with create(profile, destination) as work:
        base, repaired = work/'checkpoint-base.mp4', work/'checkpoint-repaired.mp4'
        managed = render_engine.segment_command(state, float(slot.first/RATE), float(slot.last/RATE),
                                                base, work, 'final', 'video')
        managed[managed.index('-x265-params')+1] += ':log-level=0'
        x265_pool = recipe.get('x265_pool', 2)
        if x265_pool == 8:
            # Use one setting for every route and the conditional repair. x265
            # records its pool in the HEVC configuration used to join slots.
            managed = parallel_camera_x265(managed)
        output = state['output']
        proof = {'recipe': recipe, 'provider': 'managed', 'attempts': [],
                 'encoder': {'preset': 'slow', 'crf': 20, 'parameters': managed[managed.index('-x265-params')+1]}}
        clock = None
        captured = None
        raster = work/'checkpoint.yuv'
        route = recipe['camera_route']
        admission = None
        if raster_overlap:
            admission = (raster_overlap_admission() if route == 'indexed-camera' else
                         {'enabled': False, 'reason': 'Checkpoint does not use indexed camera input'})
            admission['outcome'] = 'serial'
            proof['raster_overlap'] = admission
            overlap_status = ('Raster overlap admitted' if admission['enabled'] else
                              'Sequential raster verification · '+admission['reason'])
            progress('checkpoint-encode', f'Preparing original pictures {slot.first}–{slot.last-1}',
                     rasterOverlapStatus=overlap_status)
        if route == 'prepared-camera':
            began = perf_counter()
            program, clocks = plan_camera_source(state, slot, work, cancelled)
            prepared = perf_counter()
            clock = verify_camera_source(program, clocks, slot, cancelled)
            proof.update(provider=route, source_clock=clock,
                         prepared_stages={'preparation_seconds': prepared-began,
                                          'source_clock_seconds': perf_counter()-prepared})
        elif route == 'indexed-camera':
            clock, stats, captured, fallback = indexed_checkpoint(state, slot, managed, work, runtime, raster,
                                                                  cancelled, admission)
            if fallback is None:
                proof.update(provider='indexed-camera', source_clock=clock, indexed_stages=stats)
            else:
                proof['managed_fallback'] = fallback
                base.unlink(missing_ok=True)
                if admission is not None:
                    progress('checkpoint-encode', f'Rendering original pictures {slot.first}–{slot.last-1}',
                             rasterOverlapStatus='Sequential raster verification · Native camera input fell back')
        indexed = proof['provider'] == 'indexed-camera'
        captured = captured or capture_raster(state, slot, raster, work, clock, cancelled)
        if indexed:
            expected = read_raster_hashes(work/'raster-0.sha256', slot.count)
            for frame, (native, canonical) in enumerate(zip(expected, captured['canonical_picture_sha256'], strict=True)):
                require(native == canonical, f'The indexed raster differs from the original at picture {slot.first+frame}')
        proof.update(captured)
        raster_sha = captured['canonical_raster_sha256']
        attempts = proof['attempts']
        for repair, path in ((False, base), (True, repaired)):
            if repair:
                progress('checkpoint-repair', f'Repairing original pictures {slot.first}–{slot.last-1} '
                         f"after {attempts[0]['quality']['pictures_below_floor']} pictures fell below 50 dB")
            check(cancelled)
            started = perf_counter()
            warnings = b''
            if repair or not indexed:
                command = encoder_arguments(output, managed, raster, path, repair)
                _, warnings = run(command, work, cancelled)
            encoded = perf_counter()
            if repair:
                require(b'skipping roi' not in warnings.lower(), 'x265 rejected ROI because adaptive quantization is disabled')
            overlap_verified = (admission is not None and admission['outcome'] == 'overlapped')
            progress('checkpoint-verify', f'Verifying every picture in {slot.first}–{slot.last-1}',
                     **({'rasterOverlapStatus': 'Overlapped raster matches the native encoder input'} if overlap_verified else {}))
            attempt = audit_attempt(path, output, slot, raster, raster_sha, work, cancelled, x265_pool)
            benchmark = re.search(rb'utime=([\d.]+)s stime=([\d.]+)s', warnings)
            cpu_seconds = (proof['indexed_stages']['encoder_cpu_seconds'] if not repair and indexed else
                           sum(map(float, benchmark.groups())) if benchmark else None)
            attempt.update(roi=ROI if repair else None,
                           encode_seconds=(proof['indexed_stages']['encode_seconds'] if not repair and indexed
                                           else encoded-started), verify_seconds=perf_counter()-encoded,
                           encode_process_cpu_seconds=cpu_seconds,
                           bytes=path.stat().st_size, sha256=hash_file(path, cancelled))
            quality_passed = attempt['quality']['passed']
            attempt['state'] = 'passed' if quality_passed else 'rejected'
            if repair:
                # The policy requires the same hardware-independent picture data
                # at the input, a changed reconstruction, and the same hvcC.
                prior = attempts[0]
                attempt['roi_effective'] = (attempt['decoded_sha256'] != prior['decoded_sha256'] and
                                            attempt['sha256'] != prior['sha256'])
                attempt['config_matches_base'] = attempt['codec_sha256'] == prior['codec_sha256']
            attempts.append(attempt)
            write_record(folder/f'attempt-{time_ns()}.json', proof)
            if repair:
                require(attempt['roi_effective'] and attempt['config_matches_base'],
                        'The bounded ROI repair was ignored or changed the HEVC configuration')
            if quality_passed:
                require(not required_codec or attempt['codec_sha256'] == required_codec,
                        'The checkpoint HEVC configuration differs from its accepted neighbor')
                require(valid_proof(proof, recipe, slot), 'The complete checkpoint picture proof is invalid')
                verify_dependencies()
                artifact = commit_checkpoint(folder, path, proof, cancelled)
                require(copy_checked(artifact, staged, attempt['sha256'], cancelled),
                        'The committed checkpoint changed before assembly')
                return proof
        raise ValueError(f'Original pictures {slot.first}–{slot.last-1} failed the 50 dB floor after the bounded repair')


def frame_hashes(candidate, frames, work, cancelled):
    command = decode_command(candidate)
    command = [*command[:-3], '-enc_time_base:v', '1/60', '-f', 'framehash', '-hash', 'sha256', 'pipe:1']
    raw, _ = run(command, work, cancelled)
    rows = [line.split(b',') for line in raw.splitlines() if line and not line.startswith(b'#')]
    require(len(rows) == frames and all(int(row[2]) == index for index, row in enumerate(rows)),
            'The final continuous decode does not contain every presentation picture')
    return [row[-1].strip().decode('ascii') for row in rows]


def assemble(state, slots, staged, proofs, work, authoring, cancelled, progress, own_analysis):
    first, last = slots[0].first, slots[-1].last
    count = last-first
    samples = timing.sample_at(last, RATE)-timing.sample_at(first, RATE)
    expected = [proof['attempts'][-1] for proof in proofs]
    metrics = {}

    def runner(command, cwd):
        return run(command, cwd, cancelled)

    progress('checkpoint-audio', 'Rendering continuous original-timeline PCM', 87)
    began = perf_counter()
    pcm = work/'checkpoint-pcm.wav'
    audio = work/'checkpoint-audio.m4a'
    metrics['original_pcm'] = render_pcm(state, first, last, pcm, work, runner, cancelled)
    metrics['pcm_seconds'] = perf_counter()-began
    began = perf_counter()
    encode_aac(pcm, audio, runner, work)
    metrics['aac_encode_seconds'] = perf_counter()-began
    progress('checkpoint-mux', 'Joining verified HEVC checkpoints with the continuous AAC track', 90)
    began = perf_counter()
    playlist = work/'concat.txt'
    lines = []
    for path, slot in zip(staged, slots, strict=True):
        start = timing.nearest(Fraction((slot.first-first)*1_000_000)/RATE)
        stop = timing.nearest(Fraction((slot.last-first)*1_000_000)/RATE)
        seconds, micros = divmod(stop-start, 1_000_000)
        lines.append(f"file '{path.name}'\nduration {seconds}.{micros:06d}\n")
    atomic_write(playlist, ''.join(lines).encode('ascii'))
    clock = hdr_render.final_clock(playlist, RATE, count, cancelled)
    static = work/'checkpoint-static.mp4'
    runner(['ffmpeg', '-v', 'error', '-nostdin', '-n', '-f', 'concat', '-safe', '1', '-auto_convert', '0',
            '-i', playlist, '-i', audio, '-map', '0:v:0', '-map', '1:a:0', '-c', 'copy', *clock,
            '-tag:v', 'hvc1', '-video_track_timescale', str(TIMESCALE), '-movie_timescale', str(TIMESCALE),
            '-movflags', '+faststart', static], work)
    static_video, _ = hdr10plus_export.media(static)
    check_video(static_video, state['output'], count)
    require(packet_timeline(static, static_video, count, cancelled) ==
            [digest for proof in expected for digest in proof['packet_sha256']],
            'Assembly changed picture bytes or their presentation positions')
    metrics['mux_and_packet_verify_seconds'] = perf_counter()-began
    candidate = work/'checkpoint-candidate.mp4'
    began = perf_counter()
    hdr10plus_master.author(static, candidate, work, RATE, count, runner,
                            lambda message, percent: progress('checkpoint-author', message, percent),
                            cancelled, own_analysis, **authoring)
    metrics['author_and_verify_seconds'] = perf_counter()-began
    progress('checkpoint-final-verify', 'Auditing the final continuous decoded pictures and AAC clock', 99)
    began = perf_counter()
    video, audio_stream = hdr10plus_export.media(candidate)
    check_video(video, state['output'], count)
    configuration = sha256(codec_configuration(video)).hexdigest()
    require(all(proof['codec_sha256'] == configuration for proof in expected),
            'The final HEVC codec configuration differs from the original checkpoints')
    packet_timeline(candidate, video, count, cancelled, hdr10plus=True)
    require(frame_hashes(candidate, count, work, cancelled) ==
            [digest for proof in expected for digest in proof['decoded_sha256']],
            'The final continuous decode differs from the verified isolated pictures')
    metrics.update(aac=verify_aac(candidate, audio_stream, samples, work/'checkpoint-decoded.wav',
                                  runner, cancelled), final_audit_seconds=perf_counter()-began,
                   verified_pictures=count, hdr10plus_pictures=count, continuous_decode_pictures=count,
                   joins=[slot.first for slot in slots[1:]], clock='1/120000')
    from mastering_settings import get
    limiter=get(state['output'],'limiter')
    if limiter:
        from mastering_dsp import verify_peak
        metrics['masteringPCM']=verify_peak(pcm,limiter['ceilingDbtp'],cancelled=cancelled)
        metrics['masteringMeasurement']={**verify_peak(candidate,limiter['ceilingDbtp'],cancelled=cancelled),
                                         'ceilingDbtp':limiter['ceilingDbtp']}
    return candidate, metrics


def audio_graph_scenes(state, first, last):
    """Derive the contributor list from the same clock and virtual clips as the PCM renderer."""
    assets = {asset['id']: asset for asset in state['assets']}
    virtual = timeline_transitions.audio_state(state, RATE)
    for start, end in render_engine.frame_spans(state, RATE, authored_text_cuts=False):
        if start >= last or end <= first:
            continue
        _, selected = render_engine.active_clips(virtual, float(start/RATE), float(end/RATE))
        # The renderer consumes the whole original scene before slicing.
        contributors = []
        seen = set()
        for track, clip in selected:
            asset = assets.get(clip.get('assetId'))
            if (not asset or not asset.get('hasAudio') or asset['kind'] == 'image' or clip['kind'] == 'title' or
                    clip['id'] in seen or
                    (render_engine._gain(track, clip) <= 0 and not clip.get('keys', {}).get('volume'))):
                continue
            seen.add(clip['id'])
            contributors.append((track, clip))
        yield start, end, contributors


def bind_sources(state, picture_tracks, audio_scenes):
    ids = {clip.get('assetId') for tracks in picture_tracks for track in tracks for clip in track['clips']}
    ids.update(clip['assetId'] for _, _, clips in audio_scenes for _, clip in clips)
    from mastering_settings import active
    if active(state):
        from programme_dependencies import recipe
        ids.update(asset['id'] for asset in recipe(state)['assets'])
    assets = [dict(asset, path=str(Path(asset['path']).resolve(strict=True))) if asset['id'] in ids else asset
              for asset in state['assets']]
    sources = {Path(asset['path']) for asset in assets if asset['id'] in ids}
    return {**state, 'assets': assets}, sources


def pcm_recipe(state, first, last, pins, audio_scenes):
    from mastering_settings import active
    if active(state):
        from programme_dependencies import recipe
        programme=recipe(state)
        return {'programme':programme,'range':[first,last],
                'originals':{asset['id']:pins[asset['path']] for asset in programme['assets']}}
    assets = {asset['id']: asset for asset in state['assets']}
    dependencies = set()
    scenes = []

    def binding(track, clip):
        dependency = clip.get('assetId')
        dependencies.add(dependency)
        sound_keys = ('id', 'assetId', 'position', 'start', 'end', 'speed', 'volume', 'fadeIn', 'fadeOut',
                      'audioDetached', 'bass', 'treble', 'pan', 'compress', '_crossfades')
        return ({key: track[key] for key in ('id', 'type', 'volume', 'hidden', 'muted', 'solo') if key in track},
                {key: clip[key] for key in sound_keys if key in clip},
                clip.get('keys', {}).get('volume'))

    for start, end, selected in audio_scenes:
        scenes.append({'range': [start, end], 'clips': [binding(track, clip) for track, clip in selected]})
    sources = {asset_id: {'asset': assets[asset_id], 'sha256': pins[assets[asset_id]['path']]}
               for asset_id in sorted(dependencies - {None})}
    return {'scenes': scenes, 'sources': sources, 'range': [first, last], 'fps': state['output']['fps']}


def open_resume(profile, job_id):
    require(isinstance(job_id, str) and re.fullmatch('[0-9a-f]{32}', job_id), 'Select a local checkpoint export job')
    root = io_path(Path(profile)/'export-jobs')
    folder = root/job_id
    record_path, snapshot_path = folder/'status.json', folder/'project.json'
    try:
        require(all(plain(path) for path in (root, folder, record_path, snapshot_path)),
                'The checkpoint export record is not locally owned')
        require(record_path.stat().st_size <= 65536 and snapshot_path.stat().st_size <= 64*1024**2 and
                record_path.stat().st_nlink == snapshot_path.stat().st_nlink == 1, 'Invalid checkpoint export record')
        record = json.loads(record_path.read_bytes())
        raw = snapshot_path.read_bytes()
        require(record.get('job_id') == job_id and record.get('schema_version') == 1 and
                record['options']['checkpoint_export'] is True and
                record['status']['status'] in {'error', 'cancelled', 'interrupted'} and
                sha256(raw).hexdigest() == record['snapshot_sha256'], 'The checkpoint export snapshot is invalid')
        snapshot = json.loads(raw)
        stored_fonts = snapshot.pop('_textFonts', None)
        if stored_fonts is not None:
            require(project_text_fonts(snapshot) == stored_fonts,
                    'The text font or renderer changed since this checkpoint job. Start a new export.')
        return record, snapshot
    except (OSError, KeyError, TypeError) as error:
        raise ValueError('The checkpoint export job or its snapshot could not be read') from error


def summarize(report):
    picture_count, audio_count = report['verified_pictures'], report['aac']['audio_endpoint_samples']
    scores = [item['minimum_psnr_db'] for item in report['checkpoints']]
    minimum = min(scores, key=float)
    result = {'verificationPolicy': POLICY, 'deliveredBackend': 'verified-checkpoints',
            'checkpointX265Pool': report['identity'].get('x265_pool', 2),
            'frames': picture_count, 'verifiedFrames': picture_count, 'verifiedHdr10PlusFrames': picture_count,
            'verifiedAudioSamples': audio_count, 'minimumRawPsnrDb': minimum,
            'reusedCheckpoints': report['reused_checkpoints'], 'repairedCheckpoints': report['repaired_checkpoints']}
    if 'masteringMeasurement' in report:
        result['masteringMeasurement']=report['masteringMeasurement']
    overlap = report.get('raster_overlap')
    if overlap is not None:
        result.update(checkpointRasterOverlap=True, rasterOverlapCheckpoints=overlap['overlapped'],
                      rasterOverlapSequentialCheckpoints=overlap['sequential'])
    return result


def plan_inputs(state, frame_range=None, grid=GRID, *, cancelled=None):
    """Resolve the video and PCM dependencies of the frozen original range."""
    count = preflight(state)
    flat = sequences.playback(state)
    picture = picture_project(flat)
    slots = slots_for(picture, count, frame_range, grid)
    first, last = slots[0].first, slots[-1].last
    from mastering_settings import active
    if active(state):
        import mastering_dsp
        endpoint = timing.sample_at(last, RATE)
        if cancelled is None:
            mastering_dsp.check_admission(state, endpoint)
        else:
            mastering_dsp.admit(state, last_sample=endpoint, cancelled=cancelled)
    transitions, _ = timeline_transitions.plan(picture)
    picture_tracks = [slot_tracks(picture, slot, transitions) for slot in slots]
    fonts = title_fonts(picture_tracks)
    audio_scenes = list(audio_graph_scenes(flat, first, last))
    state, sources = bind_sources(flat, picture_tracks, audio_scenes)
    picture = {**picture, 'assets': state['assets']}
    return state, picture, slots, picture_tracks, fonts, audio_scenes, sources


def export(state, destination, profile, runtime, *, cancelled, progress, publish, own_analysis,
           frame_range=None, grid=GRID, camera_mode='indexed', x265_pool=2, raster_overlap=False):
    require(camera_mode in ('indexed', 'prepared'), 'Unknown checkpoint camera mode')
    require(type(x265_pool) is int and x265_pool in X265_POOLS, 'Choose an x265 pool of 2 or 8 workers')
    require(type(raster_overlap) is bool, 'Choose whether to overlap checkpoint rasterization')
    started = perf_counter()
    state, picture, slots, picture_tracks, fonts, audio_scenes, sources = plan_inputs(
        state, frame_range, grid, cancelled=cancelled)
    first, last = slots[0].first, slots[-1].last
    transitions, _ = timeline_transitions.plan(picture)
    root = local_directory(store_root(profile))
    entries = local_directory(root/'slots')
    outputs = local_directory(root/'outputs')
    lock = root/'.lease'
    if lock.exists() or lock.is_symlink():
        require(plain(lock) and lock.is_file() and lock.stat().st_nlink == 1, 'Invalid checkpoint store lease')
    progress('checkpoint-preparing', 'Checking original media and export tools', 1)
    ffmpeg, ffprobe = (Path(shutil.which(tool) or tool).resolve(strict=True) for tool in ('ffmpeg', 'ffprobe'))
    runtime = Path(runtime).resolve(strict=True) if runtime else None
    author_dll = runtime/'hdr-statistics.dll' if runtime and (runtime/'hdr-statistics.dll').is_file() else None
    worker = runtime/'VlogCraftProject.exe' if runtime and (runtime/'VlogCraftProject.exe').is_file() else None
    native_files = {worker, *(path.resolve() for path in runtime.glob('*.dll') if path != author_dll)} if worker else set()
    with lease(lock) as owned:
        require(owned, 'Another export already owns this checkpoint store')
        began = perf_counter()
        paths = {ffmpeg, ffprobe, *native_files, *sources, *fonts.values()}
        if author_dll:
            paths.add(author_dll)
        with locked_dependencies(paths), create(profile, destination) as work:
            from hdr10plus_fast import author_options
            authoring = author_options(author_dll) if author_dll else {}
            pins = pin_files(paths, cancelled)
            settings = {'ffmpeg': pins[str(ffmpeg)], 'ffprobe': pins[str(ffprobe)],
                        'numpy': numpy.__version__, 'pillow': PIL.__version__, 'python': sys.version}
            video_tools = {**settings, 'code': module_pins(VIDEO_MODULES)}
            native = {path.name: pins[str(path)] for path in sorted(native_files)} if native_files else None
            assets = {asset['id']: asset for asset in picture['assets']}
            recipes = []
            for slot, tracks in zip(slots, picture_tracks, strict=True):
                admitted = camera_clip(picture, assets, slot.first, slot.last, RATE, transitions) is not None
                route = 'managed'
                if admitted:
                    if camera_mode == 'prepared':
                        route = 'prepared-camera'
                    elif native:
                        route = 'indexed-camera'
                recipes.append(slot_recipe(picture, slot, tracks, pins, fonts, video_tools,
                                           native if route == 'indexed-camera' else None, grid, route, x265_pool))
            from mastering_settings import active
            modules=AUDIO_MODULES+(('mastering_dsp','mastering_settings','programme_dependencies') if active(state) else ())
            audio_spec = {'code': module_pins(modules), 'tools': settings,
                          'timeline': pcm_recipe(state, first, last, pins, audio_scenes)}
            delivery = {'range': [first,last], 'policy': POLICY,
                        'slot_keys': [identity(recipe) for recipe in recipes], 'pcm_key': identity(audio_spec),
                        'assembly': module_pins(ASSEMBLY_MODULES),
                        'hdr10plus_author': pins[str(author_dll)] if author_dll else None}
            if any(clip.get('textLayout') == 'caption' for track in picture['tracks'] for clip in track['clips']):
                delivery['captionBurnIn'] = state['output'].get('captionBurnIn', True)
            if x265_pool != 2:
                delivery['x265_pool'] = x265_pool
            destination_key = identity(str(destination))
            pin_seconds = perf_counter()-began
            if destination.is_file():
                with locked_dependencies((destination,)):
                    destination_digest = hash_file(destination, cancelled)
                    previous = read_record(outputs/f'{destination_key}-{destination_digest}.json')
                    if previous and previous.get('identity') == delivery and previous.get('output_sha256') == destination_digest:
                        check(cancelled)
                        return summarize(dict(previous, reused_checkpoints=len(slots),
                                              raster_overlap={'overlapped':0,'sequential':0} if raster_overlap else None))

            staged = [work/f'checkpoint-{slot.first}.mp4' for slot in slots]
            proofs, records = [], []
            codec = None

            def recheck_inputs(recipe):
                check(cancelled)
                # Windows file sharing prevents changes while the verified
                # reader owns these paths. Rehash slot dependencies on POSIX.
                if os.name != 'nt':
                    subset = {Path(item['asset']['path']) for item in recipe['assets']} | set(map(Path, recipe['fonts']))
                    require(all(hash_file(path, cancelled) == pins[str(path)] for path in subset),
                            'An original picture source changed during checkpoint export')

            for index, (slot, staged_part, recipe) in enumerate(zip(slots, staged, recipes, strict=True), 1):
                check(cancelled)
                folder = local_directory(entries/identity(recipe))
                percent = 2+84*(slot.first-first)//(last-first)

                def slot_progress(stage, message, **fields):
                    progress(stage, message, percent, segment=index, segments=len(slots), frames=slot.first-first,
                             encodedSeconds=(slot.first-first)/float(RATE), **fields)

                slot_progress('checkpoint-encode', f'Preparing original pictures {slot.first}–{slot.last-1}',
                              **({'rasterOverlapStatus':None} if raster_overlap else {}))
                began = perf_counter()
                existing = stage_existing(folder, recipe, slot, staged_part, cancelled)
                if existing:
                    slot_progress('checkpoint-reused', f'Reused verified pictures {slot.first}–{slot.last-1}')
                proof = existing or build_slot(picture, slot, folder, recipe, staged_part, profile, destination,
                                               runtime if recipe['native'] else None, cancelled, slot_progress,
                                               lambda: recheck_inputs(recipe), codec, raster_overlap)
                final = proof['attempts'][-1]
                require(codec is None or final['codec_sha256'] == codec,
                        'Accepted checkpoints have incompatible HEVC codec configurations')
                codec = final['codec_sha256']
                proofs.append(proof)
                row = {'range': [slot.first,slot.last], 'receipt_key': identity(recipe), 'reused': bool(existing),
                                'sha256': final['sha256'], 'provider': proof['provider'],
                                'minimum_psnr_db': final['quality']['minimum_psnr_db'],
                                'minimum_psnr_frame': slot.first+final['quality']['minimum_psnr_frame'],
                                'attempts': len(proof['attempts']), 'checkpoint_seconds': perf_counter()-began}
                if raster_overlap:
                    row['raster_overlap'] = {'outcome':'reused'} if existing else proof['raster_overlap']
                records.append(row)
            with locked_dependencies(staged):
                require(all(hash_file(part, cancelled) == proof['attempts'][-1]['sha256']
                            for part, proof in zip(staged, proofs, strict=True)),
                        'A staged checkpoint changed before the final packet copy')
                candidate, report = assemble(state, slots, staged, proofs, work, authoring, cancelled,
                                             progress, own_analysis)
            began = perf_counter()
            require(pin_files(paths, cancelled) == pins, 'An original input or export tool changed during export')
            report.update(identity=delivery, checkpoints=records, output_bytes=candidate.stat().st_size,
                          output_sha256=hash_file(candidate, cancelled), input_recheck_seconds=perf_counter()-began,
                          input_pin_seconds=pin_seconds, total_seconds=perf_counter()-started,
                          reused_checkpoints=sum(row['reused'] for row in records),
                          repaired_checkpoints=sum(row['attempts'] == 2 for row in records))
            if raster_overlap:
                overlapped = sum(row['raster_overlap']['outcome'] == 'overlapped' for row in records)
                report['raster_overlap'] = {'overlapped':overlapped,
                                            'sequential':len(records)-overlapped-report['reused_checkpoints']}
            # The output path is authoritative. A draft proof beside the prior
            # generation can qualify only the exact bytes it describes.
            receipt = outputs/f"{destination_key}-{report['output_sha256']}.json"
            write_record(receipt, report)
            progress('checkpoint-publish', 'Publishing the complete verified HDR10+ master', 99)
            check(cancelled)
            publish(candidate, destination)
            return summarize(report)

"""Compile continuous stereo programme audio on the original sequence sample clock."""

from bisect import bisect_right
from collections import Counter, OrderedDict
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import re
import shutil
from struct import pack
import subprocess
from tempfile import gettempdir
from threading import Lock
from time import monotonic
from uuid import uuid4

import animation
import audio_edit
import mastering_settings
import timeline_transitions
import timing
import worker_process


VERSION = 1
SAMPLE_RATE = 48000
MAX_INPUTS = 64
PARTITION_INPUTS = 24
FLOAT_FRAME_BYTES = 16
# The shared WAV readers consume ordinary RIFF, including floating analysis WAVs.
MAX_SAMPLES = (2**32 - 4096) // (2 * 4)
DELIVERY_MARGIN_DB = 1.5
METER_TOLERANCE_DB = .05  # half the displayed step of the independent meter
LIMITER_ATTACK_MS = 5
LIMITER_RELEASE_MS = 80
LIMITER_CONTEXT_SAMPLES = 1024  # 240-sample attack + both 64-tap resamplers
FLOAT_STEREO = 'aformat=sample_fmts=dbl:channel_layouts=stereo'
SAMPLE_CLOCK = 'asettb=1/48000,asetpts=N'
WINDOWS_FLAGS = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
_source_cache = OrderedDict()
_source_cache_lock = Lock()
_shared_duck_support = {}
_shared_duck_support_lock = Lock()


class AdmissionError(ValueError):
    """An actionable refusal shared by the mastered monitoring and delivery routes."""

    def __init__(self, message, **details):
        super().__init__(message)
        self.details = details

    def response(self):
        return {'code': 'mastering_admission', 'error': str(self), **self.details}


class PremixCache:
    """Keep exact, completed pre-limiter partitions in owned session scratch."""

    def __init__(self,parent,*,max_bytes=96*1024**2):
        self.parent=parent
        self.max_bytes=max_bytes
        self.entries=OrderedDict()
        self.bytes=0
        self.hits=0
        self.closed=False
        self.lock=Lock()

    def _discard(self,key):
        source,size=self.entries[key]
        source.close()
        del self.entries[key]
        self.bytes-=size

    def copy(self,key,size,output,cancelled):
        with self.lock:
            if key not in self.entries:return False
            source,expected=self.entries[key]
            if expected!=size or os.fstat(source.fileno()).st_size!=expected:
                self._discard(key)
                return False
            source.seek(0)
            _copy_partition(source,output,cancelled)
            self.entries.move_to_end(key)
            self.hits+=1
            return True

    def retain(self,key,path,size,cancelled):
        if size>self.max_bytes:return
        with self.lock:
            if self.closed or cancelled() or key in self.entries:return
            source=None
            try:
                while self.bytes+size>self.max_bytes or len(self.entries)>=12:
                    self._discard(next(iter(self.entries)))
                # Set delete-on-close before moving bytes into the cache. The
                # owned file needs no retained directory or startup sweeper.
                if os.name=='nt':
                    source=os.fdopen(os.open(path,os.O_RDONLY|os.O_BINARY|os.O_TEMPORARY),'rb')
                    os.rename(path,Path(self.parent or gettempdir())/f'vc-audio-{uuid4().hex}.f64')
                else:
                    source=path.open('rb')
                    path.unlink()
            except OSError:
                # This cache is optional. Canonical PCM already owns the verified partition.
                if source is not None:source.close()
                return
            self.entries[key]=(source,size)
            self.bytes+=size

    def clear(self):
        with self.lock:
            for key in list(self.entries):
                try:self._discard(key)
                except OSError:pass

    def close(self):
        with self.lock:
            self.closed=True
            while self.entries:self._discard(next(iter(self.entries)))


def _db_gain(db):
    return f'{10**(db/20):.12g}'


def _samples(seconds):
    return timing.nearest(timing.rational(seconds) * SAMPLE_RATE)


def bounds(state):
    """Return the sample endpoint of the visible original edit timeline."""
    if '_programmeEndSample' in state:
        return state['_programmeEndSample']
    fps = timing.rate(state['output']['fps'])
    frames = max((timeline_transitions.clip_frames(clip, fps)[1]
                  for track in state['tracks'] if not track.get('hidden')
                  for clip in track['clips']
                  if clip.get('assetId') or clip.get('kind') in ('title', 'sequence')), default=0)
    return timing.sample_at(frames, fps)


def _check_cancelled(cancelled, activity):
    if cancelled():
        raise RuntimeError(f'{activity} cancelled')


def _capture(args, cancelled, activity, *, timeout=None):
    _check_cancelled(cancelled, activity)
    deadline = None if timeout is None else monotonic() + timeout
    with worker_process.popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, creationflags=WINDOWS_FLAGS) as process:
        try:
            while True:
                _check_cancelled(cancelled, activity)
                try:
                    stdout, stderr = process.communicate(timeout=.1)
                    _check_cancelled(cancelled, activity)
                    return process.returncode, stdout, stderr
                except subprocess.TimeoutExpired:
                    if deadline is not None and monotonic() >= deadline:
                        raise
        finally:
            if process.poll() is None:
                process.kill()


def _audio_stream(path, cancelled):
    args = ['ffprobe', '-v', 'error', '-select_streams', 'a:0', '-show_entries',
            'stream=channels,channel_layout', '-of', 'json', *audio_edit.wave_format(path), str(path)]
    try:
        code, stdout, _ = _capture(args, cancelled, 'Audio source inspection', timeout=10)
        if code:
            raise ValueError('ffprobe could not read audio stream metadata')
        stream, = json.loads(stdout)['streams']
        channels = stream['channels']
    except (OSError, KeyError, ValueError, subprocess.SubprocessError) as error:
        raise AdmissionError(f'Could not read the primary audio stream in {path.name}. '
                             'Relink a readable original or bypass the active mastering effects.') from error
    layouts = {1: 'mono', 2: 'stereo'}
    if channels not in layouts or stream.get('channel_layout') not in (None, 'unknown', layouts[channels]):
        raise AdmissionError(f'Mastering supports mono and stereo source audio. '
                             f'Relink a supported original for {path.name} or bypass the active mastering effects.')
    return channels


def source_channels(path, *, cancelled=lambda: False):
    """Read the actual primary stream, including for projects with older import metadata."""
    _check_cancelled(cancelled, 'Audio source inspection')
    path = Path(path)
    try:
        from programme_dependencies import audio_source_identity
        identity=audio_source_identity(path,cancelled=cancelled)
        if identity[1] is None:
            raise FileNotFoundError(path)
    except OSError as error:
        raise AdmissionError(f'Audio source {path.name} is unavailable. Relink the original in the Media Library.') from error
    key = tuple(identity)
    with _source_cache_lock:
        channels = _source_cache.get(key)
        if channels is not None:
            _source_cache.move_to_end(key)
            return channels
    channels = _audio_stream(path, cancelled)
    with _source_cache_lock:
        _source_cache[key] = channels
        _source_cache.move_to_end(key)
        if len(_source_cache) > 256:
            _source_cache.popitem(last=False)
    return channels


def _contributors(state, endpoint):
    if any(clip.get('kind') == 'sequence' for track in state['tracks'] for clip in track['clips']):
        raise AdmissionError('Mastering requires a flat timeline. Move nested sequence contents to top-level tracks.')
    fps = timing.rate(state['output']['fps'])
    expanded = timeline_transitions.audio_state(state, fps)
    solo = any(track.get('solo') for track in expanded['tracks'])
    assets = {asset['id']: asset for asset in expanded['assets']}
    tracks = []
    for track in expanded['tracks']:
        if (track.get('muted') or (solo and not track.get('solo')) or track.get('volume', 1) == 0
                or (track['type'] == 'video' and track.get('hidden'))):
            continue
        clips = []
        for clip in sorted(track['clips'], key=lambda item: item['position']):
            if (not clip.get('assetId') or clip.get('audioDetached')
                    or (clip.get('volume', 1) == 0 and not clip.get('keys', {}).get('volume'))):
                continue
            asset = assets.get(clip['assetId'])
            if asset is None:
                raise AdmissionError('An audio contributor references an unlinked source. Relink it in the Media Library.')
            if asset['kind'] == 'image' or (asset['kind'] != 'audio' and not asset.get('hasAudio')):
                continue
            first, last = (timing.sample_at(frame, fps)
                           for frame in timeline_transitions.clip_frames(clip, fps))
            if last > first and first < endpoint:
                clips.append((clip, asset, first, last))
        if clips:
            tracks.append((track, clips))
    return tracks


def _admitted_tracks(state, endpoint, last_sample=None):
    if endpoint > MAX_SAMPLES:
        raise AdmissionError('Mastering exceeds the sample capacity of the shared audio workspace. '
                             'Use a shorter timeline or bypass the active mastering effects.')
    through = endpoint
    scope = 'timeline'
    if last_sample is not None and last_sample < endpoint:
        context = LIMITER_CONTEXT_SAMPLES if mastering_settings.get(state['output'], 'limiter') else 0
        through = min(endpoint, last_sample + context)
        scope = 'range'
    tracks = _contributors(state, through)
    events = Counter()
    for _, clips in tracks:
        for _, _, first, last in clips:
            events[first] += 1
            events[last] -= 1
    count = 0
    for sample, change in sorted(events.items()):
        count += change
        if count > MAX_INPUTS:
            raise AdmissionError(f'Mastering needs {count} simultaneous audible clips at '
                                 f'{sample / SAMPLE_RATE:.3f} s. The overlap limit is {MAX_INPUTS}. '
                                 'Reduce the overlap or mute a track.', scope=scope,
                                 throughSample=through, contributors=count, limit=MAX_INPUTS)
    return tracks


def check_admission(state, last_sample=None):
    """Check the edit's resource bound without opening or probing original files."""
    _admitted_tracks(state, bounds(state), last_sample)


def admit(state, *, last_sample=None, cancelled=lambda: False):
    """Preflight source layouts and graph limits without modifying the project."""
    _check_cancelled(cancelled, 'Audio mastering preparation')
    tracks = _admitted_tracks(state, bounds(state), last_sample)
    paths = dict.fromkeys(asset['path'] for _, clips in tracks for _, asset, _, _ in clips)
    for path in paths:
        source_channels(path, cancelled=cancelled)


def _silence(samples, label):
    return (f'anullsrc=r={SAMPLE_RATE}:cl=stereo,atrim=end_sample={samples},'
            f'{FLOAT_STEREO},{SAMPLE_CLOCK}[{label}]')


def _mix(labels, target):
    inputs = ''.join(f'[{label}]' for label in labels)
    return f'{inputs}amix=inputs={len(labels)}:duration=first:normalize=0[{target}]'


def _clip(filters, index, clip, first, last, channels, normalize):
    from render_engine import _atempo

    size = last - first
    source_length = _samples(clip['end']) - _samples(clip['start'])
    speed = clip.get('speed', 1)
    chain = f'[{index}:a:0]aresample={SAMPLE_RATE}:osf=dbl:first_pts=0,atrim=end_sample={source_length}'
    if channels == 1:
        chain += ',pan=stereo|c0=0.7071067811865476*c0|c1=0.7071067811865476*c0'
    chain += f',{FLOAT_STEREO},{SAMPLE_CLOCK}'
    if speed != 1:
        # Give atempo enough zero-valued tail to drain at the authored source out.
        chain += f',apad=pad_len={SAMPLE_RATE},{_atempo(speed)}'
    if normalize:
        chain += f",volume={_db_gain(normalize['gainDb'])}:precision=double"
    chain += audio_edit.filters(clip, mastering_settings.get(clip, 'compressor'))
    chain += f',apad=whole_len={size},atrim=end_sample={size},{SAMPLE_CLOCK}'
    if clip.get('keys', {}).get('volume'):
        gain = animation.expression(clip, 'volume', clip['position'])
        chain += f",asetnsamples=n=256:p=0,volume='{gain}':eval=frame:precision=double"
    elif clip.get('volume', 1) != 1:
        chain += f",volume={clip.get('volume', 1)}:precision=double"
    fade_in = _samples(clip.get('fadeIn', 0))
    fade_out = _samples(clip.get('fadeOut', 0))
    if fade_in:
        chain += f',afade=t=in:ns={fade_in}'
    if fade_out:
        chain += f',afade=t=out:ss={max(0, size-fade_out)}:ns={fade_out}'
    if clip.get('_crossfades'):
        chain += f',asetpts=N+{first}'
        for direction, start, count, curve in clip['_crossfades']:
            chain += f',afade=t={direction}:ss={start}:ns={count}:curve={curve}'
        chain += ',asetpts=N'
    name = f'clip{index}'
    filters.append(f'{chain}[{name}]')
    return name


def _placed_runs(filters, clips, track_index):
    """Concatenate successive nonoverlapping clips; mix overlapping runs in original order."""
    runs = []
    parts = []
    end = 0

    def finish():
        if len(parts) == 1:
            return parts[0]
        label = f'run{track_index}_{len(runs)}'
        inputs = ''.join(f'[{part}]' for part in parts)
        filters.append(f'{inputs}concat=n={len(parts)}:v=0:a=1,{SAMPLE_CLOCK}[{label}]')
        return label

    for name, first, last in clips:
        if parts and first < end:
            runs.append(finish())
            parts = []
            end = 0
        if first > end:
            gap = f'gap{name}'
            filters.append(_silence(first-end, gap))
            parts.append(gap)
        parts.append(name)
        end = last
    if parts:
        runs.append(finish())
    return runs


def _duck_expression(points, offset, *, stereo):
    # Keep a balanced lookup for random access. For long envelopes the current
    # segment's bounds and coefficients survive in FFmpeg's expression registers.
    # Register state only caches a lookup. It never advances an accumulated gain.
    memoize = len(points) >= 32
    segments = []
    sample = f'(n+{offset})' if offset else 'n'

    def segment(first, last, a, b):
        delta = f'{b-a:.12g}'
        size = max(1, last-first)
        if memoize:
            # 0/1 = exclusive end/start, 2/3/4 = start dB, delta and length,
            # 5 = constant gain.
            value = (f'st(0,{last});st(1,{first});st(2,{a});st(3,{delta});'
                     f'st(4,{size});st(5,pow(10,{a}/20))')
        else:
            value = str(a) if a == b else f'({a}+({sample}-{first})*({delta})/{size})'
        segments.append((last, value))

    if points[0][0]:
        segment(0, points[0][0], points[0][1], points[0][1])
    for (first, a), (last, b) in zip(points, points[1:]):
        segment(first, last, a, b)
    segment(points[-1][0], MAX_SAMPLES+1, points[-1][1], points[-1][1])

    def tree(items):
        if len(items) == 1:
            return items[0][1]
        middle = len(items)//2
        return f'if(lt({sample},{items[middle-1][0]}),{tree(items[:middle])},{tree(items[middle:])})'

    lookup = tree(segments)
    multiply = 'val(ch)*' if stereo else ''
    if memoize:
        return (f'if(between({sample},ld(1),ld(0)-1),0,{lookup});'
                f'{multiply}if(eq(ld(3),0),ld(5),pow(10,(ld(2)+({sample}-ld(1))*ld(3)/ld(4))/20))')
    return f'{multiply}pow(10,({lookup})/20)'


def _shared_duck_filters(chain,gain,count,label):
    # Evaluate the authored gain at every absolute programme sample just once.
    # A pure channel map duplicates that double coefficient before multiplying.
    dry,envelope=f'{label}Dry',f'{label}Gain'
    return [f'{chain}[{dry}]',
            f"aevalsrc=exprs='{gain}':s={SAMPLE_RATE}:c=mono,atrim=end_sample={count},"
            f'pan=stereo|c0=c0|c1=c0,{FLOAT_STEREO},{SAMPLE_CLOCK}[{envelope}]',
            f'[{dry}][{envelope}]amultiply[{label}]']


def _shared_duck_available(cancelled):
    binary=shutil.which('ffmpeg')
    if not binary:return False
    with _shared_duck_support_lock:
        if binary in _shared_duck_support:return _shared_duck_support[binary]
    count=16
    # These binary fractions carry information below float32 precision.
    left,right,gain='(n+1)/128+1/1099511627776','-(n+1)/256-1/2199023255552','0.25+n/64+1/34359738368'
    source=f"aevalsrc=exprs='{left}|{right}':s={SAMPLE_RATE}:c=stereo,atrim=end_sample={count},{FLOAT_STEREO},{SAMPLE_CLOCK}"
    graph=';'.join(_shared_duck_filters(source,gain,count,'master'))
    args=[binary,*_ffmpeg()[1:],'-filter_complex',graph,'-map','[master]','-c:a','pcm_f64le','-f','f64le','pipe:1']
    try:
        code,data,_=_capture(args,cancelled,'Audio gain capability check',timeout=5)
    except (OSError,subprocess.TimeoutExpired):return False
    expected=pack('<32d',*(value*(.25+n/64+2**-35) for n in range(count)
                           for value in ((n+1)/128+2**-40,-(n+1)/256-2**-41)))
    supported=code==0 and data==expected
    with _shared_duck_support_lock:_shared_duck_support[binary]=supported
    return supported



def command(state, first_sample, last_sample, target, *, floating=False, pipe=False, graph_path=None,
            timeline_end=None, cancelled=lambda: False, runner=None, premix_cache=None):
    """Render a half-open range after continuous processing, on the 48 kHz edit clock.

    With pipe=True, emit raw stereo PCM to stdout. Otherwise write a WAV. A
    caller-supplied graph_path belongs to the caller's scratch directory.
    Large edits prepare bounded premix partitions in the graph's directory.
    A monitoring session may reuse fully verified double-precision partitions.
    Isolated analysis taps may extend timeline_end to include silent gaps.
    """
    _check_cancelled(cancelled, 'Audio mastering preparation')
    endpoint = bounds(state)
    if timeline_end is not None:
        if type(timeline_end) is not int or timeline_end < endpoint:
            raise ValueError('The analysis timeline cannot truncate original audio')
        endpoint = timeline_end
    if (type(first_sample) is not int or type(last_sample) is not int
            or not 0 <= first_sample < last_sample <= endpoint):
        raise ValueError('Select a valid half-open mastering interval on the original sample timeline')
    if target is None and not pipe:
        raise ValueError('Mastering WAV output requires a destination')
    limiter = mastering_settings.get(state['output'], 'limiter')
    processing_end = last_sample + (LIMITER_CONTEXT_SAMPLES if limiter else 0)
    tracks = _admitted_tracks(state, endpoint, last_sample)
    # A limiter owns the original programme prefix. Without it, each retained
    # clip still starts at its authored source trim, but unrelated earlier clips
    # and empty programme time can be skipped entirely.
    origin = 0 if limiter else first_sample
    tracks = [(track, [item for item in clips if item[3] > origin]) for track, clips in tracks]
    tracks = [(track, clips) for track, clips in tracks if clips]
    layouts = {}
    if sum(len(clips) for _, clips in tracks) <= PARTITION_INPUTS:
        args, filters = _programme(tracks, origin, processing_end, endpoint, layouts, cancelled)
    else:
        if graph_path is None:
            raise ValueError('A temporary graph path is required for a partitioned mastering programme')
        graph = Path(graph_path)
        dense = {i for i, (_, clips) in enumerate(tracks) if len(clips) > PARTITION_INPUTS}
        if dense and sum(1 if i in dense else len(clips) for i, (_, clips) in enumerate(tracks)) <= PARTITION_INPUTS:
            stems = {}
            for i in sorted(dense):
                track, clips = tracks[i]
                end = min(endpoint, processing_end, max(clip[3] for clip in clips))
                stems[i] = _premix([(track, clips)], origin, end, endpoint,
                                   graph.with_name(f'{graph.stem}-track-{i}.ffgraph'), layouts, runner, cancelled,
                                   premix_cache)
            args, filters = _programme(tracks, origin, processing_end, endpoint, layouts, cancelled, stems=stems)
        else:
            raw = _premix(tracks, origin, processing_end, endpoint, graph, layouts, runner, cancelled, premix_cache)
            args = _ffmpeg() + _raw_input(raw)
            filters = [f'[0:a]{SAMPLE_CLOCK}[programme]']
    _finish(filters, limiter, first_sample-origin, last_sample-origin)
    _write_graph(args, filters, graph_path, cancelled)
    args += ['-map', '[master]', '-c:a', 'pcm_f32le' if floating else 'pcm_s16le',
             '-f', ('f32le' if floating else 's16le') if pipe else 'wav', 'pipe:1' if pipe else str(target)]
    _check_command_length(args)
    return args


def _ffmpeg():
    return ['ffmpeg', '-hide_banner', '-nostdin', '-v', 'error', '-xerror',
            '-filter_complex_threads', '1', '-y']


def _raw_input(path):
    return ['-f', 'f64le', '-ar', str(SAMPLE_RATE), '-ch_layout', 'stereo', '-i', str(path)]


def _programme(tracks, origin, processing_end, endpoint, layouts, cancelled, *, stems=None):
    args = _ffmpeg()
    filters = [_silence(processing_end-origin, 'clock')]
    programme = ['clock']
    index = 0
    for track_index, (track, clips) in enumerate(tracks):
        track_label = f'track{track_index}'
        if stems and track_index in stems:
            args += _raw_input(stems[track_index])
            filters.append(f'[{index}:a]{SAMPLE_CLOCK}[{track_label}]')
            index += 1
            programme.append(track_label)
            continue
        normalization = mastering_settings.get(track, 'normalization')
        duck = mastering_settings.get(track, 'duck')
        track_end = min(endpoint, processing_end, max(clip[3] for clip in clips))
        track_clock = f'trackClock{track_index}'
        placed_clips = []
        filters.append(_silence(track_end-origin, track_clock))
        for clip, asset, first, last in clips:
            _check_cancelled(cancelled, 'Audio mastering preparation')
            path = asset['path']
            if path not in layouts:
                layouts[path] = source_channels(path, cancelled=cancelled)
            channels = layouts[path]
            source_start = _samples(clip['start'])
            # Keep each input seek fixed at its authored source trim for every range.
            if source_start:
                args += ['-ss', f'{source_start/SAMPLE_RATE:.9f}']
            args += ['-threads', '1', '-vn', '-sn', '-dn', *audio_edit.wave_format(asset['path']), '-i', str(asset['path'])]
            clip_gain = None if normalization else mastering_settings.get(clip, 'normalization')
            label = _clip(filters, index, clip, first, last, channels, clip_gain)
            if first < origin:
                # Trim after all clip DSP. In particular atempo, compression
                # and frame-evaluated automation still run from the source in.
                local = f'local{index}'
                filters.append(f'[{label}]atrim=start_sample={origin-first},{SAMPLE_CLOCK}[{local}]')
                label = local
            placed_clips.append((label, max(0, first-origin), last-origin))
            index += 1
        track_mix = f'trackMix{track_index}'
        filters.append(_mix([track_clock, *_placed_runs(filters, placed_clips, track_index)], track_mix))
        track_gain = track.get('volume', 1)
        if normalization:
            track_gain *= float(_db_gain(normalization['gainDb']))
        chain = f'[{track_mix}]volume={track_gain:.12g}:precision=double'
        if duck:
            points = duck['points']
            relevant = bisect_right(points, track_end, key=lambda point: point[0])
            shared=_shared_duck_available(cancelled)
            gain=_duck_expression(points[:relevant+1],origin,stereo=not shared)
            if shared:
                filters.extend(_shared_duck_filters(chain,gain,track_end-origin,track_label))
            else:
                filters.append(f"{chain},aeval=exprs='{gain}':channel_layout=same[{track_label}]")
        else:
            filters.append(f'{chain}[{track_label}]')
        programme.append(track_label)
    if len(programme) > 1:
        filters.append(_mix(programme, 'programme'))
    else:
        filters.append('[clock]anull[programme]')
    return args, filters


def _finish(filters, limiter, first_sample, last_sample):
    chain = '[programme]'
    if limiter:
        limit = _db_gain(limiter['ceilingDbtp'] - DELIVERY_MARGIN_DB)
        chain += (f'aresample=192000:filter_size=64,alimiter=limit={limit}:'
                  f'attack={LIMITER_ATTACK_MS}:release={LIMITER_RELEASE_MS}:level=0:latency=1,'
                  f'aresample={SAMPLE_RATE}:filter_size=64,')
    filters.append(f'{chain}atrim=start_sample={first_sample}:end_sample={last_sample},'
                   f'{SAMPLE_CLOCK}[master]')


def _write_graph(args, filters, graph_path, cancelled):
    _check_cancelled(cancelled, 'Audio mastering preparation')
    script = ';\n'.join(filters)
    if graph_path is None:
        args += ['-filter_complex', script]
    else:
        try:
            Path(graph_path).write_text(script + '\n', encoding='utf-8')
        except OSError as error:
            raise AdmissionError('Mastering could not write its temporary audio graph. '
                                 'Check available workspace space and write access.') from error
        args += ['-/filter_complex', str(graph_path)]


def _check_command_length(args):
    if os.name == 'nt' and len(subprocess.list2cmdline(args).encode('utf-16-le')) // 2 >= 32767:
        raise AdmissionError('Mastering exceeds the Windows command length. Reduce simultaneous audio clips, '
                             'relink originals to a shorter folder path, or bypass the active mastering effects.')


def _partitions(tracks, first, last):
    """Sweep clip edges into half-open windows and preserve authored summation order."""
    starts, ends = {}, {}
    for row, (_, clips) in enumerate(tracks):
        for column, (_, _, a, b) in enumerate(clips):
            if a >= last or b <= first:
                continue
            starts.setdefault(max(a, first), set()).add((row, column))
            ends.setdefault(b, set()).add((row, column))
    active, wanted = set(), set()
    begin = first
    for sample in sorted(starts.keys() | ends.keys() | {last}):
        if sample > last:
            break
        active.difference_update(ends.get(sample, ()))
        entering = starts.get(sample, set())
        if sample == last or (entering and len(wanted | entering) > max(PARTITION_INPUTS, len(active | entering))):
            ordered = {}
            for row, column in sorted(wanted):
                ordered.setdefault(row, []).append(tracks[row][1][column])
            yield begin, sample, [(tracks[row][0], clips) for row, clips in ordered.items()]
            begin, wanted = sample, active.copy()
        active.update(entering)
        wanted.update(entering)


def _copy_partition(source,output,cancelled):
    while block := source.read(1024*1024):
        _check_cancelled(cancelled, 'Audio mastering preparation')
        output.write(block)


def _premix(tracks, first, last, endpoint, graph, layouts, runner, cancelled, cache):
    raw = graph.with_name(graph.stem+'-premix.f64')
    part = graph.with_name(graph.stem+'-part.f64')
    needed = (last-first)*FLOAT_FRAME_BYTES
    required=needed*2+32*1024**2
    if shutil.disk_usage(graph.parent).free<required:
        if cache:cache.clear()
        if shutil.disk_usage(graph.parent).free<required:
            raise AdmissionError('The temporary audio drive has insufficient space for this mastering programme.')
    identities={}
    if cache:
        from programme_dependencies import audio_source_identity
        for path in dict.fromkeys(asset['path'] for _, clips in tracks for _, asset, _, _ in clips):
            _check_cancelled(cancelled, 'Audio mastering preparation')
            identities[path]=audio_source_identity(path,cancelled=cancelled)
    try:
        with raw.open('wb') as output:
            for begin, end, selected in _partitions(tracks, first, last):
                _check_cancelled(cancelled, 'Audio mastering preparation')
                args, filters = _programme(selected, begin, end, endpoint, layouts, cancelled)
                size=(end-begin)*FLOAT_FRAME_BYTES
                if cache:
                    paths=sorted({asset['path'] for _, clips in selected for _, asset, _, _ in clips})
                    key=sha256(json.dumps([VERSION,begin,end,args,filters,[identities[path] for path in paths]],
                                          separators=(',',':'),allow_nan=False).encode()).hexdigest()
                    if any(audio_source_identity(path,cancelled=cancelled)!=identities[path] for path in paths):
                        raise AdmissionError('An original changed during audio preparation. Retry monitoring.')
                    if cache.copy(key,size,output,cancelled):
                        if any(audio_source_identity(path,cancelled=cancelled)!=identities[path] for path in paths):
                            raise AdmissionError('An original changed during audio preparation. Retry monitoring.')
                        continue
                _write_graph(args, filters, graph, cancelled)
                args += ['-map', '[programme]', '-c:a', 'pcm_f64le', '-f', 'f64le', str(part)]
                _check_command_length(args)
                if runner is None:
                    code, _, errors = _capture(args, cancelled, 'Audio mastering partition')
                    if code:
                        raise RuntimeError(errors.decode('utf-8', 'replace')[-1600:])
                else:
                    runner(args, str(graph.parent))
                if part.stat().st_size!=size:
                    raise ValueError('A mastering partition did not reach its original sample endpoint')
                if cache and any(audio_source_identity(path,cancelled=cancelled)!=identities[path] for path in paths):
                    raise AdmissionError('An original changed during audio preparation. Retry monitoring.')
                with part.open('rb') as source:_copy_partition(source,output,cancelled)
                if cache:cache.retain(key,part,size,cancelled)
                part.unlink(missing_ok=True)
    except BaseException:
        raw.unlink(missing_ok=True)
        raise
    finally:
        part.unlink(missing_ok=True)
    return raw


def measure_command(path, *, first_sample=None, last_sample=None, gain_db=None):
    """Measure decoded primary audio; preserve the real duration for integrated LUFS."""
    effects = []
    if first_sample is not None or last_sample is not None:
        if type(first_sample) is not int or type(last_sample) is not int or not 0 <= first_sample < last_sample:
            raise ValueError('Select a valid 48 kHz PCM interval for measurement')
        effects.append(f'atrim=start_sample={first_sample}:end_sample={last_sample}')
    if gain_db is not None:
        if not math.isfinite(gain_db):
            raise ValueError('Measurement gain must be finite')
        effects.append(f'volume={_db_gain(gain_db)}:precision=double')
    effects.append('asetpts=N/SR/TB')
    # A separate branch feeds the peak meter enough zero tail for its resampler.
    graph = (f"[0:a:0]{','.join(effects)},asplit[loud][peak];"
             "[loud]ebur128@loudness=framelog=verbose[measure];"
             "[peak]apad=pad_len=64,ebur128@peaks=peak=sample+true:framelog=verbose,anullsink")
    return ['ffmpeg', '-hide_banner', '-nostdin', '-nostats', '-v', 'info', '-xerror',
            '-threads', '1', '-vn', '-sn', '-dn', *audio_edit.wave_format(path), '-i', str(path), '-filter_complex_threads', '1',
            '-filter_complex', graph, '-map', '[measure]', '-stats_period', '10', '-progress', 'pipe:1',
            '-f', 'null', '-']


def parse_measurement(stderr):
    if isinstance(stderr, bytes):
        stderr = stderr.decode('utf-8', 'replace')
    loudness = re.findall(r'\[ebur128@loudness @ [^\]]+\] Summary:(.*?)(?=\[|\Z)', stderr, re.S)
    peaks = re.findall(r'\[ebur128@peaks @ [^\]]+\] Summary:(.*?)(?=\[|\Z)', stderr, re.S)
    if len(loudness) != 1 or len(peaks) != 1:
        raise ValueError('The independent loudness meter did not report complete results')

    def metric(summary, label, unit, silent=False):
        match = re.search(rf'{label}\s*:\s*(-inf|[+-]?\d+(?:\.\d+)?)\s+{unit}\b', summary)
        if match and match[1] == '-inf' and silent:
            return None
        if not match or not math.isfinite(float(match[1])):
            raise ValueError('The independent loudness meter reported an invalid measurement')
        return float(match[1])

    return {'lufs': metric(loudness[0], 'I', 'LUFS'), 'lra': metric(loudness[0], 'LRA', 'LU'),
            'samplePeakDbfs': metric(peaks[0], r'Sample peak:\s+Peak', 'dBFS', silent=True),
            'truePeakDbtp': metric(peaks[0], r'True peak:\s+Peak', 'dBFS', silent=True)}


def verify_peak(path, ceiling_dbtp, *, cancelled=lambda: False):
    """Fail closed before publication if independently decoded peaks exceed the ceiling."""
    if not math.isfinite(ceiling_dbtp):
        raise ValueError('True-peak ceiling must be finite')
    _check_cancelled(cancelled, 'Audio peak verification')
    source_channels(path, cancelled=cancelled)
    code, stdout, stderr = _capture(measure_command(path), cancelled, 'Audio peak verification')
    clocks = re.findall(rb'^out_time_us=(\d+)\r?$', stdout, re.M)
    if code or b'progress=end' not in stdout or not clocks or int(clocks[-1]) <= 0:
        raise ValueError('The independent true-peak meter could not read the delivery audio')
    result = parse_measurement(stderr)
    peak = result['truePeakDbtp']
    sample_peak = result['samplePeakDbfs']
    if (peak is None) != (sample_peak is None):
        raise ValueError('The independent meter could not verify the true peak')
    if peak is not None and max(peak, sample_peak) > ceiling_dbtp + METER_TOLERANCE_DB:
        raise ValueError(f'Independent measurement reached {max(peak, sample_peak):.1f} dBTP '
                         f'with a {ceiling_dbtp:g} dBTP ceiling')
    return result

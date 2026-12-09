"""Render canonical managed PCM on the original edit clock, independently of video."""
from hashlib import sha256
import json
from pathlib import Path
import wave

from hdr10plus_bitstream import packet_records
from native_project_plan import run_capture
import render_engine
import sequences
import timing


SAMPLE_RATE = 48000
CHANNELS = 2
SAMPLE_WIDTH = 2
BLOCK_SAMPLES = 65536


def checked_wave(source, count=None):
    if ((source.getframerate(), source.getnchannels(), source.getsampwidth()) !=
            (SAMPLE_RATE, CHANNELS, SAMPLE_WIDTH) or
            (count is not None and source.getnframes() != count)):
        raise ValueError("PCM layout or endpoint differs from the original timeline")


def samples(source, first, last):
    source.setpos(first)
    remaining = last - first
    while remaining:
        count = min(remaining, BLOCK_SAMPLES)
        block = source.readframes(count)
        if len(block) != count * CHANNELS * SAMPLE_WIDTH:
            raise ValueError("The original-timeline PCM is incomplete")
        remaining -= count
        yield block


def render_pcm(state, first, last, target, work, runner, cancelled):
    """Slice after mixing each original scene, preserving the input/filter history."""
    flat = sequences.playback(state)
    rate = timing.rate(flat['output']['fps'])
    scenes = render_engine.frame_spans(flat, rate, authored_text_cuts=False)
    if not scenes or not scenes[0][0] <= first < last <= scenes[-1][1]:
        raise ValueError("Select a valid interval on the original audio timeline")
    if target.exists():
        raise FileExistsError(target)

    digest = sha256()
    audio_first, audio_last = timing.sample_at(first, rate), timing.sample_at(last, rate)
    from mastering_settings import active
    if active(state):
        import mastering_dsp
        runner(mastering_dsp.command(state,audio_first,audio_last,target,graph_path=work/'programme.ffgraph',
                                     runner=runner,cancelled=cancelled),work)
        count=audio_last-audio_first
        with wave.open(str(target),'rb') as source:
            checked_wave(source,count)
            for block in samples(source,0,count):
                if cancelled():
                    raise RuntimeError("Original-timeline audio verification cancelled")
                digest.update(block)
        return {'original_sample_range':[audio_first,audio_last], 'samples_per_channel':count,
                'pcm_sha256':digest.hexdigest()}
    position = audio_first
    with wave.open(str(target), 'wb') as output:
        output.setparams((CHANNELS, SAMPLE_WIDTH, SAMPLE_RATE, audio_last - audio_first, 'NONE', 'not compressed'))
        for start, end in scenes:
            if cancelled():
                raise RuntimeError("Original-timeline audio rendering cancelled")
            if start >= last:
                break
            if end <= first:
                continue
            scene_start, scene_end = timing.sample_at(start, rate), timing.sample_at(end, rate)
            keep_first, keep_last = max(audio_first, scene_start), min(audio_last, scene_end)
            if keep_first != position:
                raise ValueError("Original audio scenes do not exactly tile the sample timeline")
            pcm = work / f'original-audio-{start}.wav'
            try:
                runner(render_engine.segment_command(flat, float(start/rate), float(end/rate), pcm,
                                                     work, 'final', 'audio'), work)
                with wave.open(str(pcm), 'rb') as source:
                    checked_wave(source, scene_end-scene_start)
                    for block in samples(source, keep_first-scene_start, keep_last-scene_start):
                        if cancelled():
                            raise RuntimeError("Original-timeline audio rendering cancelled")
                        output.writeframesraw(block)
                        digest.update(block)
                position = keep_last
            finally:
                pcm.unlink(missing_ok=True)
    if position != audio_last:
        raise ValueError("Original audio does not reach the requested sample endpoint")
    return {'original_sample_range': [audio_first, audio_last],
            'samples_per_channel': audio_last - audio_first, 'pcm_sha256': digest.hexdigest()}


def encode_aac(pcm, target, runner, work):
    runner(['ffmpeg', '-v', 'error', '-nostdin', '-n', '-f', 'wav', '-i', pcm, '-map', '0:a:0',
            '-c:a', 'aac', '-b:a', '192k', '-movie_timescale', '120000', '-movflags', '+faststart', target], work)


def verify_aac(path, audio, count, decoded, runner, cancelled):
    """Check the AAC edit list, priming, packet timestamps and presented PCM."""
    expected = ('aac', '1/48000', 0, count, '48000', 2, 'stereo')
    actual = (audio.get('codec_name'), audio.get('time_base'), int(audio['start_pts']),
              int(audio['duration_ts']), audio.get('sample_rate'), audio.get('channels'), audio.get('channel_layout'))
    if actual != expected:
        raise ValueError("AAC declarations or sample endpoint differ from the original timeline")
    probe, _ = run_capture(['ffprobe', '-v', 'error', '-select_streams', 'a:0', '-read_intervals', '%+#1',
                            '-show_packets', '-of', 'json', path], cancelled=cancelled)
    packet, = json.loads(probe)['packets']
    if not any(row.get('side_data_type') == 'Skip Samples' and row.get('skip_samples') == 1024 and
               not row.get('discard_padding') for row in packet.get('side_data_list', ())):
        raise ValueError("AAC priming does not have the expected MP4 edit-list skip")
    position = -1024
    packet_digest = sha256()
    with packet_records(Path(path), 'a:0', hashes=True) as packets:
        for packet in packets:
            if cancelled():
                raise RuntimeError("Original-timeline audio verification cancelled")
            duration = int(packet[b'duration'])
            if (int(packet[b'pts']) != position or int(packet[b'dts']) != position or
                    not 0 < duration == min(1024, count-position)):
                raise ValueError("AAC packets do not exactly tile the sample clock")
            position += duration
            packet_digest.update(packet[b'data_hash'])
    if position != count:
        raise ValueError("AAC packets do not reach the original sample endpoint")
    runner(['ffmpeg', '-v', 'error', '-nostdin', '-n', '-xerror', '-threads', '2', '-i', path,
            '-map', '0:a:0', '-c:a', 'pcm_s16le', decoded], decoded.parent)
    digest = sha256()
    with wave.open(str(decoded), 'rb') as source:
        checked_wave(source)
        available = source.getnframes()
        if not count <= available < count + 1024:
            raise ValueError("Decoded AAC does not cover the declared PCM endpoint")
        for block in samples(source, 0, count):
            if cancelled():
                raise RuntimeError("Original-timeline audio verification cancelled")
            digest.update(block)
    return {'audio_endpoint_samples': count, 'aac_priming_samples': 1024,
            'decoded_including_aac_tail_samples': available, 'decoded_pcm_sha256': digest.hexdigest(),
            'aac_packet_sha256': packet_digest.hexdigest()}

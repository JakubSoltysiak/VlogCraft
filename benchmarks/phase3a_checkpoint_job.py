"""Drive the editor's restartable export API from an isolated local profile."""
import argparse
import json
import os
from pathlib import Path
import sys
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def request(port, route, payload=None):
    endpoint = f'http://127.0.0.1:{port}/api/{route}'
    message = Request(endpoint, None if payload is None else json.dumps(payload).encode(),
                      {'Content-Type': 'application/json'})
    try:
        with urlopen(message, timeout=30) as reply:
            return json.load(reply)
    except HTTPError as error:
        raise ValueError(json.load(error)['error']) from error


def serve(args):
    require_file = args.project.resolve(strict=True)
    os.environ.update(VLOGCRAFT_WORK=str(args.profile.resolve()), VLOGCRAFT_PROJECT=str(require_file))
    import server
    server.NATIVE_PROJECT_RUNTIME = args.runtime.resolve(strict=True) if args.runtime else None
    sys.argv[1:] = ['--port', str(args.port), '--no-browser']
    server.main()


def verify_picture_metadata(output, video, count):
    """Recompute picture statistics in display order, using the final delivery."""
    from fractions import Fraction

    import checkpoint_export as export
    from hdr10plus_authoring import decoded_frames, payload
    from hdr10plus_bitstream import length_size, packet_records, parse_payload, sample_metadata
    from hdr10plus_master import picture_number

    base = Fraction(video['time_base'])
    locations = [None]*count
    with packet_records(output, 'v:0') as packets:
        for packet in packets:
            frame = picture_number(packet, base, export.RATE, count)
            export.require(locations[frame] is None, 'Duplicate HDR10+ picture timestamp')
            locations[frame] = (int(packet[b'pos']), int(packet[b'size']))
    export.require(all(locations), 'Incomplete HDR10+ picture timestamps')
    width = length_size(video)
    with (output.open('rb') as bitstream,
          decoded_frames(output, video['width'], video['height'], lambda: False) as pictures):
        for index, (picture, (position, size)) in enumerate(zip(pictures, locations, strict=True)):
            expected = parse_payload(payload(picture))
            actual = sample_metadata(bitstream, position, size, width)
            export.require(actual == expected, f'HDR10+ statistics differ from decoded display picture {index}')


def verify_reference_audio(path, expected_full, excerpt, actual_aac, work, runner, cancelled):
    from hashlib import sha256
    import wave

    from hdr10plus_export import probe_streams
    from original_timeline_audio import checked_wave, encode_aac, samples, verify_aac

    selected_pcm = work/'archived-excerpt.wav'
    with wave.open(str(path), 'rb') as source:
        checked_wave(source)
        full = sha256()
        for block in samples(source, 0, source.getnframes()):
            full.update(block)
        if full.hexdigest() != expected_full:
            raise ValueError('The independently qualified original PCM digest differs')
        selected = sha256()
        with wave.open(str(selected_pcm), 'wb') as destination:
            destination.setparams(source.getparams())
            for block in samples(source, *excerpt['original_sample_range']):
                destination.writeframesraw(block)
                selected.update(block)
    if selected.hexdigest() != excerpt['pcm_sha256']:
        raise ValueError('The published PCM proof differs from the original sample range')
    encoded = work/'archived-excerpt.m4a'
    encode_aac(selected_pcm, encoded, runner, work)
    stream, = probe_streams(encoded)['streams']
    reference = verify_aac(encoded, stream, excerpt['samples_per_channel'], work/'reference-decoded.wav',
                           runner, cancelled)
    if reference != actual_aac:
        raise ValueError('The delivered AAC differs from the independently encoded original audio')


def verify(profile, output, original_pcm=None, original_pcm_sha256=None):
    import checkpoint_export as export

    output = output.resolve(strict=True)
    if original_pcm is not None:
        original_pcm = original_pcm.resolve(strict=True)
    sources = (output, original_pcm) if original_pcm is not None else (output,)
    with export.locked_dependencies(sources):
        return verify_locked(profile, output, original_pcm, original_pcm_sha256)


def verify_locked(profile, output, original_pcm, original_pcm_sha256):
    import tempfile
    from hashlib import sha256

    import checkpoint_export as export
    import hdr10plus_export
    from hdr10plus_bitstream import codec_configuration

    cancel = lambda: False
    receipt_key = export.identity(str(output))
    digest = export.hash_file(output, cancel)
    checkpoint_root = export.store_root(profile)
    receipt = export.read_record(checkpoint_root/'outputs'/f'{receipt_key}-{digest}.json')
    export.require(isinstance(receipt, dict) and receipt.get('output_sha256') == digest,
                   'The delivered bytes do not match a verified checkpoint export')
    first, last = receipt['identity']['range']
    keys = receipt['identity']['slot_keys']
    count = receipt['verified_pictures']
    export.require(receipt['identity']['policy'] == export.POLICY and 0 <= first < last and
                   last-first == count == receipt['hdr10plus_pictures'] == receipt['continuous_decode_pictures'],
                   'The delivery receipt has incomplete picture verification')
    checks = []
    position = first
    for key, row in zip(keys, receipt['checkpoints'], strict=True):
        export.require(isinstance(key, str) and export.HEX.fullmatch(key) and key == row['receipt_key'],
                       'The delivery refers to a different checkpoint recipe')
        directory = checkpoint_root/'slots'/key
        proof = export.read_record(directory/'receipt.json')
        export.require(isinstance(proof, dict), 'An original picture proof is missing')
        recipe = proof['recipe']
        slot = export.Slot(*recipe['scene'], *recipe['range'])
        export.require(slot.first == position and position < slot.last <= last and
                       [slot.first,slot.last] == row['range'] and export.identity(recipe) == key and
                       recipe.get('x265_pool', 2) == receipt['identity'].get('x265_pool', 2) and
                       export.valid_proof(proof, recipe, slot) and proof['attempts'][-1]['sha256'] == row['sha256'],
                       'An original picture proof is incomplete')
        checks.append(proof['attempts'][-1])
        position = slot.last
    export.require(position == last, 'The checkpoint proofs do not cover the original picture range')
    video, audio = hdr10plus_export.media(output)
    export.check_video(video, recipe['output'], count)
    codec = sha256(codec_configuration(video)).hexdigest()
    export.require(all(check['codec_sha256'] == codec for check in checks),
                   'The final HEVC configuration differs from its isolated checkpoints')
    export.packet_timeline(output, video, count, cancel, hdr10plus=True)
    verify_picture_metadata(output, video, count)
    pcm = receipt['original_pcm']
    samples = (export.timing.sample_at(first, export.RATE), export.timing.sample_at(last, export.RATE))
    export.require(pcm['original_sample_range'] == list(samples) and
                   pcm['samples_per_channel'] == receipt['aac']['audio_endpoint_samples'] == samples[1]-samples[0],
                   'The original PCM and final AAC ranges disagree')
    with tempfile.TemporaryDirectory(prefix='vlogcraft-export-verify-') as scratch:
        work = Path(scratch)
        decoded = export.frame_hashes(output, count, work, cancel)
        if decoded != [digest for proof in checks for digest in proof['decoded_sha256']]:
            raise ValueError('A continuous final picture differs from its isolated checkpoint')
        def runner(command, cwd):
            return export.run(command, cwd, cancel)
        actual = export.verify_aac(output, audio, receipt['aac']['audio_endpoint_samples'], work/'decoded.wav',
                                   runner, cancel)
        if actual != receipt['aac']:
            raise ValueError('The final AAC differs from the original timing proof')
        if original_pcm is not None:
            verify_reference_audio(original_pcm, original_pcm_sha256, pcm, actual, work, runner, cancel)
    if os.name != 'nt':
        export.require(export.hash_file(output, cancel) == digest, 'The delivered file changed during verification')
    return {'state': 'verified', 'sha256': digest, 'picture_range': receipt['identity']['range'],
            'hdr10plus_metadata_matches_decoded': count, 'compared_archived_original_pcm': original_pcm is not None,
            'compared_independent_aac': original_pcm is not None,
            **export.summarize(receipt)}


def plan(project, grid):
    """Resolve the same picture slots and required media without starting a job."""
    import checkpoint_export as export
    import server
    state = server.validate_document(json.loads(project.read_bytes()))
    state, _, slots, _, _, _, sources = export.plan_inputs(state, grid=grid)
    count = slots[-1].last
    full_raster = state['output']['width'] * state['output']['height'] * 3
    return {'state': 'planned', 'pictures': count, 'pcm_samples_per_channel': count * 800,
            'referenced_files': len(sources), 'grid': grid, 'slots': len(slots),
            'largest_canonical_raster_bytes': max(slot.count for slot in slots) * full_raster}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=48216)
    actions = parser.add_subparsers(dest='action', required=True)
    planning = actions.add_parser('plan', help='Resolve full-project inputs and original slot boundaries')
    planning.add_argument('project', type=Path)
    planning.add_argument('--grid', choices=(120,600), default=120, type=int)
    boot = actions.add_parser('serve')
    boot.add_argument('project', type=Path)
    boot.add_argument('profile', type=Path)
    boot.add_argument('--runtime', type=Path)
    start = actions.add_parser('start')
    start.add_argument('output', type=Path)
    start.add_argument('--frames', type=int, nargs=2)
    start.add_argument('--grid', choices=(120,600), default=120, type=int)
    start.add_argument('--prepared-camera', action='store_true')
    start.add_argument('--x265-pool', choices=(2, 8), default=2, type=int,
                       help='Use 8 x265 wavefront workers for all checkpoints in this qualification job')
    start.add_argument('--raster-overlap', action='store_true',
                       help='Request overlapping camera encoding and independent rasterization')
    start.add_argument('--overwrite', action='store_true')
    resume = actions.add_parser('resume')
    resume.add_argument('job_id')
    resume.add_argument('--overwrite', action='store_true')
    actions.add_parser('status')
    actions.add_parser('cancel')
    watch = actions.add_parser('watch')
    watch.add_argument('--until-stage')
    audit = actions.add_parser('verify')
    audit.add_argument('profile', type=Path)
    audit.add_argument('output', type=Path)
    audit.add_argument('--original-pcm', type=Path)
    audit.add_argument('--original-pcm-sha256')
    args = parser.parse_args()
    if args.action == 'serve':
        return serve(args)
    if args.action == 'plan':
        result = plan(args.project, args.grid)
    elif args.action == 'verify':
        if bool(args.original_pcm) != bool(args.original_pcm_sha256):
            parser.error('Supply the original PCM archive and its PCM payload SHA-256 together')
        result = verify(args.profile, args.output, args.original_pcm, args.original_pcm_sha256)
    elif args.action == 'start':
        payload = {'delivery': 'hdr10plus-master', 'checkpointExport': True,
                   'path': str(args.output.resolve()), 'checkpointGrid': args.grid, 'overwrite': args.overwrite}
        if args.prepared_camera:
            payload['checkpointCamera'] = 'prepared'
        if args.x265_pool != 2:
            payload['checkpointX265Pool'] = args.x265_pool
        if args.raster_overlap:
            payload['checkpointRasterOverlap'] = True
        if args.frames is not None:
            payload['frameRange'] = args.frames
        result = request(args.port, 'export', payload)
    elif args.action == 'resume':
        result = request(args.port, 'export/resume', {'jobId': args.job_id, 'overwrite': args.overwrite})
    elif args.action == 'cancel':
        result = request(args.port, 'job/cancel', {'job': 'export'})
    else:
        while True:
            result = request(args.port, 'jobs')['export']
            if (args.action == 'status' or result['status'] != 'rendering' or
                    result.get('stage') == args.until_stage):
                break
            time.sleep(.25)
    print(json.dumps(result, indent=2, ensure_ascii=True))


if __name__ == '__main__':
    main()

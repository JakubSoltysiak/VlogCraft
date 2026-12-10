"""Compare pre-encode samples and timestamps on two checkouts of a managed UHD60 project.

The output directory is private. It contains hashes derived from the source pictures
and generated FFmpeg graphs that can identify local media. Only summary.json is
intended for publication. Launch each checkout in its own interpreter.
"""
import argparse
from fractions import Fraction
import json
from pathlib import Path
import subprocess
import sys


RANGES = ((0, 6, 'final'), (49, 7, 'final'), (341, 13, 'final'),
          (0, 6, 'preview'), (2, 1, 'frame'))


def capture(repo, document, dest):
    sys.path.insert(0, str(repo))
    import hdr_render
    import preview_dependencies
    import timing

    state = timing.decode(json.loads(document.read_bytes()))
    rate = timing.rate(state['output']['fps'])
    if rate != Fraction(60):
        raise ValueError('This comparison requires the declared 60 fps fixture')
    records = []
    for first, count, quality in RANGES:
        folder = dest / f'{quality}-{first}'
        folder.mkdir(parents=True, exist_ok=False)
        snap = (state if quality == 'final' else
                preview_dependencies.project(state, first, first + count, 640)[1])
        cmd = hdr_render.command(snap, first / rate, (first + count) / rate,
                                 folder / 'output.mp4', folder, quality)
        raw = subprocess.check_output(cmd[:cmd.index('-map') + 2] + [
            '-an', '-frames:v', str(count), '-fps_mode', 'passthrough',
            '-enc_time_base', 'filter', '-threads', '1', '-c:v', 'rawvideo',
            '-f', 'framehash', '-hash', 'sha256', '-'], cwd=folder, timeout=180)
        # Compare the timebase header as well as all per-frame timestamps and hashes.
        rows = [line.strip() for line in raw.decode('ascii').splitlines()
                if line.startswith('#tb ') or (line and not line.startswith('#'))]
        if len(rows) != count + 1 or not rows[0].startswith('#tb '):
            raise ValueError(f'Incomplete {quality} at {first}')
        records.append(dict(first=first, count=count, quality=quality, rows=rows,
                            whole_frames=any('colorLane' in str(a) for a in cmd)))
    (dest / 'frames.private.json').write_text(json.dumps(records), encoding='utf8')


def compare(control, candidate, document, dest):
    dest.mkdir(parents=True, exist_ok=False)
    for name, repo in [('control', control), ('candidate', candidate)]:
        subprocess.run([sys.executable, __file__, 'capture', repo, document, dest / name],
                       check=True)
    old, new = (json.loads((dest / arm / 'frames.private.json').read_bytes())
                for arm in ('control', 'candidate'))
    rows = []
    for a, b in zip(old, new, strict=True):
        assert (a['first'], a['count'], a['quality']) == (b['first'], b['count'], b['quality'])
        rows.append(dict(first=b['first'], count=b['count'], quality=b['quality'],
                         whole_frames=b['whole_frames'], identical=a['rows'] == b['rows']))
    (dest / 'summary.json').write_text(json.dumps(rows, indent=2), encoding='utf8')
    if not all(row['identical'] for row in rows):
        raise SystemExit('Retained differences against the independently loaded control')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest='operation', required=True)
    for mode, keys in [('capture', ('repo', 'document', 'dest')),
                       ('compare', ('control', 'candidate', 'document', 'dest'))]:
        sub = modes.add_parser(mode)
        for key in keys:
            sub.add_argument(key, type=Path)
    args = vars(parser.parse_args())
    operation = args.pop('operation')
    handler = capture if operation == 'capture' else compare
    handler(**{k: p.resolve() for k, p in args.items()})

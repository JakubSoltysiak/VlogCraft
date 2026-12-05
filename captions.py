"""Flat, plain-text subtitle interchange on the project frame clock."""
from fractions import Fraction
from html import escape, unescape
from pathlib import Path, PureWindowsPath
import re

import project_store
import timing

MAX_TEXT = 4096
MAX_BYTES = 8 * 1024 * 1024
MAX_CUES = 10000
TAG = re.compile(r'</?[a-zA-Z][^<>]*>|<\d[^<>]*>')
ENTITY = re.compile(r'&(?:amp|lt|gt|nbsp|lrm|rlm);')


def text_value(text, cue=False):
    if not isinstance(text, str) or len(text) > MAX_TEXT:
        raise ValueError(f'Text must contain at most {MAX_TEXT} characters')
    if any((ord(c) < 32 and c not in '\n\t') or 0xd800 <= ord(c) <= 0xdfff for c in text):
        raise ValueError('Text contains an unsupported control character')
    if cue and any(not line.strip() for line in text.split('\n')):
        raise ValueError('Use nonempty caption lines; blank lines separate subtitle cues')
    return text


def style(data, *, clip=False):
    from hdr_layers import TITLE_FONTS
    if not isinstance(data, dict):
        raise ValueError('Invalid caption style')
    defaults = dict(titleFont='segoe', fontScale=.048, color='white', titleAlign='center', captionBackground=True)
    if not clip and data.keys() - defaults.keys():
        raise ValueError('Unknown caption style setting')
    values = {k: data.get(k, v) for k, v in defaults.items()}
    if (values['titleFont'] not in TITLE_FONTS or values['titleAlign'] not in ('center','lower')
            or values['color'] not in ('white','yellow','cyan','black','#ffffff','#f5ce8a','#a6ffdf')
            or type(values['captionBackground']) is not bool or type(values['fontScale']) not in (int,float)
            or not .01 <= values['fontScale'] <= .15):
        raise ValueError('Unsupported text style; choose an available font, size, placement and color')
    return values


def milliseconds(stamp, fmt):
    pattern = (r'(\d{2,}):([0-5]\d):([0-5]\d),(\d{3})' if fmt == 'srt'
               else r'(?:(\d{2,}):)?([0-5]\d):([0-5]\d)\.(\d{3})')
    match = re.fullmatch(pattern, stamp, flags=re.ASCII)
    if not match:
        raise ValueError('Expected '+('HH:MM:SS,mmm' if fmt == 'srt' else '[HH:]MM:SS.mmm'))
    h, m, s, ms = (int(value or 0) for value in match.groups())
    return ((h * 60 + m) * 60 + s) * 1000 + ms


def ordered(rows):
    if len(rows) > MAX_CUES:
        raise ValueError(f'A caption lane supports at most {MAX_CUES} cues')
    result = sorted(rows, key=lambda row: row['first'])
    for a, b in zip(result, result[1:]):
        if a['last'] > b['first']:
            raise ValueError(f"Overlapping cues at frame {b['first']} are outside this single caption lane")
    return result


def parse(data, fmt, fps):
    if fmt not in ('srt', 'vtt'):
        raise ValueError('Choose an SRT or WebVTT subtitle file')
    if len(data) > MAX_BYTES:
        raise ValueError('Subtitle file exceeds the 8 MiB text limit')
    try:
        lines = data.decode('utf-8-sig').replace('\r\n', '\n').replace('\r', '\n').split('\n')
    except UnicodeDecodeError as exc:
        raise ValueError(f'Subtitles must be UTF-8 (invalid byte at offset {exc.start})') from exc
    pos = 0
    if fmt == 'vtt':
        if lines[0] != 'WEBVTT' or (len(lines) > 1 and lines[1].strip()):
            raise ValueError('Line 1: use a plain WEBVTT header followed by a blank line')
        pos = 1
    cues = []
    rate = timing.rate(fps)
    while pos < len(lines):
        if not lines[pos].strip():
            pos += 1
            continue
        start = pos
        while pos < len(lines) and lines[pos].strip():
            pos += 1
        block = lines[start:pos]
        try:
            if fmt == 'vtt' and re.match(r'^(?:NOTE|REGION|STYLE)(?:\s|$)', block[0]):
                raise ValueError('WebVTT comments, styling and regions are outside the plain-text subset')
            if '-->' not in block[0]:
                block = block[1:]
            if not block or len(block) < 2:
                raise ValueError('Expected timing followed by caption text')
            stamps = re.fullmatch(r'(\S+)[ \t]+-->[ \t]+(\S+)', block[0])
            if not stamps:
                raise ValueError('Expected start --> end without cue settings')
            a, b = [milliseconds(value, fmt) for value in stamps.groups()]
            if a >= b:
                raise ValueError('End must follow start')
            first, last = [timing.frame_at(Fraction(ms, 1000), rate) for ms in (a, b)]
            if first == last:
                raise ValueError(f'The cue collapses to zero frames at {fps} fps')
            raw = '\n'.join(block[1:])
            if len(raw) > MAX_TEXT * 6:
                raise ValueError(f'Text must contain at most {MAX_TEXT} characters')
            if TAG.search(raw) or '-->' in raw or (fmt == 'srt' and re.search(r'\{\\[^}]*\}', raw)):
                raise ValueError('Markup, timed spans or embedded timing lines are unsupported; escape literal angle brackets')
            if fmt == 'srt':
                raw = raw.replace('&#123;', '{')
            cues.append(dict(first=first, last=last, text=text_value(ENTITY.sub(lambda m: unescape(m[0]), raw), True)))
            if len(cues) > MAX_CUES:
                raise ValueError(f'A caption lane supports at most {MAX_CUES} cues')
        except ValueError as exc:
            raise ValueError(f'Cue {len(cues)+1}, line {start+1}: {exc}') from exc
    if not cues:
        raise ValueError('No subtitle cues')
    return ordered(cues)


def serialize(clips, fps, fmt):
    if fmt not in ('srt', 'vtt'):
        raise ValueError('Choose SRT or WebVTT')
    rate = timing.rate(fps)
    def stamp(frame):
        ms = timing.nearest(Fraction(frame * 1000, 1) / rate)
        seconds, ms = divmod(ms, 1000)
        minutes, seconds = divmod(seconds, 60)
        hours, minutes = divmod(minutes, 60)
        return f'{hours:02}:{minutes:02}:{seconds:02}{"," if fmt == "srt" else "."}{ms:03}'
    rows = []
    for c in clips:
        first = timing.frame_at(c['position'], rate)
        length = timing.frame_at(c['end'], rate)
        if length < 1:
            raise ValueError('A caption must occupy at least one frame')
        rows.append(dict(first=first, last=first + length, text=text_value(c['text'], True)))
    if not rows:
        raise ValueError('Add a caption before exporting a subtitle file')
    blocks = ['WEBVTT'] if fmt == 'vtt' else []
    for i, row in enumerate(ordered(rows), 1):
        block = [str(i)] if fmt == 'srt' else []
        payload = escape(row['text'], quote=False)
        if fmt == 'srt':
            payload = payload.replace('{', '&#123;')
        block += [stamp(row['first'])+' --> '+stamp(row['last']), payload]
        blocks.append('\n'.join(block))
    data = ('\n\n'.join(blocks)+'\n').encode('utf-8')
    if len(data) > MAX_BYTES:
        raise ValueError('Subtitle file exceeds the 8 MiB text limit')
    return data


def publish(destination, fmt, data, protected):
    path = Path(destination)
    if (not path.is_absolute() or path.suffix.lower() != '.' + fmt or PureWindowsPath(path.name).is_reserved()
            or any(ord(c) < 32 or c in '<>:"|?*' for c in path.name)):
        raise ValueError(f'Choose a valid .{fmt} output filename')
    if path.is_symlink() or not path.parent.is_dir() or (path.exists() and not path.is_file()):
        raise ValueError('Choose a regular sidecar file in an existing folder')
    for item in protected:
        src = Path(item)
        if path.resolve() == src.resolve() or (path.exists() and src.exists() and path.samefile(src)):
            raise ValueError('Choose a sidecar separate from the project and original media')
    project_store.atomic_write(path, data)

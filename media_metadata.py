"""Extract bounded local capture evidence without inferring an input transfer."""
import math
import re
from fractions import Fraction


TAG_NAMES = {
    'make': ('make', 'com.apple.quicktime.make', 'com.android.make'),
    'model': ('model', 'com.apple.quicktime.model', 'com.android.model'),
    'lens': ('lens', 'lens_model', 'lensmodel', 'com.apple.quicktime.lens_model'),
    'mode': ('recording_mode', 'capture_mode', 'com.samsung.camera.recording_mode', 'com.samsung.recording_mode'),
    'date': ('creation_time', 'date', 'datetimeoriginal', 'com.apple.quicktime.creationdate'),
    'focalLength': ('focal_length', 'focallength', 'com.apple.quicktime.focal_length'),
    'aperture': ('fnumber', 'f_number', 'aperture', 'com.apple.quicktime.aperture'),
    'exposure': ('exposure_time', 'exposuretime', 'shutter_speed', 'com.apple.quicktime.exposure_time'),
    'iso': ('iso', 'iso_speed', 'isospeedratings', 'com.apple.quicktime.iso'),
    'location': ('location', 'location-eng', 'com.apple.quicktime.location.iso6709', 'gps_coordinates'),
    'deviceId': ('serial_number', 'serialnumber', 'camera_serial', 'bodyserialnumber',
                 'com.apple.quicktime.serialnumber', 'com.android.serialnumber', 'device_id'),
    'lensId': ('lens_serial_number', 'lensserialnumber'),
    'software': ('software', 'firmware', 'com.apple.quicktime.software'),
    'owner': ('owner', 'camera_owner_name', 'artist', 'author', 'com.apple.quicktime.author'),
}
SHOW_TAGS = ','.join(tag for names in TAG_NAMES.values() for tag in names)
ALIASES = {alias.casefold(): field for field, names in TAG_NAMES.items() for alias in names}
IDENTIFYING = {'location', 'deviceId', 'lensId', 'owner', 'date', 'make', 'model', 'software'}
LAYOUT = {
    'yuv420': '4:2:0', 'yuvj420': '4:2:0', 'yuva420': '4:2:0', 'nv12': '4:2:0',
    'p010': '4:2:0', 'p012': '4:2:0', 'p016': '4:2:0',
    'yuv422': '4:2:2', 'yuvj422': '4:2:2', 'yuva422': '4:2:2', 'p210': '4:2:2',
    'yuv444': '4:4:4', 'yuvj444': '4:4:4', 'yuva444': '4:4:4',
    'yuv411': '4:1:1', 'yuv410': '4:1:0', 'gbr': 'RGB', 'rgb': 'RGB', 'bgr': 'RGB', 'gray': 'Monochrome',
}
EXIF = {271: 'make', 272: 'model', 305: 'software', 315: 'owner', 33434: 'exposure',
        33437: 'aperture', 34855: 'iso', 36867: 'date', 37386: 'focalLength',
        42032: 'owner', 42033: 'deviceId', 42036: 'lens', 42037: 'lensId'}


def text(value):
    if not isinstance(value, (str, int, float)):
        return None
    clean = ' '.join(''.join(char for char in str(value)[:600] if char.isprintable()).split())
    return clean or None


def ratio(value):
    try:
        rate = Fraction(value)
        if rate > 0:
            return f'{rate.numerator}/{rate.denominator}'
    except (ValueError, ZeroDivisionError, TypeError):
        pass
    return None


def exif(path):
    """Pillow is already bundled for the still renderer. Read only image headers."""
    from PIL import Image, UnidentifiedImageError
    try:
        with Image.open(path) as image:
            data = image.getexif()
            specific = data.get_ifd(34665)
            for tag, field in EXIF.items():
                value = specific.get(tag, data.get(tag))
                if value is not None:
                    yield field, f'EXIF {tag}', str(value)
            gps = data.get_ifd(34853)
            if gps.get(1) in ('N', 'S') and gps.get(3) in ('E', 'W'):
                def degrees(parts):
                    return sum(float(part) / (60 ** index) for index, part in enumerate(parts))
                lat, lon = degrees(gps[2]), degrees(gps[4])
                if 0 <= lat <= 90 and 0 <= lon <= 180:
                    lat *= -1 if gps[1] == 'S' else 1
                    lon *= -1 if gps[3] == 'W' else 1
                    yield 'location', 'EXIF GPS', f'{lat:+011.7f}{lon:+012.7f}/'
            orientation = data.get(274)
            if type(orientation) is int and orientation in range(1, 9):
                yield 'orientation', 'EXIF Orientation', str(orientation)
    except (UnidentifiedImageError, OSError, ValueError, SyntaxError,
            Image.DecompressionBombError, KeyError, TypeError, ZeroDivisionError, OverflowError):
        return


def inspect(info, video, audio, path=None):
    video, audio = video or {}, audio or {}
    tags = {}

    def add(field, origin, raw):
        value = text(raw)
        if value is not None:
            tag = {'origin': origin, 'value': value}
            values = tags.setdefault(field, [])
            if tag not in values and len(values) < 16:
                values.append(tag)

    for location, group in (('Container', info.get('format', {})), ('Video stream', video), ('Audio stream', audio)):
        for key, value in group.get('tags', {}).items():
            field = ALIASES.get(key.casefold())
            if field:
                add(field, f'{location} · {key}', value)
    if path and path.suffix.casefold() in ('.jpg', '.jpeg', '.png', '.webp', '.tif', '.tiff'):
        for field, origin, value in exif(path):
            add(field, origin, value)
    average = ratio(video.get('avg_frame_rate'))
    nominal = ratio(video.get('r_frame_rate'))
    pixel = video.get('pix_fmt', '')
    depth = None
    if pixel:
        from color_management import bit_depth
        depth = bit_depth(pixel, video.get('bits_per_raw_sample'))
        if depth is None:
            family = re.search(r'(?:p|gray)(8|9|10|12|14|16)(?:le|be)$', pixel)
            depth = (int(family[1]) if family else
                     8 if pixel in ('gray', 'yuvj422p', 'yuvj444p', 'yuva420p', 'gbrp') else None)
    profile, codec = video.get('profile'), video.get('codec_name')
    frame_count = str(video.get('nb_frames', '') or '')
    return {'version': 1, 'tags': tags,
            'video': {'codec': codec, 'profile': profile, 'depth': depth,
                      'chroma': next((name for prefix, name in LAYOUT.items() if pixel.startswith(prefix)), None),
                      'nominalRate': nominal, 'averageRate': average, 'pixelFormat': pixel or None,
                      'frameCount': int(frame_count) if frame_count.isascii() and frame_count.isdigit() and len(frame_count)<16 else None,
                      'cadence': 'ratesDiffer' if average and nominal and average != nominal else 'unknown'},
            'audio': {'codec': audio.get('codec_name'), 'profile': audio.get('profile'),
                      'layout': audio.get('channel_layout'), 'sampleRate': audio.get('sample_rate'),
                      'channels': audio.get('channels')}}


def validate(raw):
    if not isinstance(raw, dict) or type(raw.get('version')) is not int or raw['version'] != 1:
        raise ValueError('Unsupported capture metadata format')
    tags = raw.get('tags')
    if not isinstance(tags, dict) or set(tags) - {*TAG_NAMES, 'orientation'}:
        raise ValueError('Invalid capture evidence')
    for fields in tags.values():
        if not isinstance(fields, list) or len(fields) > 16:
            raise ValueError('Invalid capture evidence entries')
        for field in fields:
            if not isinstance(field, dict) or set(field) != {'origin','value'} or any(
                not isinstance(field[key], str) or not field[key].strip() or len(field[key]) > limit
                for key, limit in (('origin', 180), ('value', 600))
            ):
                raise ValueError('Invalid capture evidence entry')
    for key in ('audio','video'):
        values = raw.get(key)
        if not isinstance(values, dict) or len(values)>12 or any(
            value is not None and not (isinstance(value, str) and len(value)<=180 or type(value) is int)
            for value in values.values()
        ):
            raise ValueError('Invalid stream metadata')


def sampled_cadence(packets, full_range):
    stamps = sorted(int(packet['pts']) for packet in packets if 'pts' in packet)
    deltas = [end - start for start, end in zip(stamps, stamps[1:])]
    # One timestamp tick can be caused by quantization of a constant rational rate.
    if len(deltas) < 2:
        return 'unknown'
    if min(deltas) <= 0 or max(deltas) - min(deltas) > 1:
        return 'variable'
    return 'constant' if full_range else 'sampleUniform'


def mode_evidence(asset):
    color = asset.get('colorMetadata', {})
    transfer = asset.get('colorTransfer')
    names = {row['value'].casefold().strip() for row in asset.get('captureMetadata', {}).get('tags', {}).get('mode', [])}
    conflict = len(names) > 1 or ('samsung log' in names and transfer in ('smpte2084', 'arib-std-b67'))
    if conflict:
        return 'conflicting'
    if color.get('dynamicHDR10PlusDetected'):
        return 'hdr10plus'
    if transfer == 'smpte2084':
        return 'pq'
    if transfer == 'arib-std-b67':
        return 'hlg'
    if 'samsung log' in names:
        return 'log-tag'
    if transfer in ('bt709', 'iec61966-2-1', 'smpte170m', 'bt470bg', 'gamma22', 'gamma28'):
        return 'sdr'
    return 'unknown'


def valid_location(value):
    found = re.fullmatch(r'([+-]\d{2}(?:\.\d+)?)([+-]\d{3}(?:\.\d+)?)(?:[+-]\d+(?:\.\d+)?)?/?', value)
    if found is None:
        return None
    lat, lon = (float(found[1]), float(found[2]))
    if math.isfinite(lat) and math.isfinite(lon) and abs(lat) <= 90 and abs(lon) <= 180:
        return value.rstrip('/') + '/'
    return None

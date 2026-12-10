"""Explicit MP4 capture-metadata policy. Picture signaling stays on its own path."""
from media_metadata import valid_location
from sequences import clips


MP4_KEYS = {
    'location': 'com.apple.quicktime.location.ISO6709',
    'date': 'com.apple.quicktime.creationdate',
    'make': 'com.apple.quicktime.make',
    'model': 'com.apple.quicktime.model',
    'deviceId': 'com.apple.quicktime.serialnumber',
    'lensId': 'lens_serial_number',
    'software': 'com.apple.quicktime.software',
    'owner': 'com.apple.quicktime.author',
}
STRIP = ('-map_metadata', '-1', '-map_metadata:s', '-1', '-map_chapters', '-1')


def validate(raw, assets):
    if not isinstance(raw, dict) or set(raw) - {'policy', 'assetId'}:
        raise ValueError('Invalid capture metadata policy')
    policy = raw.get('policy', 'strip')
    if policy in ('strip', 'retain') and 'assetId' not in raw:
        return {'policy': policy}
    if policy == 'copy' and isinstance(raw.get('assetId'), str) and raw['assetId'] in assets:
        return {'policy': policy, 'assetId': raw['assetId']}
    raise ValueError('Choose a valid capture metadata source')


def freeze(project, *, review=False, restricted=False):
    policy = project['output'].get('capturePrivacy', {}).get('policy', 'strip')
    if review or policy == 'strip':
        return {}
    if restricted:
        raise ValueError('This delivery supports stripping capture metadata. Select ordinary MP4 delivery to copy capture tags.')
    used = {clip.get('assetId') for clip in clips(project['tracks'])} - {None}
    if policy == 'retain':
        if len(used) != 1:
            raise ValueError('Retain capture tags requires one source. Choose a specific used asset for a mixed edit.')
        source = next(iter(used))
    else:
        source = project['output']['capturePrivacy']['assetId']
        if source not in used:
            raise ValueError('Choose a capture metadata source used in the timeline')
    asset = next(asset for asset in project['assets'] if asset['id'] == source)
    if 'captureMetadata' not in asset:
        raise ValueError('Refresh the original in Metadata before copying its capture tags')
    fields = asset['captureMetadata'].get('tags', {})
    tags = {}
    for field, key in MP4_KEYS.items():
        values = {row['value'] for row in fields.get(field, [])}
        if field == 'location':
            values = set(valid_location(value) for value in values)
            if None in values:
                continue
        if len(values) == 1:
            tags[key] = values.pop()
    return tags


def mux_args(tags=None):
    """Prevent FFmpeg's automatic tag inheritance and opt in to known MP4 keys."""
    command = list(STRIP)
    tags = tags or {}
    for key, value in tags.items():
        if key not in MP4_KEYS.values():
            raise ValueError('Unknown MP4 capture tag')
        command.extend(('-metadata', f'{key}={value}'))
    return [*command, '-movflags', '+faststart+use_metadata_tags' if tags else '+faststart']

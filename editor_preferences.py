"""Editor preferences live apart from the timeline and portable project file."""
import json

from project_store import atomic_write


DEFAULTS = {'autoAppendMedia': True, 'libraryView': 'grid'}


def valid(key, value):
    if key == 'autoAppendMedia':
        return type(value) is bool
    return key == 'libraryView' and value in ('grid', 'list')


def read(folder):
    values = DEFAULTS.copy()
    for key in values:
        try:
            saved = json.loads((folder / f'{key}.json').read_bytes())
            if valid(key, saved):
                values[key] = saved
        except (OSError, ValueError):
            pass
    return values


def write(folder, changes):
    if not isinstance(changes, dict) or len(changes) != 1:
        raise ValueError('Choose one editor preference to update')
    key, value = next(iter(changes.items()))
    if not valid(key, value):
        raise ValueError('Invalid editor preference')
    atomic_write(folder / f'{key}.json', json.dumps(value).encode('utf8'))
    return read(folder)

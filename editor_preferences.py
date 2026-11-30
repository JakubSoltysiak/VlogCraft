"""Editor preferences live apart from the timeline and portable project file."""
import json

from project_store import atomic_write


DEFAULTS = {'autoAppendMedia': True, 'libraryView': 'grid', 'workspace': {}}


def valid(key, value):
    if key == 'autoAppendMedia':
        return type(value) is bool
    if key == 'workspace':
        if not isinstance(value, dict) or value.get('preset') not in ('Edit', 'Color', 'Audio', 'Export'):
            return False
        for panel in ('media', 'inspector'):
            if type(value.get(panel)) is not bool:
                return False
        for dimension in ('libraryWidth', 'inspectorWidth', 'timelineHeight'):
            n = value.get(dimension)
            if n is not None and (type(n) is not int or not 80 <= n <= 16384):
                return False
        return set(value) <= {'preset','media','inspector','libraryWidth','inspectorWidth','timelineHeight'}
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

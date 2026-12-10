"""Persist media organization and explicit asset defaults with the project."""
from datetime import date
import re

import camera_profiles
from color_management import CAMERA_PROFILES, validate_input


VERSION = 1
FILTERS = frozenset({'search', 'kind', 'camera', 'lens', 'codec', 'resolution', 'rate',
                     'orientation', 'mode', 'from', 'through'})
SORTS = frozenset({'import', 'name', 'camera', 'lens', 'codec', 'resolution', 'rate',
                   'orientation', 'mode', 'date'})
FILTER_CHOICES = {
    'kind': {'video', 'audio', 'image'},
    'orientation': {'landscape', 'portrait', 'square', 'unknown'},
    'mode': {'hdr10plus', 'pq', 'hlg', 'log-tag', 'samsung-log', 'sdr', 'unknown', 'conflicting'},
}


def local_id(value):
    if not isinstance(value, str) or not re.fullmatch(r'[a-zA-Z0-9_-]{1,64}', value):
        raise ValueError('Invalid media organization ID')
    return value


def checked_filter(raw):
    if not isinstance(raw, dict) or set(raw) - FILTERS:
        raise ValueError('Invalid media filter')
    result = {}
    for key, value in raw.items():
        value = camera_profiles.label(value, 400, optional=True)
        if not value:
            continue
        if key in FILTER_CHOICES and value not in FILTER_CHOICES[key]:
            raise ValueError('Invalid media filter choice')
        if key in ('from', 'through'):
            value = date.fromisoformat(value).isoformat()
        result[key] = value
    if result.get('from', '') > result.get('through', '9999-12-31'):
        raise ValueError('The earliest capture date must come before the latest date')
    return result


def checked_input(raw, kind):
    result = validate_input(raw)
    if kind == 'image':
        if result['profile'] not in ('source', 'srgb') or result['range'] == 'limited':
            raise ValueError('Choose embedded color or sRGB for stills')
    elif kind != 'video' or result['profile'] not in ('source', 'rec709', 'pq2020', *CAMERA_PROFILES):
        raise ValueError('Choose a supported video interpretation')
    return result


def validate(raw, assets):
    raw = camera_profiles.shape(raw, 'version bins membership smart view assignments')
    if type(raw.get('version')) is not int or raw['version'] != VERSION:
        raise ValueError('Unsupported media library format')
    bins = []
    smart = []
    for items, target, fields in ((raw.get('bins', []), bins, 'id name'),
                                  (raw.get('smart', []), smart, 'id name filters')):
        for item in camera_profiles.bounded(items, 160):
            item = camera_profiles.shape(item, fields)
            entry = {'id': local_id(item.get('id')), 'name': camera_profiles.label(item.get('name'), 80)}
            if target is smart:
                entry['filters'] = checked_filter(item.get('filters', {}))
            target.append(entry)
    bin_ids = camera_profiles.distinct(bins)
    smart_ids = camera_profiles.distinct(smart)
    if bin_ids.intersection(smart_ids) or 'all' in bin_ids | smart_ids or 'unfiled' in bin_ids | smart_ids:
        raise ValueError('Duplicate media collection ID')
    membership = raw.get('membership', {})
    if not isinstance(membership, dict) or any(
        aid not in assets or not isinstance(code, str) or code not in bin_ids for aid, code in membership.items()
    ):
        raise ValueError('Invalid asset or bin in media organization')
    view = camera_profiles.shape(raw.get('view', {}), 'collection filters sort descending')
    collection, sort = view.get('collection', 'all'), view.get('sort', 'import')
    descending = view.get('descending', False)
    if (not isinstance(collection, str) or collection not in {'all', 'unfiled'} | bin_ids | smart_ids or
            not isinstance(sort, str) or sort not in SORTS or type(descending) is not bool):
        raise ValueError('Invalid media library view')
    assignments = raw.get('assignments', {})
    if not isinstance(assignments, dict) or any(aid not in assets for aid in assignments):
        raise ValueError('Invalid asset camera assignment')
    checked = {}
    for aid, item in assignments.items():
        item = camera_profiles.shape(item, 'profile input')
        choice = {}
        if item.get('profile') is not None:
            choice['profile'] = camera_profiles.validate_assignment(item['profile'])
        if item.get('input') is not None:
            choice['input'] = checked_input(item['input'], assets[aid]['kind'])
        if choice:
            checked[aid] = choice
    return {'version': VERSION, 'bins': bins, 'membership': dict(membership), 'smart': smart,
            'assignments': checked, 'view': {'collection': collection, 'filters': checked_filter(view.get('filters', {})),
                                              'sort': sort, 'descending': descending}}


def input_for(project, asset):
    return project.get('output', {}).get('mediaLibrary', {}).get('assignments', {}).get(asset['id'], {}).get('input')

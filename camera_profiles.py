"""Local, versioned camera capability and evidence registry."""
from pathlib import Path
from urllib.parse import urlsplit
import json
import os
import re
import uuid
from fractions import Fraction

from project_store import atomic_write, io_path


SCHEMA = 'vlogcraft.camera-profile/1'
MAX_BYTES = 192 * 1024
BUNDLED = Path(__file__).parent / 'web' / 'camera_profiles.json'
DEVICE_ID = 'samsung-galaxy-s25-ultra'


def identifier(value):
    if not isinstance(value, str) or not re.fullmatch(r'[a-z0-9][a-z0-9-]{0,63}', value):
        raise ValueError('Use a profile or entry ID with lowercase letters, digits and hyphens')
    return value


def label(value, limit=180, *, optional=False):
    if not isinstance(value, str) or len(value) > limit or any(ord(char) < 32 for char in value):
        raise ValueError('Invalid camera profile text')
    value = value.strip()
    if not value and not optional:
        raise ValueError('A camera profile label cannot be empty')
    return value


def bounded(value, limit):
    if not isinstance(value, list) or len(value) > limit:
        raise ValueError('Invalid camera profile list')
    return value


def shape(value, fields):
    if not isinstance(value, dict) or set(value) - set(fields.split()):
        raise ValueError('Unknown camera profile fields')
    return value


def revision(value):
    if type(value) is not int or not 1 <= value <= 1_000_000:
        raise ValueError('Invalid camera profile revision')
    return value


def distinct(items):
    ids = {item['id'] for item in items}
    if len(ids) != len(items):
        raise ValueError('Duplicate camera profile entry ID')
    return ids


def validated(raw):
    raw = shape(raw, 'schema id version manufacturer model notes modelAliases sources lenses modes capabilities')
    if raw.get('schema') != SCHEMA:
        raise ValueError('Unsupported camera profile format')
    sources = []
    for item in bounded(raw.get('sources', []), 32):
        row = shape(item, 'id title url revision')
        url = label(row.get('url'), 768)
        parts = urlsplit(url)
        if parts.scheme != 'https' or not parts.hostname or parts.username or parts.password:
            raise ValueError('Use an HTTPS source URL without credentials')
        sources.append(dict(id=identifier(row.get('id')), title=label(row.get('title')),
                            url=url, revision=label(row.get('revision'))))
    source_ids = distinct(sources)

    def entries(key):
        out = []
        for item in bounded(raw.get(key, []), 64):
            row = shape(item, 'id name aliases facts sources signature' if key=='modes' else 'id name aliases facts sources')
            facts = row.get('facts', {})
            if not isinstance(facts, dict) or len(facts) > 24:
                raise ValueError('Invalid camera capability facts')
            refs = [identifier(item) for item in bounded(row.get('sources', []), 16)]
            if not set(refs) <= source_ids:
                raise ValueError('A camera capability cites an unknown source')
            out.append(dict(id=identifier(row.get('id')), name=label(row.get('name')),
                            aliases=[label(alias) for alias in bounded(row.get('aliases', []), 32)],
                            facts={label(k): label(v, 600) for k, v in facts.items()}, sources=refs))
            if 'signature' in row:
                spec = shape(row['signature'],'width height rates')
                dimensions = (spec.get('width'),spec.get('height'))
                if any(type(n) is not int or not 1<=n<=32768 for n in dimensions):
                    raise ValueError('Invalid documented recording raster')
                rates = []
                for value in bounded(spec.get('rates'),24):
                    try:
                        rate = Fraction(label(value,32))
                    except (ValueError,ZeroDivisionError) as error:
                        raise ValueError('Invalid documented recording frame rate') from error
                    if not 0<rate<=1000:
                        raise ValueError('Invalid documented recording frame rate')
                    rates.append(str(rate))
                if not rates:
                    raise ValueError('A recording signature needs a documented frame rate')
                out[-1]['signature']={'width':dimensions[0],'height':dimensions[1],'rates':rates}
        distinct(out)
        return out

    return dict(schema=SCHEMA, id=identifier(raw.get('id')), version=revision(raw.get('version')),
                manufacturer=label(raw.get('manufacturer')), model=label(raw.get('model')),
                notes=label(raw.get('notes', ''), 1200, optional=True),
                modelAliases=[label(value) for value in bounded(raw.get('modelAliases', []), 32)],
                sources=sources, lenses=entries('lenses'), modes=entries('modes'),
                capabilities=entries('capabilities'))


def read_profile(path):
    with io_path(path).open('rb') as stream:
        raw = stream.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError('Camera profile exceeds the local file size limit')
    return validated(json.loads(raw))


def bundled():
    return read_profile(BUNDLED)


def create(manufacturer, model, notes=''):
    return validated(dict(schema=SCHEMA, id='user-' + uuid.uuid4().hex, version=1,
                          manufacturer=manufacturer, model=model, notes=notes))


def profile_name(profile):
    return f"{profile['manufacturer']} {profile['model']}"


def assignment(profile, lens=None, mode=None):
    def entry(key, code):
        if not code:
            return None
        selected = next((item for item in profile[key] if item['id'] == code), None)
        if selected is None:
            raise ValueError('The selected lens or recording mode is unavailable in this profile revision')
        return {'id': selected['id'], 'name': selected['name']}

    return dict(id=profile['id'], version=profile['version'], manufacturer=profile['manufacturer'],
                model=profile['model'], lens=entry('lenses', lens), mode=entry('modes', mode))


def validate_assignment(raw):
    raw = shape(raw, 'id version manufacturer model lens mode')

    def entry(key):
        value = raw.get(key)
        if value is None:
            return None
        value = shape(value, 'id name')
        return dict(id=identifier(value.get('id')), name=label(value.get('name')))

    return dict(id=identifier(raw.get('id')), version=revision(raw.get('version')),
                manufacturer=label(raw.get('manufacturer')), model=label(raw.get('model')),
                lens=entry('lens'), mode=entry('mode'))


class Library:
    def __init__(self, folder):
        self.folder = io_path(folder)

    def locate(self, code, version):
        return self.folder / 'profiles' / identifier(code) / f'{revision(version)}.json'

    def favorite_path(self, code):
        return self.folder / 'favorites' / identifier(code)

    def list(self):
        current = {DEVICE_ID: bundled()}
        for path in (self.folder / 'profiles').glob('*/*.json'):
            try:
                profile = read_profile(path)
                if profile['id'] == DEVICE_ID or path != self.locate(profile['id'], profile['version']):
                    continue
                if profile['version'] > current.get(profile['id'], {}).get('version', 0):
                    current[profile['id']] = profile
            except (OSError, ValueError, RecursionError):
                continue
        return [{**profile, 'bundled': code == DEVICE_ID, 'favorite': self.favorite_path(code).exists()}
                for code, profile in sorted(current.items(), key=lambda item: profile_name(item[1]).casefold())]

    def get(self, code, version):
        identifier(code)
        revision(version)
        if code == DEVICE_ID:
            profile = bundled()
            if profile['version'] == version:
                return profile
            raise ValueError('This bundled profile revision is unavailable')
        try:
            return read_profile(self.locate(code, version))
        except FileNotFoundError as error:
            raise ValueError('This local camera profile revision is unavailable') from error

    def put(self, raw):
        profile = validated(raw)
        if profile['id'] == DEVICE_ID:
            if profile == bundled():
                return profile
            raise ValueError('Use a new ID to import a custom profile based on the bundled profile')
        path = self.locate(profile['id'], profile['version'])
        data = (json.dumps(profile, ensure_ascii=False, indent=2) + '\n').encode('utf-8')
        if len(data) > MAX_BYTES:
            raise ValueError('Camera profile exceeds the local file size limit')
        # An immutable revision must never be replaced by two windows editing it concurrently.
        path.parent.mkdir(parents=True, exist_ok=True)
        stage = path.with_name('.' + uuid.uuid4().hex + '.part')
        try:
            atomic_write(stage, data)
            try:
                if os.name == 'nt':
                    stage.rename(path)
                else:
                    os.link(stage, path)
            except FileExistsError:
                if self.get(profile['id'], profile['version']) != profile:
                    raise ValueError('This camera profile revision already exists with different content')
        finally:
            stage.unlink(missing_ok=True)
        return profile

    def favorite(self, code, enabled):
        path = self.favorite_path(code)
        if type(enabled) is not bool or not any(p['id'] == code for p in self.list()):
            raise ValueError('Choose an available camera profile to favorite')
        if enabled:
            atomic_write(path, b'1')
        else:
            path.unlink(missing_ok=True)


def normalize(value):
    return ' '.join(value.casefold().split())


def possible_modes(asset, profile):
    """Return documented raster/rate matches as candidates, separate from detected modes."""
    spec_rate = asset.get('captureMetadata', {}).get('video', {}).get('nominalRate')
    if not spec_rate or asset.get('kind') != 'video':
        return []
    try:
        rate = str(Fraction(spec_rate))
    except (ValueError,TypeError,ZeroDivisionError):
        return []
    picture = sorted((asset.get('width') or 0,asset.get('height') or 0))
    return [mode['name'] for mode in profile['modes'] if (signature:=mode.get('signature')) and
            picture==sorted((signature['width'],signature['height'])) and rate in signature['rates']]


def recognize(capture, profiles):
    """Match exact embedded make/model evidence without choosing an input transform."""
    tags = capture.get('tags', {})

    def values(field):
        return {normalize(row['value']) for row in tags.get(field, [])}

    makers, models = values('make'), values('model')
    evidence = {field: tags.get(field, []) for field in ('make', 'model', 'lens', 'mode')}
    candidates = []
    for profile in profiles:
        aliases = {normalize(v) for v in [profile['model'], *profile['modelAliases']]}
        if models & aliases:
            candidates.append((profile, aliases))
    result = {'status': 'unknown', 'profile': None, 'evidence': evidence, 'candidates': []}
    if not candidates:
        if len(models) > 1 or len(makers) > 1:
            result['status'] = 'conflicting'
        return result
    result['candidates'] = [profile_name(item) for item, _ in candidates]
    compatible = [(profile, aliases) for profile, aliases in candidates
                  if not makers or normalize(profile['manufacturer']) in makers]
    if not compatible or len(makers) > 1:
        return {**result, 'status': 'conflicting'}
    if len(compatible) != 1:
        return {**result, 'status': 'ambiguous'}
    profile, aliases = compatible[0]
    if not models <= aliases:
        return {**result, 'status': 'conflicting'}

    def exact(entries, field):
        observed = values(field)
        if len(observed) != 1:
            return None
        matches = [item['id'] for item in entries if observed & {
            normalize(value) for value in item['aliases']}]
        return matches[0] if len(matches) == 1 else None

    return {**result, 'status': 'high' if makers else 'model-only',
            'profile': assignment(profile, exact(profile['lenses'], 'lens'), exact(profile['modes'], 'mode'))}

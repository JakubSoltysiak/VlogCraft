"""Verify the explicitly configured VlogCraft update publisher and release."""
import base64
import hashlib
import hmac
import json
import re
import time
from urllib.parse import urljoin, urlsplit

from app_version import CHANNELS

FEED_LIMIT = 128 * 1024
ARTIFACT_LIMIT = 2 * 1024**3
MAX_VALIDITY = 90 * 24 * 60 * 60
SHA256_IDENTIFIER = bytes.fromhex('3031300d060960864801650304020105000420')
SHA256 = re.compile(r'[0-9a-f]{64}')
COMMIT = re.compile(r'[0-9a-f]{40}')
PRODUCT_CODE = re.compile(r'\{[0-9A-F]{8}(?:-[0-9A-F]{4}){3}-[0-9A-F]{12}\}')
VERSION = re.compile(r'(\d{1,3})\.(\d{1,3})\.(\d{1,5})')
KEY_ID = re.compile(r'[a-zA-Z0-9_-]{1,60}')


def decode_json(data):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError(f'Duplicate update field {key}.')
            result[key] = value
        return result
    result = json.loads(data, object_pairs_hook=unique)
    if not isinstance(result, dict):
        raise ValueError('Expected an update document.')
    return result


def version_key(value):
    if not isinstance(value, str) or not (match := VERSION.fullmatch(value)):
        raise ValueError('Invalid update version.')
    result = tuple(map(int, match.groups()))
    if result[0] > 255 or result[1] > 255 or result[2] > 65535:
        raise ValueError('Update version exceeds Windows Installer limits.')
    return result


def release_filenames(identity):
    name = identity['name'].replace(' ', '-')
    return {
        'msi': f'{name}-{identity["version"]}-x64.msi',
        'setup': f'{name}-{identity["version"]}-Setup-x64.exe',
    }


def validate_identity(identity, channel):
    name, code = CHANNELS[channel]
    if (identity.get('schema') != 1 or identity.get('channel') != channel
            or identity.get('name') != name or identity.get('upgradeCode') != code
            or identity.get('architecture') != 'x64'):
        raise ValueError('This build belongs to a different product, channel or architecture.')
    number = identity.get('build')
    if type(number) is not int or not 1 <= number <= 65535:
        raise ValueError('Invalid release build number.')
    public = version_key(identity.get('version'))
    if version_key(identity.get('msiVersion')) != (*public[:2], number):
        raise ValueError('The installer and release build numbers differ.')
    if not COMMIT.fullmatch(str(identity.get('commit', ''))):
        raise ValueError('Invalid release source identity.')
    if not PRODUCT_CODE.fullmatch(str(identity.get('productCode', ''))):
        raise ValueError('Invalid Windows Installer product identity.')
    return identity


def _origin(url, channel):
    if not isinstance(url, str) or any(ord(char) < 33 or ord(char) > 126 or char == '\\' for char in url):
        raise ValueError('Invalid update address.')
    parts = urlsplit(url)
    if parts.username is not None or parts.password is not None or parts.fragment or not parts.hostname:
        raise ValueError('Invalid update address.')
    if parts.scheme != 'https':
        if (channel != 'development' or parts.scheme != 'http' or parts.hostname != '127.0.0.1'
                or not parts.port):
            raise ValueError('The update publisher requires HTTPS.')
    return parts.scheme, parts.hostname, parts.port or 443


def validate_policy(policy, channel):
    if not isinstance(policy, dict) or set(policy) != {'url', 'keyId', 'rsaModulus'}:
        raise ValueError('Expected a channel update URL and public publisher key.')
    _origin(policy['url'], channel)
    if not KEY_ID.fullmatch(str(policy['keyId'])):
        raise ValueError('Invalid publisher key ID.')
    modulus_text = str(policy['rsaModulus'])
    if not re.fullmatch(r'[0-9a-f]{512,1024}', modulus_text):
        raise ValueError('The public key must use a 2048–4096-bit RSA modulus in lowercase hex.')
    modulus = int(modulus_text, 16)
    if modulus.bit_length() not in (2048, 3072, 4096) or modulus % 2 == 0:
        raise ValueError('The public key must use a 2048, 3072 or 4096-bit RSA modulus.')
    return policy


def _verify_signature(payload, signature, modulus):
    # RSASSA-PKCS1-v1_5 with SHA-256 and the fixed public exponent 65537.
    # Compare the complete recovered block, including every padding byte.
    size = (modulus.bit_length() + 7) // 8
    value = int.from_bytes(signature, 'big')
    if len(signature) != size or value >= modulus:
        return False
    digest = SHA256_IDENTIFIER + hashlib.sha256(payload).digest()
    expected = b'\x00\x01' + b'\xff' * (size - len(digest) - 3) + b'\x00' + digest
    recovered = pow(value, 65537, modulus).to_bytes(size, 'big')
    return hmac.compare_digest(recovered, expected)


def verify_release(envelope, policy, current, windows_build, *, now=None):
    channel = current['channel']
    validate_policy(policy, channel)
    if len(envelope) > FEED_LIMIT:
        raise ValueError('The update feed exceeds its size limit.')
    signed = decode_json(envelope)
    if signed.get('keyId') != policy['keyId']:
        raise ValueError('The update publisher does not match this installation.')
    try:
        payload = base64.b64decode(signed.get('signed', ''), validate=True)
        signature = base64.b64decode(signed.get('signature', ''), validate=True)
    except (TypeError, ValueError) as error:
        raise ValueError('The update publisher signature is malformed.') from error
    if not _verify_signature(payload, signature, int(policy['rsaModulus'], 16)):
        raise ValueError('The update publisher signature could not be verified.')
    release = validate_identity(decode_json(payload), channel)
    now = time.time() if now is None else now
    issued, expires = release.get('issued'), release.get('expires')
    if (type(issued) is not int or type(expires) is not int or issued > now + 300
            or expires <= now or not 0 < expires - issued <= MAX_VALIDITY):
        raise ValueError('The authenticated update feed has expired or is not yet valid.')
    minimum = release.get('minimumWindowsBuild')
    if type(minimum) is not int or not 19041 <= minimum <= windows_build:
        raise ValueError('This release requires a different Windows version.')
    if not isinstance(release.get('notes'), str) or len(release['notes']) > 2000:
        raise ValueError('Invalid update release notes.')
    artifacts = release.get('artifacts')
    if not isinstance(artifacts, dict) or set(artifacts) != {'setup', 'msi'}:
        raise ValueError('The release needs both Setup and Windows Installer artifacts.')
    origin = _origin(policy['url'], channel)
    names = release_filenames(release)
    for kind, artifact in artifacts.items():
        if (not isinstance(artifact, dict) or artifact.get('name') != names[kind]
                or not SHA256.fullmatch(str(artifact.get('sha256', '')))
                or type(artifact.get('size')) is not int or not 0 < artifact['size'] <= ARTIFACT_LIMIT):
            raise ValueError('Invalid update artifact identity.')
        address = artifact.get('url')
        if not isinstance(address, str) or not address or '\\' in address or any(ord(c) < 33 for c in address):
            raise ValueError('Missing or invalid update artifact address.')
        url = urljoin(policy['url'], address)
        if _origin(url, channel) != origin:
            raise ValueError('The update payload is outside the configured publisher origin.')
        artifact['url'] = url
    installed = version_key(current['msiVersion'])
    offered = version_key(release['msiVersion'])
    if offered < installed or (offered == installed and any(
        release[key] != current[key] for key in ('commit', 'productCode')
    )):
        raise ValueError('The authenticated feed would replace this build with an older or conflicting build.')
    if offered > installed and release['productCode'] == current['productCode']:
        raise ValueError('The proposed build reuses the installed Windows Installer identity.')
    return release if offered > installed else None

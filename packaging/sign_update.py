"""Prepare an authenticated feed from two verified Windows distribution artifacts."""
import argparse
import base64
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from update_manifest import decode_json, validate_identity, validate_policy, verify_release


def create_policy(args):
    public = subprocess.check_output(
        [args.openssl, 'rsa', '-pubin', '-in', str(args.public_key), '-noout', '-modulus'],
        text=True,
    )
    prefix, _, modulus = public.strip().partition('=')
    if prefix != 'Modulus':
        raise ValueError('The public key did not yield an RSA modulus.')
    policy = validate_policy({
        'url': args.url, 'keyId': args.key_id, 'rsaModulus': modulus.lower(),
    }, args.channel)
    args.output.write_text(json.dumps(policy, indent=2) + '\n', encoding='utf-8')


def sign(args):
    receipt = decode_json(args.receipt.read_bytes())
    release = validate_identity(receipt, receipt['channel'])
    if not release.get('sourceClean'):
        raise ValueError('Sign a clean committed build so the release can prove its source identity.')
    for artifact in receipt['artifacts'].values():
        name = artifact['name']
        if Path(name).name != name:
            raise ValueError('Invalid packaged filename.')
        path = args.receipt.parent / name
        with path.open('rb') as file:
            digest = hashlib.file_digest(file, 'sha256').hexdigest()
        if path.stat().st_size != artifact['size'] or digest != artifact['sha256']:
            raise ValueError(f'{name} differs from its packaging receipt.')
        if args.artifact_path:
            artifact['url'] = args.artifact_path.rstrip('/') + '/' + name
    policy = validate_policy(decode_json(args.policy.read_bytes()), release['channel'])
    issued = int(time.time())
    release.update(
        issued=issued, expires=issued + args.valid_days * 86400,
        notes=args.notes.read_text(encoding='utf-8'), minimumWindowsBuild=args.minimum_windows_build,
    )
    payload = json.dumps(release, sort_keys=True, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    signature = subprocess.check_output([args.openssl, 'dgst', '-sha256', '-sign', str(args.key)], input=payload)
    envelope = json.dumps({
        'keyId': policy['keyId'], 'signed': base64.b64encode(payload).decode('ascii'),
        'signature': base64.b64encode(signature).decode('ascii'),
    }).encode('utf-8')
    if verify_release(envelope, policy, release, args.minimum_windows_build) is not None:
        raise ValueError('The signed release should match its source receipt.')
    args.output.write_bytes(envelope)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--openssl', default='openssl')
    commands = parser.add_subparsers(dest='command', required=True)
    policy = commands.add_parser('policy', help='Create a packaging policy from the publisher public key')
    policy.add_argument('--channel', choices=('daily', 'development'), required=True)
    policy.add_argument('--key-id', required=True)
    policy.add_argument('--url', required=True)
    policy.add_argument('--public-key', type=Path, required=True)
    policy.add_argument('--output', type=Path, required=True)
    release = commands.add_parser('sign', help='Write a signed feed for both packaged artifacts')
    release.add_argument('--receipt', type=Path, required=True)
    release.add_argument('--policy', type=Path, required=True)
    release.add_argument('--key', type=Path, required=True)
    release.add_argument('--notes', type=Path, required=True)
    release.add_argument('--output', type=Path, required=True)
    release.add_argument('--artifact-path', help='URL directory relative to the feed, or on its same origin')
    release.add_argument('--valid-days', type=int, default=14)
    release.add_argument('--minimum-windows-build', type=int, default=19041)
    args = parser.parse_args()
    (create_policy if args.command == 'policy' else sign)(args)


if __name__ == '__main__':
    main()

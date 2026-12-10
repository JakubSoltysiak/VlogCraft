import base64
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from app_version import CHANNELS
from update_manifest import validate_policy, verify_release


FIXTURE = Path(__file__).parent / 'fixtures' / 'windows_update_signed.json'


class AuthenticatedUpdateTests(unittest.TestCase):
    def setUp(self):
        fixture = json.loads(FIXTURE.read_bytes())
        self.daily = fixture['daily']
        self.offer = fixture['release']
        self.signature = fixture['signature']
        self.policy = fixture['policy']
        self.installed = {**self.offer, 'msiVersion': '3.6.1', 'build': 1, 'commit': 'b'*40,
                          'productCode': '{C14C7146-AED3-4AB3-ADD5-4AB797262C73}'}

    def envelope(self):
        payload = json.dumps(self.offer, sort_keys=True, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
        return json.dumps({'keyId': self.policy['keyId'], 'signed': base64.b64encode(payload).decode('ascii'),
                           'signature': self.signature}).encode('utf-8')

    def verify(self, current=None, now=1800000001, windows=26300):
        return verify_release(self.envelope(), self.policy, current or self.installed, windows, now=now)

    def test_authentic_offer_lists_both_packages_and_orders_same_display_version(self):
        release = self.verify()
        self.assertEqual(release['build'], 2)
        self.assertEqual(release['version'], self.installed['version'])
        self.assertEqual(set(release['artifacts']), {'msi', 'setup'})
        for artifact in release['artifacts'].values():
            self.assertIn('/development/build-2/', artifact['url'])
        self.assertIsNone(self.verify(current=self.offer))

    def test_changed_release_fails_full_publisher_signature(self):
        self.offer['artifacts']['setup']['sha256'] = '2'*64
        with self.assertRaisesRegex(ValueError, 'signature'):
            self.verify()

    def test_validly_signed_offer_cannot_downgrade_or_replace_equal_number(self):
        newer = {**self.installed, 'msiVersion': '3.6.3', 'build': 3}
        with self.assertRaisesRegex(ValueError, 'older'):
            self.verify(current=newer)
        same_number = {**self.installed, 'msiVersion': '3.6.2', 'build': 2}
        with self.assertRaisesRegex(ValueError, 'conflicting'):
            self.verify(current=same_number)

    def test_validly_signed_offer_rejects_wrong_channel_expiry_and_incompatible_windows(self):
        daily_name, upgrade_code = CHANNELS['daily']
        current = {**self.installed, 'channel': 'daily', 'name': daily_name, 'upgradeCode': upgrade_code}
        with self.assertRaisesRegex(ValueError, 'different product, channel'):
            self.verify(current=current)
        with self.assertRaisesRegex(ValueError, 'expired'):
            self.verify(now=self.offer['expires'])
        with self.assertRaisesRegex(ValueError, 'different Windows'):
            self.verify(windows=18363)

    def test_validated_publisher_address_policy(self):
        local = {**self.policy, 'url': 'http://127.0.0.1:18473/updates.json'}
        self.assertEqual(validate_policy(local, 'development'), local)
        with self.assertRaisesRegex(ValueError, 'HTTPS'):
            validate_policy(local, 'daily')
        for address in ('file:///tmp/x', 'http://localhost:14/feed', 'https://login@example.test/feed'):
            with self.subTest(address=address), self.assertRaises(ValueError):
                validate_policy({**self.policy, 'url': address}, 'development')

    def test_isolated_daily_offer_requires_its_own_publisher_and_product(self):
        release = self.daily['release']
        stable = {**release, 'build': 1, 'msiVersion': '3.6.1', 'commit': 'a'*40,
                  'productCode': '{BB121BBE-28D6-4F00-8C39-952FAB115750}'}
        development_policy = self.policy
        self.offer, self.signature, self.policy = release, self.daily['signature'], self.daily['policy']
        accepted = self.verify(current=stable)
        self.assertEqual(accepted['channel'], 'daily')
        self.assertTrue(all('/daily/' in file['url'] for file in accepted['artifacts'].values()))
        with self.assertRaisesRegex(ValueError, 'publisher'):
            verify_release(self.envelope(), development_policy, stable, 26300, now=1800000001)

    def test_signed_metadata_still_needs_both_allowed_artifact_urls(self):
        with patch('update_manifest._verify_signature', return_value=True):
            artifact = self.offer['artifacts']['setup']
            for url in ('https://elsewhere.test/setup.exe', 'file:///local/setup.exe', 'https://x@updates.example.invalid/'):
                artifact['url'] = url
                with self.subTest(url=url), self.assertRaises(ValueError):
                    self.verify()
            del self.offer['artifacts']['msi']
            with self.assertRaisesRegex(ValueError, 'both'):
                self.verify()

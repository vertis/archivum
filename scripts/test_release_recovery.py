import hashlib
import http.client
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import recover_release_assets as recovery
import recover_storytold as imports
import verify_storytold as audit
from verify_storytold import difference


class Response(io.BytesIO):
    status = 200
    headers = {}


class ReleaseRecoveryTests(unittest.TestCase):
    def test_missing_pull_still_produces_a_complete_gap_report(self):
        pull = {'number': 6, 'title': 'Converted issue', 'body': '', 'state': 'open'}
        source = {'issues': [], 'pulls': [pull], 'comments': [], 'review_comments': [],
                  'labels': [], 'milestones': [], 'releases': [], 'reviews': {'6': [
                      {'body': 'Review', 'submitted_at': '2026-10-08T12:00:00Z'}]}}

        def pages(url, token):
            if '/reviews' in url:
                raise AssertionError('Must not request reviews for a missing PR')
            return [pull] if '/issues?state=all&type=issues' in url else []

        with tempfile.TemporaryDirectory() as directory, \
                patch.object(audit, 'get', return_value={'id': 7, 'private': True, 'mirror': False}), \
                patch.object(audit, 'pages', side_effect=pages), \
                patch.object(audit, 'git', return_value=''), \
                patch.object(audit.subprocess, 'check_output', return_value=''):
            result = audit.verify('storytold/example', 'storytold/example', source,
                                  {'url': 'http://gitea', 'token': 'test'}, Path(directory), True)
        self.assertFalse(result['verified'])
        self.assertEqual(result['missing_pull_requests'], [6])
        self.assertEqual(result['missing_reviews'], 1)

    def test_additional_recovery_is_bound_to_inventory_and_original_identity(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(imports, 'BASE', Path(directory)):
            root = Path(directory)
            (root / 'recovery').mkdir()
            (root / 'archive-report.json').write_text(json.dumps({'selected': ['storytold/example']}))
            plan = root / 'recovery/additional-recovery.json'
            plan.write_text(json.dumps({'repositories': {'storytold/example': {'destination_id': 42}}}))
            self.assertEqual(imports.recovery_targets()['storytold/example'], 42)
            plan.write_text(json.dumps({'repositories': {'another/example': {'destination_id': 42}}}))
            with self.assertRaises(ValueError):
                imports.recovery_targets()

    def test_fresh_import_uses_its_versioned_source_without_replacing_original(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            original = root / 'recovery/source/storytold/cadcraft'
            fresh = root / 'recovery/source-refresh/attempt/storytold/cadcraft'
            original.mkdir(parents=True)
            fresh.mkdir(parents=True)
            (original / 'issues.json').write_text('[{"title":"old title"}]')
            (fresh / 'issues.json').write_text('[{"title":"new title"}]')
            state = root / 'recovery/import-recovery.json'
            with patch.object(audit, 'BASE', root):
                self.assertEqual(audit.snapshot_directory('storytold/cadcraft'), original)
                state.write_text(json.dumps({'repositories': {'storytold/cadcraft': {
                    'source_directory': str(fresh)}}}))
                self.assertEqual(audit.snapshot_directory('storytold/cadcraft'), fresh)
                self.assertIn('old title', (original / 'issues.json').read_text())
                state.write_text(json.dumps({'repositories': {'storytold/cadcraft': {
                    'source_directory': str(root / 'recovery/../../outside')}}}))
                with self.assertRaises(ValueError):
                    audit.snapshot_directory('storytold/cadcraft')

    def test_publish_resumes_between_renames_and_preserves_original(self):
        name = 'storytold/storyteller-bevy'
        candidate = name + imports.SUFFIX
        retained = name + '-partial-20261008'
        repos = {name: {'id': imports.ORIGINALS[name]}, candidate: {'id': 99999}}
        interrupted = False

        def api(config, endpoint, payload=None, method='GET', missing=False):
            nonlocal interrupted
            key = endpoint.removeprefix('repos/')
            if method == 'GET':
                return repos.get(key)
            if key == candidate and not interrupted:
                interrupted = True
                raise ConnectionError('interrupted before second rename')
            new_key = key.split('/')[0] + '/' + payload['name']
            self.assertNotIn(new_key, repos)
            repos[new_key] = repos.pop(key)
            return repos[new_key]

        with patch.object(imports, 'api', side_effect=api):
            with self.assertRaises(ConnectionError):
                imports.publish({}, name, 99999)
            self.assertEqual(repos[retained]['id'], imports.ORIGINALS[name])
            imports.publish({}, name, 99999)
            imports.publish({}, name, 99999)
        self.assertEqual(repos[name]['id'], 99999)
        self.assertEqual(repos[retained]['id'], imports.ORIGINALS[name])

    def test_comment_comparison_keeps_duplicate_counts_and_normalizes_timezones(self):
        source = {'body': 'Same comment', 'created_at': '2026-10-08T12:00:00Z'}
        target = {'body': 'Same comment', 'created_at': '2026-10-08T13:00:00+01:00'}
        self.assertEqual(difference([source, source], [target]), 1)
        self.assertEqual(difference([source], [target]), 0)

    def test_empty_asset_is_verified_without_network(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(recovery, 'CACHE', Path(directory)):
            with patch.object(recovery.urllib.request, 'urlopen') as request:
                path, sha = recovery.download({'id': 123, 'size': 0,
                    'browser_download_url': 'https://github.com/example/project/releases/download/v1/empty'})
            request.assert_not_called()
            self.assertEqual(path.read_bytes(), b'')
            self.assertEqual(sha, hashlib.sha256(b'').hexdigest())

    def test_api_retries_closed_connection(self):
        with patch.object(recovery.urllib.request, 'urlopen', side_effect=[
                http.client.RemoteDisconnected('closed'), Response(b'{"ok": true}')]), \
                patch.object(recovery.time, 'sleep'):
            self.assertEqual(recovery.get('https://api.github.com/test', 'test-token'), {'ok': True})

    def test_rejects_url_placeholder_despite_matching_metadata(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'asset'
            path.write_bytes(b'https://release-assets.githubusercontent.com/expired')
            with self.assertRaises(ValueError):
                recovery.validate_file(path, {'id': 1, 'size': 1000000})

    def test_same_size_corruption_fails_github_digest(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'asset'
            path.write_bytes(b'bad')
            with self.assertRaises(ValueError):
                recovery.validate_file(path, {'id': 1, 'size': 3,
                    'digest': 'sha256:' + hashlib.sha256(b'yes').hexdigest()})

    def test_range_ignored_restarts_instead_of_appending(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(recovery, 'CACHE', Path(directory)):
            (Path(directory) / '123.partial').write_bytes(b'abc')
            asset = {'id': 123, 'size': 6, 'browser_download_url':
                     'https://github.com/example/project/releases/download/v1/asset'}
            with patch.object(recovery.urllib.request, 'urlopen', return_value=Response(b'abcdef')):
                path, sha = recovery.download(asset)
            self.assertEqual(path.read_bytes(), b'abcdef')
            self.assertEqual(sha, hashlib.sha256(b'abcdef').hexdigest())

    def test_atomic_repair_retains_previous_bytes(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(recovery.os, 'chown'):
            root = Path(directory)
            backup = root / 'backup'
            backup.mkdir()
            source, target = root / 'source', root / 'attachment'
            source.write_bytes(b'actual data')
            target.write_bytes(b'expired URL')
            with patch.object(recovery, 'BACKUP', backup):
                self.assertTrue(recovery.install(source, target, recovery.digest(source)))
                self.assertFalse(recovery.install(source, target, recovery.digest(source)))
            self.assertEqual(target.read_bytes(), b'actual data')
            self.assertEqual((backup / 'attachment').read_bytes(), b'expired URL')


if __name__ == '__main__':
    unittest.main()

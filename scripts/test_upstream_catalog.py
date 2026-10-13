import json
import http.client
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from upstream_catalog import GitHub, event_row, original_sources, repository_row
from local_catalog import include_local_repositories, saved_baseline, source_url


class UpstreamCatalogTests(unittest.TestCase):
    def test_full_archive_keeps_untracked_and_secondary_copies(self):
        tracked = [{'provider': 'GitHub', 'name': 'upstream/project', 'local_id': 1}]
        local = {name: {'id': ident, 'full_name': name, 'original_url': origin}
                 for ident, name, origin in [(1, 'upstream/project', ''),
                     (2, 'personal/private', ''), (3, 'recovery/partial', 'https://github.com/upstream/project.git')]}
        baselines = {}
        with tempfile.TemporaryDirectory() as directory, patch('local_catalog.head', return_value={'oid': 'a' * 40}):
            rows = include_local_repositories(tracked, local, 'http://archive.local:8086', Path(directory), baselines)
        self.assertEqual({r['local_id'] for r in rows}, {1, 2, 3})
        self.assertEqual(len(rows), 3)
        personal = next(r for r in rows if r['local_id'] == 2)
        self.assertEqual(personal['provider'], 'Local')
        self.assertEqual(personal['origin_url'], '')
        self.assertEqual(personal['status'], 'local')
        self.assertEqual(personal['head_oid'], '')
        self.assertNotIn('stars', personal)
        partial = next(r for r in rows if r['local_id'] == 3)
        self.assertEqual(partial['origin_url'], 'https://github.com/upstream/project')
        self.assertEqual(saved_baseline(baselines, 2, {'oid': 'b' * 40})['oid'], 'a' * 40)
        self.assertEqual(len(tracked), 1)
        with tempfile.TemporaryDirectory() as directory, patch('local_catalog.head', return_value={}):
            repeated = include_local_repositories(rows, local, 'http://archive.local:8086', Path(directory), baselines)
            self.assertEqual(len(repeated), 3)
            removed = include_local_repositories(rows, {}, 'http://archive.local:8086', Path(directory), baselines)
        self.assertEqual(len(removed), 1)
        self.assertEqual(removed[0]['local_id'], 0)
        self.assertEqual(removed[0]['status'], 'pending')

    def test_recorded_source_does_not_expose_credentials_or_local_paths(self):
        for raw in ['https://secret@github.com/org/repo', 'https://github.com/org/repo?token=secret',
                    'file:///private/repo', '/srv/repos/local', 'javascript:alert(1)']:
            self.assertEqual(source_url(raw), '')
        self.assertEqual(source_url('git@gitlab.com:group/project.git'), 'https://gitlab.com/group/project')

    def test_retries_a_truncated_provider_response(self):
        github = GitHub('test-token')
        github.opener = Mock()
        github.opener.open.side_effect = [http.client.IncompleteRead(b'{', 10), io.BytesIO(b'{"login":"vertis"}')]
        with patch('upstream_catalog.time.sleep'):
            self.assertEqual(github.request('/user'), {'login': 'vertis'})
        self.assertEqual(github.opener.open.call_count, 2)

    def test_uses_recorded_remote_not_folder_name(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            repo = root / 'old-owner' / 'old-name.git'
            repo.mkdir(parents=True)
            (repo / 'config').write_text('[remote "origin"]\nurl = https://github.com/NewOwner/new-name.git\n')
            sources = original_sources(root)
            self.assertEqual(sources['newowner/new-name']['archive_name'], 'old-owner/old-name')
            (repo / 'config').write_text('[remote "origin"]\nurl = https://secret@github.com/NewOwner/new-name.git\n')
            self.assertEqual(original_sources(root), {})

    def test_push_time_and_verification_do_not_claim_matching_content(self):
        source = {'id': 12, 'full_name': 'org/repo', 'pushed_at': '2026-10-12T10:00:00Z',
                  'default_branch': 'main', 'stargazers_count': 500}
        local = {'id': 30, 'full_name': 'org/repo'}
        upstream = {'defaultBranchRef': {'target': {'oid': 'b' * 40, 'message': 'Fix bug\n\nRetain full details.'}}}
        row = repository_row(source, '2026-10-01T10:00:00Z', local, {'oid': 'a' * 40},
            {'oid': 'a' * 40}, upstream, {'destination_id': 31, 'verified_at_unix': 1})
        self.assertEqual(row['status'], 'behind')
        self.assertTrue(row['changed_since_baseline'])
        self.assertTrue(row['starred'])
        self.assertEqual(row['stars'], 500)
        self.assertEqual(row['commit_body'], 'Fix bug\n\nRetain full details.')
        self.assertEqual(row['verified_at'], '')
        row = repository_row(source, '', local, {}, {'oid': 'a' * 40}, None, {})
        self.assertEqual(row['status'], 'unchecked')
        self.assertFalse(row['starred'])
        previous = {'head_oid': 'b' * 40, 'commit_body': 'Retain this while offline',
                    'changed_since_baseline': True, 'checked_at': '2026-10-01T10:00:00Z'}
        row = repository_row(source, '', local, {}, {'oid': 'a' * 40}, None, {}, previous)
        self.assertEqual(row['status'], 'unchecked')
        self.assertEqual(row['commit_body'], previous['commit_body'])
        self.assertEqual(row['checked_at'], previous['checked_at'])

    def test_activity_retains_provider_time_and_ignores_untrusted_urls(self):
        raw = {'id': 'event1', 'type': 'IssuesEvent', 'created_at': '2025-01-02T03:04:05Z',
               'actor': {'login': 'alice'}, 'repo': {'name': 'org/repo'},
               'payload': {'action': 'opened', 'issue': {'number': 7, 'title': '<script>bad</script>',
                                                        'html_url': 'javascript:alert(1)', 'body': 'Cached **issue** text'}}}
        row = event_row(raw)
        self.assertEqual(row['created_at'], raw['created_at'])
        self.assertEqual(row['url'], 'https://github.com/org/repo/issues/7')
        self.assertEqual(row['actor'], 'alice')
        self.assertEqual(row['body'], 'Cached **issue** text')
        json.dumps(row)


if __name__ == '__main__':
    unittest.main()

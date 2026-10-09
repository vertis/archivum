"""Exercise real Git history preservation across an upstream rewrite/removal."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import json

import selected_git as archive
from sync_selected import pending_names, resume_state


class SelectedSyncTests(unittest.TestCase):
    def test_resume_retries_errors_without_repeating_verified_repos(self):
        selected = {'a/ok': {}, 'a/failed': {}, 'a/running': {}, 'a/new': {}}
        reasons = {n: ['starred'] for n in selected}
        report = {'finished': False, 'phase': 'updating', 'selected': list(selected),
                  'repositories': {'a/ok': {'status': 'verified'}, 'a/failed': {'status': 'failed'},
                                   'a/running': {'status': 'running'}}}
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / 'sync-report.json').write_text(json.dumps(report))
            (root / 'inventory.json').write_text(json.dumps({'github_user': 'owner', 'repositories': selected}))
            resumed = resume_state(root, 'owner')[0]
            self.assertEqual(resumed['repositories']['a/running']['status'], 'interrupted')
            self.assertEqual(resumed['repositories']['a/ok']['status'], 'verified')
            with self.assertRaises(ValueError):
                resume_state(root, 'another-user')
            report['finished'] = True
            (root / 'sync-report.json').write_text(json.dumps(report))
            self.assertIsNone(resume_state(root, 'owner'))
        self.assertEqual(pending_names(selected, reasons, report), ['a/failed', 'a/running', 'a/new'])

    def test_pushes_only_changed_refs_in_bounded_batches(self):
        rows = {f'refs/pull/{n}/head': str(n) for n in range(1001)}
        with patch.object(archive, 'git') as git:
            archive.push_changed(Path('/unused'), 'remote', rows, {'refs/pull/0/head': '0'}, {})
        self.assertEqual(git.call_count, 4)
        for call in git.call_args_list:
            self.assertEqual(len(call.args[4:]), 250)

    def test_rejects_path_traversal(self):
        for name in ['../repository', 'owner/..', '/tmp/repo', 'a/b/c', 'owner/repo\nnext']:
            with self.assertRaises(ValueError):
                archive.valid_name(name)

    def test_auth_header_is_scoped_and_not_in_url(self):
        env = archive.auth_env('http://localhost:8086', 'archivum', 'secret')
        self.assertEqual(env['GIT_CONFIG_KEY_0'], 'http.http://localhost:8086/.extraHeader')
        self.assertNotIn('secret', env['GIT_CONFIG_KEY_0'])
        self.assertEqual(env['GIT_TERMINAL_PROMPT'], '0')

    def test_large_ref_inventory_keeps_push_arguments_bounded(self):
        refs = {f'refs/pull/{i}/head': 'oid' for i in range(100000)}
        refs.update({'refs/heads/main': 'oid', 'refs/archivum-incoming/heads/main': 'oid',
                     'refs/archivum-destination/heads/main': 'oid', 'refs/archivum/old/main': 'oid'})
        self.assertEqual(archive.push_specs(refs),
                         ['+refs/heads/*:refs/heads/*', '+refs/pull/*:refs/pull/*'])

    def test_force_push_and_deleted_branch_preserve_previous_objects(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            work = root / 'work'
            origin = root / 'origin.git'
            data = root / 'data'
            target = data / 'git/repositories/owner/repo.git'
            cache = root / 'cache.git'
            target.parent.mkdir(parents=True)
            archive.run(['git', 'init', '-b', 'main', str(work)])

            def commit(body):
                (work / 'file').write_text(body)
                archive.run(['git', '-C', str(work), 'add', 'file'])
                archive.run(['git', '-C', str(work), '-c', 'user.name=Test',
                             '-c', 'user.email=test@example.invalid', 'commit', '-m', body])
                return archive.run(['git', '-C', str(work), 'rev-parse', 'HEAD']).strip()

            old = commit('before')
            archive.run(['git', '-C', str(work), 'branch', 'retained'])
            archive.run(['git', 'clone', '--bare', str(work), str(origin)])
            archive.run(['git', 'clone', '--bare', str(work), str(target)])
            original_git = archive.git

            def git(path, *args, **kwargs):
                if 'lfs' in args:
                    return ''  # This fixture contains no LFS pointers.
                args = tuple(str(origin) if x == 'https://github.com/owner/repo.git' else
                             str(target) if x == 'http://gitea/owner/repo.git' else x for x in args)
                return original_git(path, *args, **kwargs)

            config = {'url': 'http://gitea', 'username': 'archive', 'token': 'test'}
            repo = {'full_name': 'owner/repo', 'id': 1}
            with patch.object(archive, 'git', side_effect=git), patch.object(archive, 'api'), \
                    patch.object(archive, 'DATA', data):
                first = archive.sync_git('owner/repo', {'default_branch': 'main'},
                    config, cache, repo, 'test', 'first')
                self.assertEqual(first['checkpoint_refs'], 0)
                archive.run(['git', '-C', str(work), 'checkout', '--orphan', 'replacement'])
                new = commit('after rewrite')
                archive.run(['git', '-C', str(work), 'push', str(origin),
                             '+replacement:main', ':retained'])
                proof = archive.sync_git('owner/repo', {'default_branch': 'main'},
                    config, cache, repo, 'test', 'second')
                actual = archive.refs(target)
                self.assertEqual(actual['refs/heads/main'], new)
                self.assertEqual(actual['refs/heads/retained'], old)
                self.assertEqual(actual['refs/archivum/second/gitea/heads/main'], old)
                self.assertEqual(proof['retained_refs'], 1)
                self.assertFalse(any(r.startswith((archive.INCOMING, archive.DESTINATION)) for r in actual))
                # A repeated run succeeds and retains the same preservation refs.
                archive.sync_git('owner/repo', {'default_branch': 'main'},
                    config, cache, repo, 'test', 'third')
                self.assertEqual(archive.refs(target)['refs/archivum/second/gitea/heads/main'], old)
                # An upstream parent -> child branch rename must preserve the
                # old tip before removing its now-conflicting canonical name.
                archive.git(origin, 'update-ref', 'refs/heads/retained/child', new)
                archive.sync_git('owner/repo', {'default_branch': 'main'},
                    config, cache, repo, 'test', 'fourth')
                actual = archive.refs(target)
                self.assertNotIn('refs/heads/retained', actual)
                self.assertEqual(actual['refs/heads/retained/child'], new)
                self.assertEqual(actual['refs/archivum/fourth/gitea/heads/retained'], old)
                # The inverse child -> parent collision also retains its tip.
                archive.git(origin, 'update-ref', '-d', 'refs/heads/retained/child')
                archive.git(origin, 'update-ref', 'refs/heads/retained', old)
                archive.sync_git('owner/repo', {'default_branch': 'main'},
                    config, cache, repo, 'test', 'fifth')
                actual = archive.refs(target)
                self.assertEqual(actual['refs/heads/retained'], old)
                self.assertEqual(actual['refs/archivum/fifth/gitea/heads/retained/child'], new)

                # An LFS object reachable only through a PR ref must be pushed
                # explicitly, even though git-lfs push --all skips that ref.
                import hashlib
                content = b'PR-only LFS content'
                oid = hashlib.sha256(content).hexdigest()
                file = data / 'git/lfs' / oid[:2] / oid[2:4] / oid[4:]
                file.parent.mkdir(parents=True)
                pushes = []

                def lfs_git(path, *args, **kwargs):
                    if 'lfs' in args and 'ls-files' in args:
                        return oid + ' - pr-file\n'
                    if 'lfs' in args and 'push' in args:
                        pushes.append((args, kwargs.get('data')))
                        file.write_bytes(content)
                        return ''
                    return git(path, *args, **kwargs)

                with patch.object(archive, 'git', side_effect=lfs_git):
                    proof = archive.sync_git('owner/repo', {'default_branch': 'main'},
                        config, cache, repo, 'test', 'sixth')
                self.assertEqual(proof['lfs_objects'], 1)
                self.assertIn('--object-id', pushes[0][0])
                self.assertIn('--stdin', pushes[0][0])
                self.assertEqual(pushes[0][1], oid + '\n')


if __name__ == '__main__':
    unittest.main()

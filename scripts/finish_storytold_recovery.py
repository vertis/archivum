#!/usr/bin/env python3
"""Finish newly published releases and audit all repositories after recovery."""
import json
from pathlib import Path
import subprocess
import time
import tomllib

from recover_release_assets import BASE, save
from selected_git import api, sync_git
from sync_selected import github_token
from verify_storytold import snapshot, snapshot_directory, verify

SCRIPTS = Path(__file__).resolve().parent
STATE = BASE / 'recovery/final-status.json'


def wait_for_service(unit):
    while True:
        state = subprocess.check_output(['systemctl', 'show', unit, '-p', 'ActiveState',
                                         '--value'], text=True).strip()
        if state in ['active', 'activating', 'deactivating']:
            time.sleep(30)
            continue
        if state == 'failed':
            raise RuntimeError(unit + ' needs attention; retained copies are intact')
        return


def main():
    state = {'phase': 'waiting_for_import_recovery', 'complete': False}
    save(STATE, state)
    try:
        wait_for_service('archivum-storytold-recovery.service')
        progress = json.loads((BASE / 'recovery/import-recovery.json').read_text())
        if not progress.get('finished'):
            raise RuntimeError('The import recovery report is incomplete')
        state['phase'] = 'waiting_for_release_files'
        save(STATE, state)
        wait_for_service('archivum-release-recovery.service')
        releases = json.loads((BASE / 'recovery/release-recovery.json').read_text())
        if not releases.get('finished') or releases.get('errors'):
            raise RuntimeError('Release-byte verification is incomplete')
        state['phase'] = 'refreshing_release_snapshots'
        save(STATE, state)
        # Existing verified recoveries are skipped. Cadcraft, Deckcraft and
        # Gridcraft need fresh snapshots to include all inventoried releases.
        subprocess.run(['/usr/bin/python3', '-u', str(SCRIPTS / 'recover_storytold.py')], check=True)
        state['phase'] = 'auditing_all_repositories'
        save(STATE, state)
        report_path = BASE / 'recovery/verification-report.json'
        save(report_path, {'finished': False, 'repositories': {}})
        subprocess.run(['/usr/bin/python3', '-u', str(SCRIPTS / 'verify_storytold.py'), '--reviews'], check=False)
        report = json.loads(report_path.read_text())
        expected = json.loads((BASE / 'archive-report.json').read_text())['selected']
        if not report.get('finished') or set(report['repositories']) != set(expected):
            raise RuntimeError('Final verification did not cover the full repository inventory')
        # GitHub may advance while the lengthy metadata/release audit runs.
        # Retain displaced tips and refresh only repositories with Git gaps.
        config = tomllib.loads(Path('/home/vertis/.config/archivum/storytold.toml').read_text())['gitea']
        token = github_token()
        for name, result in list(report['repositories'].items()):
            if 'git_refs' not in result.get('gaps', []):
                continue
            print('Refreshing advanced Git refs:', name, flush=True)
            source_dir = snapshot_directory(name)
            source = snapshot(name, token, source_dir, reviews=True)
            repo = api(config, 'repos/' + name)
            if repo['id'] != result['destination_id']:
                raise ValueError('Audited repository identity changed')
            sync_git(name, source['repository'], config,
                     BASE / 'recovery/git-cache' / (name.split('/')[1] + '.git'), repo,
                     token, 'final-audit-' + str(time.time_ns()))
            report['repositories'][name] = verify(name, name, source, config, source_dir, True)
            save(report_path, report)
        if not all(row.get('verified') for row in report['repositories'].values()):
            raise RuntimeError('Final verification found preservation gaps')
        state.update(phase='complete', complete=True, repositories=len(expected),
                     release_assets=len(releases['assets']), release_bytes=releases['verified_bytes'])
        save(STATE, state)
        print(json.dumps(state), flush=True)
    except Exception as error:
        state.update(phase='needs_attention', error=str(error))
        save(STATE, state)
        raise


if __name__ == '__main__':
    main()

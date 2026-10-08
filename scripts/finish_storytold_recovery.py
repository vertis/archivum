#!/usr/bin/env python3
"""Finish newly published releases and audit all repositories after recovery."""
import json
from pathlib import Path
import subprocess
import time

from recover_release_assets import BASE, save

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
        subprocess.run(['/usr/bin/python3', '-u', str(SCRIPTS / 'verify_storytold.py'), '--reviews'], check=True)
        report = json.loads((BASE / 'recovery/verification-report.json').read_text())
        expected = json.loads((BASE / 'archive-report.json').read_text())['selected']
        if not report.get('finished') or set(report['repositories']) != set(expected):
            raise RuntimeError('Final verification did not cover the full repository inventory')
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

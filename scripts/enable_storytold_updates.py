#!/usr/bin/env python3
"""Include Storytold in recurring Git updates after its complete recovery audit."""
import copy
import json
import os
from pathlib import Path
import re
import shutil
import time
import tomllib

from recover_release_assets import BASE, save


def enable(config_path):
    original = config_path.read_text()
    before = tomllib.loads(original)
    expected = copy.deepcopy(before)
    if not any(n.lower() == 'storytold' for n in expected['organizations']):
        expected['organizations'].append('storytold')
    expected['sync']['defer_owners'] = [n for n in expected['sync'].get('defer_owners', [])
                                       if n.lower() != 'storytold']
    if expected == before:
        return None
    updated = re.sub(r'(?m)^organizations\s*=.*$',
                     lambda _: 'organizations = ' + json.dumps(expected['organizations']), original, count=1)
    updated = re.sub(r'(?m)^defer_owners\s*=.*$',
                     lambda _: 'defer_owners = ' + json.dumps(expected['sync']['defer_owners']), updated, count=1)
    if tomllib.loads(updated) != expected:
        raise ValueError('Configuration layout changed; existing configuration left intact')
    info = config_path.stat()
    backup = config_path.with_name(config_path.name + '.before-storytold-' + str(time.time_ns()))
    shutil.copy2(config_path, backup)
    os.chmod(backup, 0o600)
    os.chown(backup, info.st_uid, info.st_gid)
    temporary = config_path.with_name(config_path.name + '.storytold-new')
    with temporary.open('x') as stream:
        os.fchmod(stream.fileno(), 0o600)
        os.fchown(stream.fileno(), info.st_uid, info.st_gid)
        stream.write(updated)
        stream.flush()
        os.fsync(stream.fileno())
    temporary.replace(config_path)
    return str(backup)


def main():
    os.umask(0o077)
    state = json.loads((BASE / 'recovery/final-status.json').read_text())
    report = json.loads((BASE / 'recovery/verification-report.json').read_text())
    expected = json.loads((BASE / 'archive-report.json').read_text())['selected']
    if (not state.get('complete') or not report.get('finished') or
            set(report['repositories']) != set(expected) or
            not all(r.get('verified') for r in report['repositories'].values())):
        raise ValueError('The whole Storytold recovery audit must pass first')
    backup = enable(Path('/home/vertis/.config/archivum/selected.toml'))
    save(BASE / 'recovery/recurring-updates-enabled.json', {
        'enabled': True, 'enabled_at_unix': int(time.time()), 'configuration_backup': backup,
        'starts_with': 'next newly discovered full inventory',
        'coverage': 'Git refs/history and Git LFS; metadata snapshots retained separately'})
    print('Storytold included in future recurring Git/LFS inventories', flush=True)


if __name__ == '__main__':
    main()

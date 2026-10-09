#!/usr/bin/env python3
"""Recover incomplete Gitea imports into separately verified snapshots."""
import json
from pathlib import Path
import subprocess
import time
import tomllib
import urllib.error
import urllib.request

from recover_release_assets import BASE, get, save
from selected_git import valid_name
from verify_storytold import snapshot, snapshot_directory, verify

STATE = BASE / 'recovery/import-recovery.json'
ORIGINALS = {'storytold/storyteller-bevy': 587, 'storytold/artcraft': 564,
             'storytold/cadcraft': 553, 'storytold/deckcraft': 570, 'storytold/gridcraft': 575}
SUFFIX = '-recovered-20261008'


def recovery_targets():
    targets = dict(ORIGINALS)
    plan_file = BASE / 'recovery/additional-recovery.json'
    if plan_file.exists():
        selected = json.loads((BASE / 'archive-report.json').read_text())['selected']
        for name, row in json.loads(plan_file.read_text())['repositories'].items():
            valid_name(name)
            identity = row['destination_id']
            if name not in selected or not name.startswith('storytold/') or type(identity) is not int or identity <= 0:
                raise ValueError('Invalid additional recovery target')
            if name in targets and targets[name] != identity:
                raise ValueError('Original recovery identity changed')
            targets[name] = identity
    return targets


def api(config, endpoint, payload=None, method='GET', missing=False):
    request = urllib.request.Request(config['url'] + '/api/v1/' + endpoint,
        headers={'Authorization': 'token ' + config['token'], 'Content-Type': 'application/json'},
        method=method, data=None if payload is None else json.dumps(payload).encode())
    try:
        with urllib.request.urlopen(request, timeout=21600) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        if missing and error.code == 404:
            return None
        # Migration errors can echo credential URLs; never print their body.
        raise RuntimeError(f'Gitea {method} {endpoint}: HTTP {error.code}') from None


def publish(config, name, expected_id):
    original_id = recovery_targets()[name]
    old_name = name + '-partial-20261008'
    canonical = api(config, 'repos/' + name, missing=True)
    if canonical and canonical['id'] == expected_id:
        return
    if canonical:
        if canonical['id'] != original_id:
            raise ValueError('Canonical repository changed; refusing to rename it')
        if api(config, 'repos/' + old_name, missing=True):
            raise ValueError('Partial-copy name is already occupied')
        api(config, 'repos/' + name, {'name': old_name.split('/')[1]}, 'PATCH')
    else:
        original = api(config, 'repos/' + old_name, missing=True)
        if not original or original['id'] != original_id:
            raise ValueError('Original partial copy is missing')
    candidate = api(config, 'repos/' + name + SUFFIX)
    if candidate['id'] != expected_id:
        raise ValueError('Recovery candidate identity changed')
    api(config, 'repos/' + name + SUFFIX, {'name': name.split('/')[1]}, 'PATCH')


def record_complete(name, destination_id, source):
    main_report = json.loads((BASE / 'archive-report.json').read_text())
    main_report['repositories'][name] = {
        'status': 'complete', 'destination_id': destination_id,
        'imported_at_unix': int(time.time()), 'source': source, 'error': None}
    save(BASE / 'archive-report.json', main_report)


def main():
    config = tomllib.loads(Path('/home/vertis/.config/archivum/storytold.toml').read_text())['gitea']
    version = api(config, 'version')['version']
    if 'archivum-recovery' not in version:
        raise ValueError('The verified recovery build is not running')
    token = subprocess.check_output(['sudo', '-u', 'vertis', 'env',
        'GH_CONFIG_DIR=/home/vertis/.config/archivum/github', 'gh', 'auth', 'token',
        '--hostname', 'github.com'], text=True).strip()
    state = json.loads(STATE.read_text()) if STATE.exists() else {'repositories': {}}
    state['finished'] = False
    save(STATE, state)
    for name in recovery_targets():
        entry = state['repositories'].setdefault(name, {})
        if entry.get('phase') == 'complete':
            canonical = api(config, 'repos/' + name)
            if canonical['id'] != entry['destination_id']:
                raise ValueError('Completed destination identity changed')
            continue
        print('Recovering:', name, flush=True)
        try:
            # A process may stop after the final rename but before saving the
            # completion checkpoint. Recognize the verified repository by ID.
            canonical = api(config, 'repos/' + name, missing=True)
            if canonical and canonical['id'] == entry.get('destination_id'):
                if not entry.get('verification', {}).get('verified'):
                    raise ValueError('Published destination has no verification checkpoint')
                source = json.loads((snapshot_directory(name) / 'repository.json').read_text())
                record_complete(name, canonical['id'], source)
                entry.update(phase='complete', error=None)
                save(STATE, state)
                continue
            if name != 'storytold/storyteller-bevy':
                entry['phase'] = 'waiting_for_verified_release_cache'
                save(STATE, state)
                while True:
                    file = BASE / 'recovery/release-recovery.json'
                    if file.exists():
                        releases = json.loads(file.read_text())
                        if releases['repositories'].get(name, {}).get('verified'):
                            break
                        if releases.get('finished'):
                            raise ValueError('Release recovery has unresolved errors for ' + name)
                    time.sleep(30)
            candidate_name = name + SUFFIX
            candidate = api(config, 'repos/' + candidate_name, missing=True)
            if candidate and candidate['id'] != entry.get('destination_id'):
                raise ValueError('Existing recovery candidate lacks a successful checkpoint')
            # Fresh imports must be compared with a contemporaneous source
            # snapshot: upstream titles/states may have changed since Oct 8.
            # Retain the original export and version the newer one separately.
            fresh = None
            if name not in ('storytold/artcraft', 'storytold/storyteller-bevy'):
                if not entry.get('source_directory'):
                    entry['source_directory'] = str(BASE / 'recovery/source-refresh' / str(time.time_ns()) / name)
                entry.update(phase='snapshotting_current_metadata', error=None)
                save(STATE, state)
                source_dir = snapshot_directory(name)
                print('Saving current source metadata:', name, flush=True)
                fresh = snapshot(name, token, source_dir, reviews=True)
            else:
                source_dir = snapshot_directory(name)
            if candidate is None:
                source = (fresh['repository'] if fresh is not None else
                          get('https://api.github.com/repos/' + name, token))
                entry['phase'] = 'importing'
                save(STATE, state)
                candidate = api(config, 'repos/migrate', {
                    'clone_addr': 'https://github.com/' + name + '.git',
                    'repo_owner': 'storytold', 'repo_name': candidate_name.split('/')[1],
                    'service': 'github', 'auth_token': token, 'private': True, 'mirror': False,
                    'issues': source['has_issues'], 'labels': True, 'milestones': True,
                    'pull_requests': True, 'releases': True, 'wiki': source['has_wiki'],
                    'lfs': True, 'description': source.get('description') or '',
                }, 'POST')
                entry.update(destination_id=candidate['id'], phase='imported')
                save(STATE, state)
            # Avoid competing writes with the independent metadata exporter.
            while True:
                report_file = BASE / 'recovery/snapshot-report.json'
                if report_file.exists():
                    report = json.loads(report_file.read_text())
                    if report.get('repositories', {}).get(name, {}).get('snapshotted'):
                        break
                    if report.get('finished'):
                        raise ValueError('Source metadata export is incomplete')
                entry['phase'] = 'waiting_for_source_metadata'
                save(STATE, state)
                time.sleep(30)
            entry['phase'] = 'verifying'
            save(STATE, state)
            source = snapshot(name, token, source_dir, reviews=True)
            result = verify(name, candidate_name, source, config, source_dir, True)
            save(BASE / 'recovery' / (name.split('/')[1] + '-verification.json'), result)
            if not result['verified']:
                raise ValueError('Independent verification found gaps: ' + ', '.join(result['gaps']))
            entry['phase'] = 'publishing_verified_snapshot'
            entry['verification'] = result
            save(STATE, state)
            publish(config, name, candidate['id'])
            record_complete(name, candidate['id'], source['repository'])
            entry.update(phase='complete', verification=result, error=None)
            save(STATE, state)
            print('Verified and published:', name, flush=True)
        except Exception as error:
            entry.update(phase='failed', error=str(error))
            save(STATE, state)
            raise
    main_report = json.loads((BASE / 'archive-report.json').read_text())
    tail = json.loads((BASE / 'recovery-tail/archive-report.json').read_text())
    for name, row in tail['repositories'].items():
        actual = api(config, 'repos/' + name)
        current = main_report['repositories'].get(name, {})
        if current.get('status') == 'complete' and current.get('destination_id') == actual['id']:
            continue
        if row['status'] != 'complete' or row['destination_id'] != actual['id']:
            raise ValueError('Tail import checkpoint does not match the destination')
        main_report['repositories'][name] = row
    main_report['finished'] = all(main_report['repositories'].get(n, {}).get('status') == 'complete'
                                  for n in main_report['selected'])
    save(BASE / 'archive-report.json', main_report)
    state['finished'] = True
    save(STATE, state)


if __name__ == '__main__':
    main()

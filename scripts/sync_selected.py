#!/usr/bin/env python3
"""Refresh configured GitHub repositories and stars while retaining old Git refs."""
import argparse
import collections
import datetime
import fcntl
import json
import os
from pathlib import Path
import shutil
import subprocess
import time
import tomllib

from recover_release_assets import get, pages, save
from selected_git import destination, sync_git, valid_name


def github_token():
    command = ['env', 'GH_CONFIG_DIR=/home/vertis/.config/archivum/github',
               'gh', 'auth', 'token', '--hostname', 'github.com']
    if os.getuid() == 0:
        command = ['sudo', '-u', 'vertis', *command]
    return subprocess.check_output(command, text=True, stderr=subprocess.PIPE).strip()


def discover(config, token):
    selected, reasons, errors = {}, {}, []

    def add(rows, reason):
        for row in rows:
            name = valid_name(row['full_name'])
            key = name.lower()
            selected[key] = row
            reasons.setdefault(key, set()).add(reason)

    requests = [('starred', 'https://api.github.com/user/starred')] if config.get('include_starred') else []
    requests += [('organization:' + owner, 'https://api.github.com/orgs/' + owner + '/repos')
                 for owner in config.get('organizations', [])]
    requests += [('user:' + owner, 'https://api.github.com/users/' + owner + '/repos')
                 for owner in config.get('users', [])]
    for reason, url in requests:
        try:
            add(pages(url, token), reason)
            print('Discovered', reason, flush=True)
        except Exception as error:
            errors.append({'selection': reason, 'error': str(error)})
    for name in config.get('repositories', []):
        try:
            add([get('https://api.github.com/repos/' + valid_name(name), token)], 'explicit')
        except Exception as error:
            errors.append({'selection': name, 'error': str(error)})
    return selected, {n: sorted(v) for n, v in reasons.items()}, errors


def resume_state(root, identity):
    report_file, inventory_file = root / 'sync-report.json', root / 'inventory.json'
    if not report_file.exists() or not inventory_file.exists():
        return None
    report = json.loads(report_file.read_text())
    if report.get('finished') or report.get('phase') != 'updating':
        return None
    inventory = json.loads(inventory_file.read_text())
    if (inventory['github_user'].lower() != identity.lower() or
            set(report['selected']) != set(inventory['repositories'])):
        raise ValueError('Unfinished run does not match its saved inventory and GitHub identity')
    for entry in report['repositories'].values():
        if entry.get('status') == 'running':
            entry['status'] = 'interrupted'
    report.pop('stopped_early', None)
    return report, inventory


def pending_names(selected, reasons, report):
    states = report.get('repositories', {})
    return sorted((n for n in selected if states.get(n, {}).get('status') != 'verified'),
                  key=lambda n: (states.get(n, {}).get('status') not in ('failed', 'running', 'interrupted'),
                                 'starred' not in reasons[n], n))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', type=Path, required=True)
    parser.add_argument('--repository', action='append', help='Limit an explicitly requested check')
    parser.add_argument('--inventory-only', action='store_true')
    parser.add_argument('--resume', action='store_true', help='Continue an unfinished inventory')
    args = parser.parse_args()
    os.umask(0o077)
    config = tomllib.loads(args.config.read_text())
    root = Path(config['output_dir'])
    root.mkdir(parents=True, exist_ok=True)
    with (root / 'sync.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        stamp = datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
        run_dir = root / 'runs' / stamp
        run_dir.mkdir(parents=True)
        report_name = ('inventory-report.json' if args.inventory_only else
                       'smoke-report.json' if args.repository else 'sync-report.json')
        report_path = root / report_name
        starting = {'started_at': stamp, 'finished': False, 'phase': 'discovering',
                    'selected': [], 'repositories': {}}
        try:
            token = github_token()
            identity = get('https://api.github.com/user', token)['login']
            if identity.lower() != config['sync']['github_user'].lower():
                raise ValueError('GitHub identity does not match the configured star owner')
        except Exception as error:
            starting.update(phase='failed', error=str(error))
            # A temporary authentication outage must not erase resumable work.
            save(root / 'resume-error.json' if args.resume else report_path, starting)
            save(run_dir / 'report.json', starting)
            raise
        resumed = resume_state(root, identity) if args.resume and not (args.repository or args.inventory_only) else None
        if resumed:
            starting, inventory = resumed
            stamp = starting['started_at']
            run_dir = root / 'runs' / stamp
            run_dir.mkdir(parents=True, exist_ok=True)
            selected = inventory['repositories']
            reasons = inventory['selection_reasons']
            discovery_errors = inventory['errors']
            print('Resuming saved inventory:', stamp, flush=True)
        elif args.repository:
            rows = [get('https://api.github.com/repos/' + valid_name(n), token) for n in args.repository]
            selected = {r['full_name'].lower(): r for r in rows}
            reasons = {n: ['explicit-check'] for n in selected}
            discovery_errors = []
        else:
            selected, reasons, discovery_errors = discover(config, token)
        inventory = {'github_user': identity, 'repositories': selected,
                     'selection_reasons': reasons, 'errors': discovery_errors}
        save(run_dir / 'inventory.json', inventory)
        if not args.repository:
            save(root / 'inventory.json', inventory)
        print('Selected', len(selected), 'repositories; discovery errors:', len(discovery_errors), flush=True)
        if args.inventory_only:
            starting.update(phase='inventoried', finished=True, selected=list(selected),
                            discovery_errors=discovery_errors)
            save(report_path, starting)
            save(run_dir / 'report.json', starting)
            return
        report = starting if resumed else {'started_at': stamp, 'finished': False, 'phase': 'updating', 'selected': list(selected),
                  'discovery_errors': discovery_errors, 'repositories': {},
                  'coverage': 'Git refs/history and Git LFS; not GitHub issues, reviews or releases'}
        previous_path = root / 'last-success.json'
        previous = json.loads(previous_path.read_text()) if previous_path.exists() else {}

        def write():
            report['counts'] = dict(collections.Counter(r['status'] for r in report['repositories'].values()))
            save(report_path, report)
            save(run_dir / 'report.json', report)

        write()
        # Stars are usually the user's most active selection. Continue through
        # individual errors so a removed repository cannot block the whole set.
        names = pending_names(selected, reasons, report)
        for index, key in enumerate(names, 1):
            source = selected[key]
            name = source['full_name']
            report['current'] = name
            write()
            print(f'[{index}/{len(names)}] {name}', flush=True)
            entry = {'status': 'running', 'selection_reasons': reasons[key]}
            try:
                free = shutil.disk_usage(root).free
                if free < config['sync'].get('min_free_gib', 100) * 1024**3:
                    raise OSError('Disk reserve reached; stopping before the next repository')
                if name.split('/')[0].lower() in config['sync'].get('defer_owners', []):
                    entry.update(status='deferred', reason='Managed by the separate metadata recovery job')
                else:
                    repo = destination(config['gitea'], name, previous.get(key, {}))
                    entry['destination_id'] = repo['id']
                    report['repositories'][key] = entry
                    write()
                    attempt_stamp = datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
                    proof = sync_git(name, source, config['gitea'],
                                     root / 'repos' / (key + '.git'), repo, token, attempt_stamp)
                    entry.update(proof, status='verified', verified_at_unix=int(time.time()))
                    previous[key] = entry.copy()
                    save(previous_path, previous)
                print(name, entry['status'], flush=True)
            except OSError as error:
                entry.update(status='failed', error=str(error))
                report['repositories'][key] = entry
                report['stopped_early'] = True
                write()
                raise
            except Exception as error:
                entry.update(status='failed', error=str(error))
                print('FAILED', name, str(error), flush=True)
            report['repositories'][key] = entry
            write()
        report.update(finished=True, phase='finished', finished_at_unix=int(time.time()), current=None)
        write()
        print(json.dumps(report['counts']), flush=True)
        if discovery_errors or report['counts'].get('failed'):
            raise SystemExit(1)


if __name__ == '__main__':
    main()

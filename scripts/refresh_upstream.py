#!/usr/bin/env python3
"""Refresh the personal Gitea upstream view independently of Git transfers."""
import argparse
import collections
import concurrent.futures
import fcntl
import json
import os
from pathlib import Path
import time
import tomllib

from recover_release_assets import save
from local_catalog import include_local_repositories, saved_baseline
from selected_git import DATA, api, valid_name
from sync_selected import github_token
from upstream_catalog import GitHub, SourceUnavailable, event_row, head, original_sources, repository_row, utc_timestamp

STATE = Path('/home/vertis/.local/share/archivum')


def read(path, default):
    return json.loads(path.read_text()) if path.exists() else default


def local_repositories(config):
    result = {}
    for page in range(1, 1001):
        rows = api(config, f'repos/search?limit=50&page={page}')['data']
        result.update((row['full_name'].lower(), row) for row in rows)
        if len(rows) < 50:
            return result
    raise RuntimeError('Gitea pagination did not terminate')


def collect(config, root, output):
    previous, local, baseline_cache = refresh_local(config, root, output)
    github = GitHub(github_token())
    identity = github.request('/user')['login']
    if identity.lower() != config['sync']['github_user'].lower():
        raise ValueError('GitHub identity does not match configured star owner')
    previous_rows = {row['name'].lower(): row for row in previous.get('repositories', []) if row['provider'] == 'GitHub'}
    cached = read(root / 'source-cache.json', {})
    original = original_sources(DATA / 'archivum-import/mirror-elmo')
    inventory = read(Path(config['output_dir']) / 'inventory.json', {}).get('repositories', {})
    success = read(Path(config['output_dir']) / 'last-success.json', {})
    rows, stars, errors = {}, {}, []

    def add(items):
        for item in items:
            rows[valid_name(item['full_name']).lower()] = item

    stars_complete = False
    try:
        starred = github.pages('/user/starred', accept='application/vnd.github.star+json')
        add(item['repo'] for item in starred)
        stars = {item['repo']['full_name'].lower(): item['starred_at'] for item in starred}
        stars_complete = True
    except Exception as error:
        errors.append('Stars: ' + str(error))
        stars = {r['name'].lower(): r.get('starred_at', '') for r in previous.get('repositories', []) if r.get('starred')}

    organizations = set(config.get('organizations', []))
    organizations.update(item['source_name'].split('/')[0] for item in original.values())
    if (STATE / 'storytold/archive-report.json').exists():
        organizations.add('storytold')
    organizations = set({owner.lower(): owner for owner in sorted(organizations)}.values())
    for owner in sorted(organizations, key=str.lower):
        valid_name(owner + '/validation')
        try:
            add(github.pages('/orgs/' + owner + '/repos?type=all'))
            print('Upstream organization:', owner, flush=True)
        except Exception as error:
            errors.append(owner + ': ' + str(error))
    for owner in config.get('users', []):
        valid_name(owner + '/validation')
        try:
            add(github.pages('/users/' + owner + '/repos?type=owner'))
        except Exception as error:
            errors.append(owner + ': ' + str(error))

    known = set(original) | set(inventory) | set(cached)
    known.update(valid_name(name).lower() for name in config.get('repositories', []))
    unavailable = set()
    renamed = {}
    for name in sorted(known - set(rows)):
        try:
            item = github.request('/repos/' + valid_name(name))
            add([item])
            if item['full_name'].lower() != name:
                renamed[item['full_name'].lower()] = name
        except SourceUnavailable:
            unavailable.add(name)
        except Exception as error:
            errors.append(name + ': ' + str(error))
            unavailable.add(name)
        if name in unavailable:
            old = cached.get(name) or inventory.get(name)
            if old:
                rows[name] = old
            else:
                rows[name] = {'id': '', 'full_name': name, 'description': 'Preserved mirror-elmo source',
                              'default_branch': '', 'owner': {'type': 'Organization'}}

    save(root / 'source-cache.json', rows)
    tips = {}
    available = sorted(set(rows) - unavailable)
    for offset in range(0, len(available), 25):
        names = available[offset:offset + 25]
        try:
            tips.update(github.heads(names))
        except Exception as error:
            errors.append(f'Branch heads {offset + 1}-{offset + len(names)}: {error}')
        if offset % 250 == 0:
            print('Upstream branch heads:', min(offset + 25, len(available)), '/', len(available), flush=True)

    def assemble(key):
        source = rows[key]
        old_key = renamed.get(key, key)
        origin = original.get(old_key, {})
        destination = local.get(key) or local.get(origin.get('archive_name', old_key).lower())
        baseline = baseline_cache.get(old_key, {})
        if not baseline and origin:
            # The cleaned view shares the immutable original objects and omits AppleDouble files.
            path = Path(origin['baseline_path'])
            clean = DATA / 'archivum-import/git-view' / path.parent.name / path.name
            baseline = head(clean)
            baseline_cache[old_key] = baseline
        actual = head(DATA / 'git/repositories' / (destination['full_name'].lower() + '.git'),
                      source.get('default_branch')) if destination else {}
        if not baseline and destination:
            baseline = saved_baseline(baseline_cache, destination['id'], actual)
        row = repository_row(source, stars.get(key, stars.get(old_key, '')), destination,
                             baseline, actual, tips.get(key), success.get(old_key, {}),
                             previous_rows.get(key) or previous_rows.get(old_key))
        row['owner_type'] = source.get('owner', {}).get('type', '')
        row['baseline_source'] = 'mirror-elmo import' if origin else 'Local archive'
        if key in unavailable:
            row['status'] = 'unavailable'
        return row

    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        repositories = list(pool.map(assemble, sorted(rows)))
    repositories = include_local_repositories(repositories, local, config['gitea']['url'], DATA, baseline_cache)
    save(root / 'baseline-heads.json', baseline_cache)
    events = read(root / 'activity-history.json', {})
    events.update((event['id'], event) for event in previous.get('events', []))
    raw_events = read(root / 'provider-events.json', {})
    event_sources = ['/orgs/' + owner + '/events' for owner in organizations]
    event_sources.append('/users/' + identity + '/received_events')
    for path in event_sources:
        try:
            for page in range(1, 4):
                batch = github.request(path + f'?per_page=100&page={page}')
                for raw in batch:
                    event = event_row(raw)
                    if event and event['name'].lower() in rows:
                        events[event['id']] = event
                        raw_events[event['id']] = raw
                if len(batch) < 100:
                    break
        except Exception as error:
            errors.append('Activity ' + path + ': ' + str(error))
    save(root / 'provider-events.json', raw_events)
    for row in repositories:
        if row['head_oid'] and row['committed_at']:
            key = 'github:commit:' + row['name'].lower() + ':' + row['head_oid']
            events[key] = {'id': key, 'provider': 'GitHub', 'name': row['name'], 'kind': 'Commit',
                'actor': row['commit_author'], 'title': row['commit_title'], 'body': row['commit_body'],
                'url': row['url'] + '/commit/' + row['head_oid'], 'created_at': row['committed_at']}
        if row['starred_at']:
            key = 'github:star:' + row['name'].lower() + ':' + row['starred_at']
            events[key] = {'id': key, 'provider': 'GitHub', 'name': row['name'], 'kind': 'Star',
                'actor': identity, 'title': 'Starred repository', 'url': row['url'],
                'created_at': row['starred_at']}
    save(root / 'activity-history.json', events)
    result = {'schema_version': 1, 'generated_at': utc_timestamp(time.time()), 'account': identity,
        'complete': not errors, 'stars_complete': stars_complete, 'errors': errors,
        'organizations': sorted(organizations, key=str.lower), 'repositories': repositories,
        'events': sorted((e for e in events.values() if e['name'].lower() in rows),
                         key=lambda e: e['created_at'], reverse=True)[:3000],
        'coverage': 'All local repositories plus tracked upstream sources, current default-branch commits, your stars, and recent provider events. Untracked sources are labelled. Git/LFS verification is separate.'}
    save(output, result)
    output.chmod(0o640)
    if os.getuid() == 0:
        os.chown(output, 1000, 1000)
    save(root / 'refresh-status.json', {'finished': True, 'generated_at': result['generated_at'],
        'repositories': len(repositories), 'counts': dict(collections.Counter(r['status'] for r in repositories)),
        'errors': errors})
    print(json.dumps({'repositories': len(repositories), 'stars': len(stars), 'errors': len(errors)}), flush=True)


def refresh_local(config, root, output):
    previous = read(output, {'schema_version': 1, 'complete': False,
                            'errors': ['Upstream data has not been collected yet.']})
    local = local_repositories(config['gitea'])
    baseline_cache = read(root / 'baseline-heads.json', {})
    previous['repositories'] = include_local_repositories(previous.get('repositories', []), local,
        config['gitea']['url'], DATA, baseline_cache)
    previous['local_generated_at'] = utc_timestamp(time.time())
    save(root / 'baseline-heads.json', baseline_cache)
    save(output, previous)
    output.chmod(0o640)
    if os.getuid() == 0:
        os.chown(output, 1000, 1000)
    print(json.dumps({'local_repositories': len(local), 'catalog_repositories': len(previous['repositories'])}), flush=True)
    return previous, local, baseline_cache


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', type=Path, required=True)
    parser.add_argument('--output', type=Path, default=DATA / 'gitea/archivum/upstream.json')
    parser.add_argument('--local-only', action='store_true', help='Reconcile every local repository without contacting upstream providers')
    args = parser.parse_args()
    os.umask(0o077)
    root = STATE / 'upstream'
    root.mkdir(parents=True, exist_ok=True)
    args.output.parent.mkdir(mode=0o750, parents=True, exist_ok=True)
    if os.getuid() == 0:
        os.chown(args.output.parent, 1000, 1000)
    with (root / 'refresh.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            refresh = refresh_local if args.local_only else collect
            refresh(tomllib.loads(args.config.read_text()), root, args.output)
        except Exception as error:
            save(root / 'refresh-status.json', {'finished': False, 'attempted_at': utc_timestamp(time.time()),
                                              'error': str(error)})
            raise


if __name__ == '__main__':
    main()

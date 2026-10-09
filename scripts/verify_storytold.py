#!/usr/bin/env python3
"""Save GitHub metadata and independently audit Storytold's Gitea snapshots."""
import argparse
import collections
import concurrent.futures
import datetime
import json
from pathlib import Path
import subprocess
import tomllib

from recover_release_assets import BASE, DATA, get, pages, save, digest


def snapshot_directory(name):
    state_file = BASE / 'recovery/import-recovery.json'
    state = json.loads(state_file.read_text()) if state_file.exists() else {}
    selected = state.get('repositories', {}).get(name, {}).get('source_directory')
    directory = Path(selected) if selected else BASE / 'recovery/source' / name
    if not directory.resolve().is_relative_to((BASE / 'recovery').resolve()):
        raise ValueError('Source snapshot must stay inside the recovery directory')
    return directory


def git(path, *args):
    return subprocess.check_output(['git', '-c', 'safe.directory=' + str(path),
        '--git-dir', str(path), *args], text=True, stderr=subprocess.PIPE, timeout=3600)


def timestamp(value):
    return datetime.datetime.fromisoformat(value.replace('Z', '+00:00')).timestamp() if value else None


def record_key(row):
    return (row.get('body') or '', timestamp(row.get('created_at') or row.get('submitted_at')))


def difference(source, target):
    """Count missing content/timestamp pairs without discarding duplicate comments."""
    return sum((collections.Counter(map(record_key, source)) -
                collections.Counter(map(record_key, target))).values())


def snapshot(name, token, directory, reviews=False):
    result = {}
    for key, endpoint in [('repository', ''), ('issues', '/issues?state=all'),
                          ('pulls', '/pulls?state=all'), ('comments', '/issues/comments'),
                          ('review_comments', '/pulls/comments'), ('labels', '/labels'),
                          ('milestones', '/milestones?state=all'), ('releases', '/releases')]:
        file = directory / (key + '.json')
        if file.exists():
            result[key] = json.loads(file.read_text())
        else:
            url = 'https://api.github.com/repos/' + name + endpoint
            result[key] = get(url, token) if not endpoint else pages(url, token)
            save(file, result[key])
    if reviews:
        def one(pr):
            file = directory / 'reviews' / (str(pr['number']) + '.json')
            if not file.exists():
                save(file, pages(f'https://api.github.com/repos/{name}/pulls/{pr["number"]}/reviews', token))
            return str(pr['number']), json.loads(file.read_text())
        with concurrent.futures.ThreadPoolExecutor(max_workers=3) as executor:
            result['reviews'] = dict(executor.map(one, result['pulls']))
    return result


def verify(name, destination, source, config, directory, check_reviews):
    print('Checking Git and LFS:', destination, flush=True)
    api = config['url'] + '/api/v1/repos/' + destination
    target = get(api, config['token'])
    if not target['private'] or target['mirror']:
        raise ValueError('Destination must be a private preservation snapshot')
    result = {'destination': destination, 'destination_id': target['id'], 'gaps': []}
    path = DATA / 'git/repositories' / (destination.lower() + '.git')
    upstream = subprocess.check_output(['git', 'ls-remote', '--refs',
        'https://github.com/' + name + '.git'], text=True, stderr=subprocess.PIPE, timeout=180)
    source_refs = {ref: oid for oid, ref in (line.split() for line in upstream.splitlines())}
    local_refs = dict(line.split(' ', 1)[::-1] for line in
                     git(path, 'for-each-ref', '--format=%(objectname) %(refname)').splitlines())
    save(directory / 'source-refs.json', source_refs)
    missing = [ref for ref, oid in source_refs.items() if local_refs.get(ref) != oid]
    result.update(refs=len(source_refs), missing_refs=missing)
    if missing:
        result['gaps'].append('git_refs')
    git(path, 'fsck', '--full')
    result['git_fsck'] = True
    lfs_oids = {line.split()[0] for line in git(path, 'lfs', 'ls-files', '--all', '--long').splitlines()}
    lfs_missing = []
    for oid in lfs_oids:
        file = DATA / 'git/lfs' / oid[:2] / oid[2:4] / oid[4:]
        if not file.is_file() or digest(file) != oid:
            lfs_missing.append(oid)
    result.update(lfs_objects=len(lfs_oids), missing_lfs=lfs_missing)
    if lfs_missing:
        result['gaps'].append('lfs')
    print('Checking issues and comments:', destination, flush=True)
    issues = pages(api + '/issues?state=all&type=issues', config['token'])
    pulls = pages(api + '/pulls?state=all', config['token'])
    comments = pages(api + '/issues/comments', config['token'])
    combined = {r['number']: r for r in issues + pulls}
    existing_pulls = {pr['number'] for pr in pulls}
    missing_pulls = sorted(pr['number'] for pr in source['pulls'] if pr['number'] not in existing_pulls)
    missing_issues = []
    source_items = {row['number']: row for row in source['issues'] + source['pulls']}
    for row in source_items.values():
        other = combined.get(row['number'])
        if (not other or row['title'] != other['title'] or
                (row.get('body') or '') != (other.get('body') or '') or row['state'] != other['state']):
            missing_issues.append(row['number'])
    result.update(issues=len(issues), pull_requests=len(pulls), comments=len(comments),
                  missing_or_changed_issues=missing_issues,
                  missing_pull_requests=missing_pulls,
                  missing_comments=difference(source['comments'], comments))
    if missing_issues or missing_pulls or result['missing_comments']:
        result['gaps'].append('issues_or_comments')
    for key in ['labels', 'milestones']:
        existing = pages(api + '/' + key + ('?state=all' if key == 'milestones' else ''), config['token'])
        field = 'title' if key == 'milestones' else 'name'
        missing_names = sorted({row[field] for row in source[key]} - {row[field] for row in existing})
        result['missing_' + key] = missing_names
        if missing_names:
            result['gaps'].append(key)
    print('Hashing release assets:', destination, flush=True)
    releases = pages(api + '/releases', config['token'])
    by_tag = {r['tag_name']: r for r in releases}
    missing_releases = [r['tag_name'] for r in source['releases'] if r['tag_name'] not in by_tag]
    verified_assets, missing_assets = [], []
    for release in source['releases']:
        target_assets = {a['name']: a for a in by_tag.get(release['tag_name'], {}).get('assets', [])}
        for asset in release['assets']:
            local = target_assets.get(asset['name'])
            if not local:
                missing_assets.append(asset['id'])
                continue
            uuid = local['uuid']
            file = DATA / 'gitea/attachments' / uuid[0] / uuid[1] / uuid
            if not file.is_file() or file.stat().st_size != asset['size']:
                missing_assets.append(asset['id'])
                continue
            sha = digest(file)
            if asset.get('digest') and asset['digest'] != 'sha256:' + sha:
                missing_assets.append(asset['id'])
                continue
            verified_assets.append({'id': asset['id'], 'bytes': asset['size'], 'sha256': sha,
                                    'github_digest': asset.get('digest')})
    result.update(releases=len(source['releases']), missing_releases=missing_releases,
                  assets=len(verified_assets), missing_assets=missing_assets)
    save(directory / 'verified-assets.json', verified_assets)
    if missing_releases or missing_assets:
        result['gaps'].append('release_assets')
    if check_reviews:
        print('Checking pull-request reviews:', destination, flush=True)
        def review(pr):
            n = pr['number']
            if n not in existing_pulls:
                # A missing PR is already an issue gap. Keep auditing the rest
                # instead of losing the entire report to its reviews HTTP 404.
                return str(n), [], []
            rows = pages(f'{api}/pulls/{n}/reviews', config['token'])
            actual_comments = []
            for row in rows:
                if row.get('comments_count', 0):
                    actual_comments.extend(pages(f'{api}/pulls/{n}/reviews/{row["id"]}/comments', config['token']))
            return str(n), rows, actual_comments
        with concurrent.futures.ThreadPoolExecutor(max_workers=3) as executor:
            actual = list(executor.map(review, source['pulls']))
        missing_reviews = sum(difference(source['reviews'][n], rows) for n, rows, _ in actual)
        all_comments = [c for _, _, rows in actual for c in rows]
        missing_review_comments = difference(source['review_comments'], all_comments)
        result.update(missing_reviews=missing_reviews, missing_review_comments=missing_review_comments,
                      reviews=sum(len(rows) for _, rows, _ in actual), review_comments=len(all_comments))
        save(directory / 'gitea-reviews.json', actual)
        if missing_reviews or missing_review_comments:
            result['gaps'].append('reviews')
    result['verified'] = not result['gaps']
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--snapshot-only', action='store_true')
    parser.add_argument('--repository', action='append')
    parser.add_argument('--destination-suffix', default='')
    parser.add_argument('--reviews', action='store_true')
    args = parser.parse_args()
    config = tomllib.loads(Path('/home/vertis/.config/archivum/storytold.toml').read_text())['gitea']
    token = subprocess.check_output(['sudo', '-u', 'vertis', 'env',
        'GH_CONFIG_DIR=/home/vertis/.config/archivum/github', 'gh', 'auth', 'token',
        '--hostname', 'github.com'], text=True).strip()
    names = args.repository or json.loads((BASE / 'archive-report.json').read_text())['selected']
    report = {'finished': False, 'repositories': {}}
    report_path = BASE / 'recovery' / ('snapshot-report.json' if args.snapshot_only else 'verification-report.json')
    for name in names:
        print('Snapshot and audit:', name, flush=True)
        directory = snapshot_directory(name)
        try:
            source = snapshot(name, token, directory, args.reviews)
            if args.snapshot_only:
                result = {'snapshotted': True, 'pull_requests': len(source['pulls']),
                          'reviews': sum(len(r) for r in source.get('reviews', {}).values())}
            else:
                result = verify(name, name + args.destination_suffix, source, config, directory, args.reviews)
            report['repositories'][name] = result
        except Exception as error:
            report['repositories'][name] = {'verified': False, 'error': str(error)}
            print('ERROR:', name, type(error).__name__, flush=True)
        save(report_path, report)
    report['finished'] = True
    save(report_path, report)
    if any(r.get('error') or r.get('verified') is False for r in report['repositories'].values()):
        raise SystemExit(1)


if __name__ == '__main__':
    main()

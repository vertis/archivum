#!/usr/bin/env python3
"""Recover GitHub release bytes that old Gitea imports replaced with URL text."""
import concurrent.futures
import hashlib
import http.client
import json
import os
from pathlib import Path
import shutil
import subprocess
import time
import tomllib
import urllib.error
import urllib.parse
import urllib.request

BASE = Path('/home/vertis/.local/share/archivum/storytold')
DATA = Path('/var/lib/docker/volumes/archivum_gitea/_data')
CACHE = DATA / 'archivum-recovery/assets'
BACKUP = DATA / 'archivum-recovery/replaced-attachments'


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(value, indent=2) + '\n')
    temporary.replace(path)


def get(url, token):
    for attempt in range(6):
        try:
            request = urllib.request.Request(url, headers={
                'Authorization': 'token ' + token, 'Accept': 'application/json',
                'User-Agent': 'archivum-recovery'})
            with urllib.request.urlopen(request, timeout=45) as response:
                return json.load(response)
        except urllib.error.HTTPError as error:
            if error.code not in (403, 429, 500, 502, 503, 504):
                raise RuntimeError(f'API HTTP {error.code}: {urllib.parse.urlsplit(url).path}') from None
            delay = min(3600, max(2 ** attempt, int(error.headers.get('Retry-After', '0'))))
            if error.headers.get('X-RateLimit-Remaining') == '0':
                delay = max(delay, int(error.headers.get('X-RateLimit-Reset', '0')) - time.time() + 2)
            time.sleep(max(1, delay))
        except (OSError, urllib.error.URLError, http.client.HTTPException):
            time.sleep(2 ** attempt)
    raise RuntimeError('API retries exhausted: ' + urllib.parse.urlsplit(url).path)


def pages(url, token):
    rows = []
    for page in range(1, 10001):
        sep = '&' if '?' in url else '?'
        batch = get(f'{url}{sep}per_page=50&limit=50&page={page}', token)
        if not isinstance(batch, list):
            raise ValueError('Expected a paginated list')
        rows.extend(batch)
        if len(batch) < 50:
            return rows
    raise RuntimeError('Pagination did not terminate')


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def validate_file(path, asset):
    if path.is_symlink() or not path.is_file() or path.stat().st_size != asset['size']:
        raise ValueError(f'Asset {asset["id"]}: byte count differs')
    sha = digest(path)
    expected = asset.get('digest')
    if expected and expected != 'sha256:' + sha:
        raise ValueError(f'Asset {asset["id"]}: GitHub digest differs')
    return sha


def download(asset):
    final = CACHE / str(asset['id'])
    if final.exists():
        return final, validate_file(final, asset)
    partial = final.with_suffix('.partial')
    if partial.is_symlink():
        raise ValueError('Refusing a symlink partial download')
    if asset['size'] == 0 and not partial.exists():
        partial.touch(mode=0o600)
    parsed = urllib.parse.urlsplit(asset['browser_download_url'])
    if parsed.scheme != 'https' or parsed.hostname != 'github.com':
        raise ValueError('Unexpected release download origin')
    for attempt in range(8):
        try:
            offset = partial.stat().st_size if partial.exists() else 0
            if offset > asset['size']:
                raise ValueError('Oversized partial download')
            if offset == asset['size']:
                sha = validate_file(partial, asset)
                partial.replace(final)
                return final, sha
            # The public download request carries no GitHub or Gitea credentials.
            url = asset['browser_download_url'] + '?archivum=' + str(time.time_ns())
            headers = {'User-Agent': 'archivum-recovery', 'Accept-Encoding': 'identity'}
            if offset:
                headers['Range'] = f'bytes={offset}-'
            with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=60) as response:
                if response.status == 206:
                    if not response.headers.get('Content-Range', '').startswith(f'bytes {offset}-'):
                        raise ValueError('Unexpected partial response offset')
                    mode = 'ab'
                elif response.status == 200:
                    mode = 'wb'
                else:
                    raise RuntimeError(f'Download HTTP {response.status}')
                with partial.open(mode) as stream:
                    shutil.copyfileobj(response, stream, 1024 * 1024)
                    stream.flush()
                    os.fsync(stream.fileno())
            sha = validate_file(partial, asset)
            partial.replace(final)
            return final, sha
        except (OSError, urllib.error.URLError, http.client.IncompleteRead, ValueError, RuntimeError) as error:
            if attempt == 7:
                raise RuntimeError(f'Asset {asset["id"]}: download or verification failed ({type(error).__name__})') from None
            # A complete file with a wrong digest cannot be resumed.
            if partial.exists() and partial.stat().st_size >= asset['size']:
                partial.replace(partial.with_name(partial.name + f'.rejected-{time.time_ns()}'))
            time.sleep(min(30, 2 ** attempt))


def install(cache, target, sha):
    """Retain previous bytes, then atomically install the verified same-volume file."""
    if target.is_symlink():
        raise ValueError('Refusing a symlink attachment')
    if target.exists() and target.stat().st_size == cache.stat().st_size and digest(target) == sha:
        return False
    if target.exists():
        old = BACKUP / target.name
        if old.exists() and digest(old) != digest(target):
            raise ValueError('An attachment changed after its recovery checkpoint')
        if not old.exists():
            os.link(target, old)
    target.parent.mkdir(parents=True, exist_ok=True)
    os.chown(cache, 1000, 1000)
    os.chmod(cache, 0o644)
    temporary = target.with_name(target.name + '.archivum-new')
    if temporary.exists():
        raise ValueError('Unresolved previous attachment installation')
    os.link(cache, temporary)
    temporary.replace(target)
    return True


def main():
    config = tomllib.loads(Path('/home/vertis/.config/archivum/storytold.toml').read_text())['gitea']
    github_token = subprocess.check_output([
        'sudo', '-u', 'vertis', 'env', 'GH_CONFIG_DIR=/home/vertis/.config/archivum/github',
        'gh', 'auth', 'token', '--hostname', 'github.com'], text=True).strip()
    for path in [CACHE.parent, CACHE, BACKUP]:
        path.mkdir(parents=True, exist_ok=True, mode=0o750)
        os.chown(path, 1000, 1000)
    names = json.loads((BASE / 'archive-report.json').read_text())['selected']
    # Preserve the largest, threatened repository first.
    names.sort(key=lambda name: (name != 'storytold/artcraft', name))
    report_path = BASE / 'recovery/release-recovery.json'
    report = {'finished': False, 'assets': {}, 'repositories': {}, 'errors': []}
    tasks = []
    for name in names:
        source = pages(f'https://api.github.com/repos/{name}/releases', github_token)
        save(BASE / 'recovery/source' / name / 'releases.json', source)
        destination = pages(f'{config["url"]}/api/v1/repos/{name}/releases', config['token'])
        by_tag = {release['tag_name']: release for release in destination}
        expected_ids = []
        for release in source:
            existing = {a['name']: a for a in by_tag.get(release['tag_name'], {}).get('assets', [])}
            for asset in release['assets']:
                expected_ids.append(str(asset['id']))
                local = existing.get(asset['name'])
                target = None
                if local and local['size'] == asset['size']:
                    uuid = local['uuid']
                    if len(uuid) != 36 or any(c not in '0123456789abcdef-' for c in uuid):
                        raise ValueError('Invalid attachment UUID')
                    target = DATA / 'gitea/attachments' / uuid[0] / uuid[1] / uuid
                # Upstream can publish new releases after the initial import.
                # Preserve their bytes too, then publish them after verification.
                asset['archivum_tag_name'] = release['tag_name']
                tasks.append((name, asset, target))
        report['repositories'][name] = {'asset_ids': expected_ids, 'verified': not expected_ids}
    report['expected_assets'] = len(tasks)
    report['expected_bytes'] = sum(asset['size'] for _, asset, _ in tasks)
    save(report_path, report)

    def recover(task):
        name, asset, target = task
        path, sha = download(asset)
        os.chown(path, 1000, 1000)
        os.chmod(path, 0o644)
        changed = install(path, target, sha) if target else False
        return str(asset['id']), {'repository': name, 'name': asset['name'], 'bytes': asset['size'],
                                 'sha256': sha, 'github_digest': asset.get('digest'),
                                 'tag_name': asset['archivum_tag_name'],
                                 'repaired': changed, 'cache': str(path), 'attachment': str(target)}

    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as executor:
        futures = {executor.submit(recover, task): task for task in tasks}
        for future in concurrent.futures.as_completed(futures):
            try:
                asset_id, entry = future.result()
                report['assets'][asset_id] = entry
                name = entry['repository']
                ids = report['repositories'][name]['asset_ids']
                report['repositories'][name]['verified'] = all(i in report['assets'] for i in ids)
                print(f'Verified {len(report["assets"])}/{len(tasks)}: {name}/{entry["name"]}', flush=True)
            except Exception as error:
                report['errors'].append(str(error))
                print('ERROR:', error, flush=True)
            save(report_path, report)
    os.sync()
    report.update(finished=True, verified_bytes=sum(a['bytes'] for a in report['assets'].values()))
    save(report_path, report)
    if report['errors']:
        raise SystemExit(1)


if __name__ == '__main__':
    main()

"""Git/Gitea operations for the recurring, non-pruning archive job."""
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import urllib.error
import urllib.request

DATA = Path('/var/lib/docker/volumes/archivum_gitea/_data')
HISTORY = 'refs/archivum/'
INCOMING = 'refs/archivum-incoming/'
DESTINATION = 'refs/archivum-destination/'


def valid_name(name):
    parts = name.split('/')
    if len(parts) != 2 or any(p in ['', '.', '..'] or not re.fullmatch(r'[\w.-]+', p, re.ASCII) for p in parts):
        raise ValueError('Invalid repository name')
    return name


def run(args, env=None, data=None, timeout=14400):
    process = subprocess.Popen(args, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE, text=True, start_new_session=True)
    try:
        stdout, stderr = process.communicate(data, timeout=timeout)
    except subprocess.TimeoutExpired:
        os.killpg(process.pid, signal.SIGKILL)
        process.communicate()
        raise RuntimeError('Command timed out: ' + args[0]) from None
    if process.returncode:
        # Credentials live only in the environment. Still scrub any URL printed
        # by Git/LFS before retaining diagnostics.
        error = re.sub(r'https?://\S+', '[URL]', stderr[-2500:])
        raise RuntimeError(f'{args[0]} exited {process.returncode}: {error.strip()}')
    return stdout


def auth_env(url, username, token):
    env = {k: v for k, v in os.environ.items() if not k.startswith(('GIT_CONFIG_', 'GIT_TRACE'))}
    auth = base64.b64encode((username + ':' + token).encode()).decode()
    env.update(GIT_TERMINAL_PROMPT='0', GCM_INTERACTIVE='never', GIT_LFS_SKIP_SMUDGE='1',
               GIT_CONFIG_COUNT='1', GIT_CONFIG_KEY_0='http.' + url.rstrip('/') + '/.extraHeader',
               GIT_CONFIG_VALUE_0='Authorization: Basic ' + auth)
    return env


def git(path, *args, env=None, data=None):
    return run(['git', '-c', 'safe.directory=' + str(path), '-c', 'core.hooksPath=/dev/null',
                '-c', 'gc.auto=0', '--git-dir', str(path), *args], env=env, data=data)


def refs(path):
    return dict(line.split(' ', 1)[::-1] for line in
                git(path, 'for-each-ref', '--format=%(objectname) %(refname)').splitlines())


def ordinary(rows):
    return {ref: oid for ref, oid in rows.items()
            if not ref.startswith((HISTORY, INCOMING, DESTINATION))}


def checkpoint(path, previous, incoming, stamp, origin):
    """Keep every displaced tip reachable before updating a destination ref."""
    commands = []
    conflicts = conflicting_refs(previous, incoming)
    for ref, oid in ordinary(previous).items():
        if ref in conflicts or (ref in incoming and incoming[ref] != oid):
            archived = f'{HISTORY}{stamp}/{origin}/{ref.removeprefix("refs/")}'
            commands.append(f'create {archived} {oid}')
    if commands:
        git(path, 'update-ref', '--stdin', data='\n'.join(commands) + '\n')
    return len(commands)


def conflicting_refs(previous, incoming):
    """Find old names that block an incoming parent or child ref name."""
    def parents(ref):
        parts = ref.split('/')
        return {'/'.join(parts[:i]) for i in range(2, len(parts))}
    incoming_names = set(incoming)
    incoming_parents = set().union(*(parents(ref) for ref in incoming_names)) if incoming_names else set()
    return {ref for ref in previous
            if ref in incoming_parents or parents(ref).intersection(incoming_names)}


def retained_refs(before, existing, incoming):
    result = dict(incoming)
    for rows in (existing, before):
        conflicts = conflicting_refs(rows, result)
        result.update({ref: oid for ref, oid in rows.items()
                       if ref not in result and ref not in conflicts})
    return result


def push_changed(path, target, rows, existing, env, batch_size=250):
    changed = [(ref, oid) for ref, oid in rows.items() if existing.get(ref) != oid]
    for offset in range(0, len(changed), batch_size):
        batch = changed[offset:offset + batch_size]
        print(f'Pushing refs {offset + 1}-{offset + len(batch)}/{len(changed)}', flush=True)
        git(path, 'push', '--atomic', target,
            *('+' + oid + ':' + ref for ref, oid in batch), env=env)


def promote(path, incoming):
    commands = [f'update {ref} {oid}' for ref, oid in incoming.items()]
    if commands:
        git(path, 'update-ref', '--stdin', data='\n'.join(commands) + '\n')


def push_specs(rows):
    # Large repositories can have tens of thousands of PR refs. Namespace
    # patterns avoid exceeding the OS argument limit without publishing scratch
    # refs or using a pruning mirror push.
    patterns = {ref if ref.count('/') == 1 else '/'.join(ref.split('/')[:2]) + '/*'
                for ref in ordinary(rows)}
    return ['+' + pattern + ':' + pattern for pattern in sorted(patterns)]


def api(config, endpoint, payload=None, method='GET', missing=False):
    request = urllib.request.Request(config['url'].rstrip('/') + '/api/v1/' + endpoint,
        headers={'Authorization': 'token ' + config['token'], 'Content-Type': 'application/json'},
        method=method, data=None if payload is None else json.dumps(payload).encode())
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            return json.load(response) if response.status != 204 else None
    except urllib.error.HTTPError as error:
        if missing and error.code == 404:
            return None
        raise RuntimeError(f'Gitea {method} {endpoint}: HTTP {error.code}') from None


def destination(config, name, previous):
    repo = api(config, 'repos/' + name, missing=True)
    if repo:
        if previous.get('destination_id') and previous['destination_id'] != repo['id']:
            raise ValueError('Destination identity changed')
        if not repo['private'] or repo['mirror']:
            raise ValueError('Destination must be private and must not automatically prune')
        return repo
    owner, leaf = name.split('/')
    account = api(config, 'users/' + owner, missing=True)
    if account and owner.lower() == config['username'].lower():
        endpoint = 'user/repos'
    else:
        org = api(config, 'orgs/' + owner, missing=True)
        if not org:
            if account:
                raise ValueError('A Gitea user occupies the upstream organization name')
            api(config, 'orgs', {'username': owner, 'visibility': 'private'}, 'POST')
        endpoint = f'orgs/{owner}/repos'
    return api(config, endpoint, {'name': leaf, 'private': True, 'auto_init': False,
        'description': 'Git and LFS archive of https://github.com/' + name}, 'POST')


def sync_git(name, source, config, directory, repo, token, stamp):
    valid_name(name)
    directory.parent.mkdir(parents=True, exist_ok=True)
    if directory.is_symlink():
        raise ValueError('Repository cache may not be a symlink')
    if not directory.exists():
        run(['git', 'init', '--bare', str(directory)])
    elif git(directory, 'rev-parse', '--is-bare-repository').strip() != 'true':
        raise ValueError('Repository cache must be bare')
    upstream = 'https://github.com/' + name + '.git'
    target = config['url'].rstrip('/') + '/' + repo['full_name'] + '.git'
    gh_env = auth_env('https://github.com', 'x-access-token', token)
    gt_env = auth_env(config['url'], config['username'], config['token'])
    before = ordinary(refs(directory))
    # Dedicated scratch namespaces isolate fetch pruning from retained refs.
    # Fetch Gitea first so even an upstream force-push cannot orphan its old tip.
    git(directory, 'fetch', '--no-tags', '--prune', target,
        '+refs/*:' + DESTINATION + '*', '^' + HISTORY + '*',
        '^' + INCOMING + '*', '^' + DESTINATION + '*', env=gt_env)
    existing = {'refs/' + ref.removeprefix(DESTINATION): oid
                for ref, oid in refs(directory).items() if ref.startswith(DESTINATION)}
    git(directory, 'fetch', '--no-tags', '--prune', upstream,
        '+refs/*:' + INCOMING + '*', '^' + HISTORY + '*',
        '^' + INCOMING + '*', '^' + DESTINATION + '*', env=gh_env)
    incoming = {'refs/' + ref.removeprefix(INCOMING): oid
                for ref, oid in refs(directory).items() if ref.startswith(INCOMING)}
    current = retained_refs(before, existing, incoming)
    saved = checkpoint(directory, before, current, stamp, 'cache')
    saved += checkpoint(directory, existing, current, stamp, 'gitea')
    disk = DATA / 'git/repositories' / (repo['full_name'].lower() + '.git')
    if any(r.startswith(HISTORY) for r in refs(directory)):
        history = {r: oid for r, oid in refs(directory).items() if r.startswith(HISTORY)}
        push_changed(directory, target, history, refs(disk), gt_env)
        actual = refs(disk)
        if any(actual.get(ref) != oid for ref, oid in history.items()):
            raise ValueError('History must be preserved before replacing conflicting refs')
    # Git cannot delete a parent ref and create its child in one transaction.
    conflicts = conflicting_refs(before, current)
    if conflicts:
        git(directory, 'update-ref', '--stdin',
            data=''.join(f'delete {ref} {before[ref]}\n' for ref in sorted(conflicts)))
    promote(directory, current)
    git(directory, 'fsck', '--full')
    branch = source.get('default_branch')
    if branch and 'refs/heads/' + branch in incoming:
        git(directory, 'symbolic-ref', 'HEAD', 'refs/heads/' + branch)
    # Explicit endpoints prevent a repository's .lfsconfig redirecting credentials.
    git(directory, '-c', 'lfs.url=' + upstream + '/info/lfs',
        'lfs', 'fetch', '--all', upstream, env=gh_env)
    # LFS push --all only walks heads/tags, whereas fetch --all includes PR refs.
    oids = {line.split()[0] for line in git(directory, 'lfs', 'ls-files', '--all', '--long').splitlines()}
    if any(not re.fullmatch('[0-9a-f]{64}', oid) for oid in oids):
        raise ValueError('Invalid LFS object ID')
    if oids:
        git(directory, '-c', 'lfs.url=' + target + '/info/lfs',
            'lfs', 'push', '--object-id', target, '--stdin',
            data='\n'.join(sorted(oids)) + '\n', env=gt_env)
    conflicts = conflicting_refs(existing, current)
    for ref in sorted(conflicts):
        git(directory, 'push', '--atomic', '--force-with-lease=' + ref + ':' + existing[ref],
            target, ':' + ref, env=gt_env)
    push_changed(directory, target, current, existing, gt_env)
    if branch and 'refs/heads/' + branch in incoming:
        api(config, 'repos/' + repo['full_name'], {'default_branch': branch}, 'PATCH')
    actual = refs(disk)
    if any(actual.get(ref) != oid for ref, oid in current.items()):
        raise ValueError('Destination ref comparison failed')
    for ref, oid in refs(directory).items():
        if ref.startswith(HISTORY) and actual.get(ref) != oid:
            raise ValueError('Preserved history ref is missing from Gitea')
    git(disk, 'fsck', '--full')
    for oid in oids:
        file = DATA / 'git/lfs' / oid[:2] / oid[2:4] / oid[4:]
        if not file.is_file():
            raise ValueError('Gitea is missing LFS object ' + oid)
        with file.open('rb') as stream:
            if hashlib.file_digest(stream, 'sha256').hexdigest() != oid:
                raise ValueError('Gitea LFS hash mismatch: ' + oid)
    return {'refs': len(incoming), 'retained_refs': len(set(current) - set(incoming)),
            'checkpoint_refs': saved, 'lfs_objects': len(oids), 'git_fsck': True}

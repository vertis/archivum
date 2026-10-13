"""Read upstream metadata without changing either the source or its archive."""
import configparser
import datetime
import http.client
import json
from pathlib import Path
import re
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request

from selected_git import valid_name


class SourceUnavailable(Exception):
    pass


class GitHubRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        parsed = urllib.parse.urlsplit(newurl)
        if parsed.scheme != 'https' or parsed.hostname != 'api.github.com':
            raise ValueError('Unexpected GitHub API redirect')
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class GitHub:
    def __init__(self, token):
        self.token = token
        self.opener = urllib.request.build_opener(GitHubRedirect())

    def request(self, path, payload=None, accept='application/vnd.github+json'):
        if not path.startswith('/') or path.startswith('//'):
            raise ValueError('Expected GitHub API path')
        for attempt in range(4):
            request = urllib.request.Request('https://api.github.com' + path,
                data=json.dumps(payload).encode() if payload is not None else None,
                headers={'Authorization': 'Bearer ' + self.token, 'Accept': accept,
                         'Content-Type': 'application/json', 'User-Agent': 'archivum-upstream'})
            try:
                with self.opener.open(request, timeout=45) as response:
                    return json.load(response)
            except urllib.error.HTTPError as error:
                if error.code in (404, 451):
                    raise SourceUnavailable(f'GitHub HTTP {error.code}') from None
                if error.code not in (403, 429, 500, 502, 503, 504):
                    raise RuntimeError(f'GitHub HTTP {error.code}') from None
                delay = max(2 ** attempt, int(error.headers.get('Retry-After', '0')))
                if error.headers.get('X-RateLimit-Remaining') == '0':
                    delay = max(delay, int(error.headers.get('X-RateLimit-Reset', '0')) - time.time() + 2)
                if delay > 60:
                    raise RuntimeError('GitHub rate limit; metadata will retry next hour') from None
            except (TimeoutError, ConnectionError, urllib.error.URLError, http.client.HTTPException, json.JSONDecodeError):
                delay = 2 ** attempt
            time.sleep(delay)
        raise RuntimeError('GitHub request retries exhausted')

    def pages(self, path, accept='application/vnd.github+json'):
        rows = []
        separator = '&' if '?' in path else '?'
        for page in range(1, 1001):
            batch = self.request(f'{path}{separator}per_page=100&page={page}', accept=accept)
            if not isinstance(batch, list):
                raise ValueError('GitHub list response expected')
            rows.extend(batch)
            if len(batch) < 100:
                return rows
        raise RuntimeError('GitHub pagination did not terminate')

    def heads(self, names):
        fields = []
        for index, name in enumerate(names):
            owner, repo = valid_name(name).split('/')
            fields.append(f'r{index}:repository(owner:{json.dumps(owner)},name:{json.dumps(repo)})'
                '{nameWithOwner defaultBranchRef{name target{... on Commit{oid committedDate '
                'messageHeadline message author{name user{login}}}}}}')
        result = self.request('/graphql', {'query': 'query{' + ' '.join(fields) + '}'})
        if result.get('errors'):
            raise RuntimeError('GitHub head query returned incomplete results')
        return {name.lower(): result.get('data', {}).get(f'r{i}') for i, name in enumerate(names)}


def original_sources(staging):
    result = {}
    for file in staging.glob('*/*.git/config'):
        config = configparser.ConfigParser(interpolation=None, strict=False)
        config.read(file)
        raw = config.get('remote "origin"', 'url', fallback='')
        if raw.startswith('git@github.com:'):
            raw = 'https://github.com/' + raw.split(':', 1)[1]
        url = urllib.parse.urlsplit(raw)
        if url.hostname != 'github.com' or url.username or url.password:
            continue
        name = valid_name(url.path.strip('/').removesuffix('.git'))
        local_name = valid_name(file.parent.parent.name + '/' + file.parent.name[:-4])
        result[name.lower()] = {'source_name': name, 'archive_name': local_name,
                               'baseline_path': str(file.parent)}
    return result


def head(path, branch=None):
    if not path.is_dir():
        return {}
    ref = 'refs/heads/' + branch if branch else 'HEAD'
    process = subprocess.run(['git', '-c', 'safe.directory=' + str(path),
        '--git-dir', str(path), 'log', '-1', '--format=%H%n%cI%n%s', ref, '--'],
        capture_output=True, text=True, timeout=15)
    if process.returncode:
        return {}
    lines = process.stdout.splitlines()
    if len(lines) < 2 or not re.fullmatch(r'[0-9a-f]{40,64}', lines[0]):
        return {}
    return {'oid': lines[0], 'committed_at': lines[1], 'title': lines[2] if len(lines) > 2 else ''}


def utc_timestamp(value):
    if not value:
        return ''
    return datetime.datetime.fromtimestamp(value, datetime.timezone.utc).isoformat().replace('+00:00', 'Z')


def repository_row(source, starred_at, local, baseline, local_head, remote_head, success, previous=None):
    name = valid_name(source['full_name'])
    branch = (remote_head or {}).get('defaultBranchRef') or {}
    tip = branch.get('target') or {}
    remote_oid, local_oid = tip.get('oid', ''), local_head.get('oid', '')
    state = 'pending' if not local else 'unchecked'
    if remote_oid and local_oid:
        state = 'current' if remote_oid == local_oid else 'behind'
    elif remote_oid and local:
        state = 'behind'
    elif source.get('size') == 0 and local:
        state = 'empty'
    verified = success.get('verified_at_unix') if success.get('destination_id') == (local or {}).get('id') else None
    row = {'provider': 'GitHub', 'host': 'github.com', 'source_id': str(source['id']),
        'name': name, 'owner': name.split('/')[0], 'url': 'https://github.com/' + name,
        'description': source.get('description') or '', 'language': source.get('language') or '',
        'stars': source.get('stargazers_count', 0), 'forks': source.get('forks_count', 0),
        'starred': bool(starred_at), 'starred_at': starred_at,
        'archived': source.get('archived', False), 'fork': source.get('fork', False),
        'pushed_at': source.get('pushed_at') or '', 'checked_at': utc_timestamp(time.time()),
        'default_branch': source.get('default_branch') or '', 'head_oid': remote_oid,
        'commit_title': tip.get('messageHeadline', ''), 'committed_at': tip.get('committedDate', ''),
        'commit_body': tip.get('message', ''),
        'commit_author': (tip.get('author') or {}).get('name', ''),
        'local_name': local['full_name'] if local else '', 'local_id': local['id'] if local else 0,
        'local_oid': local_oid, 'status': state, 'verified_at': utc_timestamp(verified),
        'baseline_oid': baseline.get('oid', ''), 'baseline_at': baseline.get('committed_at', ''),
        'changed_since_baseline': bool(remote_oid and baseline.get('oid') and remote_oid != baseline['oid']),
        'topics': source.get('topics') or []}
    if not remote_oid and previous:
        for key in ('head_oid', 'commit_title', 'commit_body', 'committed_at', 'commit_author',
                    'changed_since_baseline', 'checked_at'):
            if key in previous:
                row[key] = previous[key]
    return row


def event_row(event):
    name = (event.get('repo') or {}).get('name', '')
    try:
        valid_name(name)
    except ValueError:
        return None
    payload = event.get('payload') or {}
    kind = event.get('type', '')
    action = payload.get('action', '')
    title = kind.removesuffix('Event')
    body = ''
    url = 'https://github.com/' + name
    if kind == 'PushEvent':
        title = 'Pushed to ' + payload.get('ref', '').removeprefix('refs/heads/')
        oid = payload.get('head') or payload.get('after')
        if oid and re.fullmatch(r'[0-9a-f]{40,64}', oid):
            url += '/commit/' + oid
    elif kind in ('IssuesEvent', 'IssueCommentEvent', 'PullRequestEvent', 'PullRequestReviewEvent', 'PullRequestReviewCommentEvent'):
        item = payload.get('issue') or payload.get('pull_request') or {}
        body = (payload.get('comment') or payload.get('review') or item).get('body') or ''
        number = item.get('number')
        title = (action.capitalize() + ' ' + ('pull request' if 'PullRequest' in kind else 'issue')
                 + (' #' + str(number) if number else '') + ': ' + item.get('title', ''))
        if type(number) is int:
            url += ('/pull/' if 'PullRequest' in kind else '/issues/') + str(number)
    elif kind == 'ReleaseEvent':
        title = 'Released ' + (payload.get('release') or {}).get('tag_name', '')
        body = (payload.get('release') or {}).get('body') or ''
        url += '/releases'
    elif kind in ('CreateEvent', 'DeleteEvent'):
        title = ('Created ' if kind == 'CreateEvent' else 'Deleted ') + payload.get('ref_type', '') + ' ' + (payload.get('ref') or '')
    elif kind == 'WatchEvent':
        title = 'Starred repository'
    return {'id': 'github:' + str(event['id']), 'provider': 'GitHub', 'name': name,
            'actor': (event.get('actor') or {}).get('login', ''), 'kind': kind,
            'title': title, 'body': body, 'url': url, 'created_at': event.get('created_at', '')}

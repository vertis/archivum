"""Include the complete local archive without inventing upstream identities."""
import configparser
from urllib.parse import urlsplit, urlunsplit

from selected_git import valid_name
from upstream_catalog import head


def source_url(raw):
    if raw.startswith('git@') and ':' in raw:
        host, path = raw[4:].split(':', 1)
        raw = 'https://' + host + '/' + path
    try:
        parsed = urlsplit(raw)
        if parsed.scheme not in ('http', 'https') or not parsed.hostname or parsed.username or parsed.password:
            return ''
        if parsed.query or parsed.fragment:
            return ''
        return urlunsplit((parsed.scheme, parsed.netloc, parsed.path.removesuffix('.git'), '', ''))
    except ValueError:
        return ''


def saved_baseline(cache, local_id, current):
    key = 'gitea:' + str(local_id)
    if key not in cache and current.get('oid'):
        cache[key] = dict(current)
    return cache.get(key, {})


def include_local_repositories(repositories, local, root_url, data, baseline_cache):
    result = []
    local_by_id = {repo['id']: repo for repo in local.values()}
    for row in repositories:
        if row.get('local_only'):
            continue
        row = dict(row)
        destination = local_by_id.get(row.get('local_id'))
        row['local_id'] = destination['id'] if destination else 0
        row['local_name'] = destination['full_name'] if destination else ''
        if not destination and row.get('status') not in ('pending', 'unavailable'):
            row['status'] = 'pending'
            row['local_oid'] = ''
            row['verified_at'] = ''
        result.append(row)
    represented = {row['local_id'] for row in result if row.get('local_id')}
    for repo in sorted(local.values(), key=lambda item: item['full_name'].lower()):
        if repo['id'] in represented:
            continue
        name = valid_name(repo['full_name'])
        path = data / 'git/repositories' / (name.lower() + '.git')
        current = head(path, repo.get('default_branch'))
        baseline = saved_baseline(baseline_cache, repo['id'], current)
        config = configparser.ConfigParser(interpolation=None, strict=False)
        config.read(path / 'config')
        origin = source_url(repo.get('original_url') or '') or source_url(config.get('remote "origin"', 'url', fallback=''))
        result.append({
            'provider': 'Local', 'host': urlsplit(root_url).hostname,
            'source_id': str(repo['id']), 'name': name, 'owner': name.split('/')[0],
            'url': root_url.rstrip('/') + '/' + name, 'origin_url': origin,
            'local_only': True, 'description': repo.get('description') or '',
            'language': repo.get('language') or '', 'topics': repo.get('topics') or [],
            'local_name': name, 'local_id': repo['id'], 'local_oid': current.get('oid', ''),
            'default_branch': repo.get('default_branch') or '', 'status': 'local',
            'commit_title': current.get('title', ''), 'committed_at': current.get('committed_at', ''),
            'head_oid': '', 'starred_at': '',
            'baseline_oid': baseline.get('oid', ''), 'baseline_at': baseline.get('committed_at', ''),
            'baseline_source': 'Local archive',
        })
        represented.add(repo['id'])
    return result

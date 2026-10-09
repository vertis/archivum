#!/usr/bin/env python3
"""Verify the repaired Artcraft candidate, then retain and replace the partial copy."""
import collections
import json
import os
from pathlib import Path
import tomllib

from recover_release_assets import BASE, save
from recover_storytold import STATE, SUFFIX, api, publish, record_complete
from repair_artcraft_comments import REPO, rows, sql, timestamp
from sync_selected import github_token
from verify_storytold import snapshot, verify


def main():
    os.umask(0o077)
    name = 'storytold/artcraft'
    directory = BASE / 'recovery'
    config = tomllib.loads(Path('/home/vertis/.config/archivum/storytold.toml').read_text())['gitea']
    state = json.loads(STATE.read_text())
    entry = state['repositories'][name]
    if entry.get('phase') == 'complete':
        if api(config, 'repos/' + name)['id'] != REPO:
            raise ValueError('Completed repository identity changed')
        print('Artcraft repair already verified and published')
        return
    receipt = json.loads((directory / 'comment-repair-applied.json').read_text())
    refresh = json.loads((directory / 'artcraft-git-refresh.json').read_text())
    if receipt.get('destination_id') != REPO or not receipt.get('applied') or not refresh.get('git_fsck'):
        raise ValueError('Verified comment and Git repair receipts are required')
    canonical = api(config, 'repos/' + name, missing=True)
    destination = name if canonical and canonical['id'] == REPO else name + SUFFIX
    if api(config, 'repos/' + destination)['id'] != REPO:
        raise ValueError('Recovery candidate identity changed')
    source_dir = directory / 'source' / name
    source = snapshot(name, github_token(), source_dir, reviews=True)
    print('Independently auditing all Artcraft metadata, assets and Git refs', flush=True)
    result = verify(name, destination, source, config, source_dir, True)
    # The API audit checks comment text/time; also check issue, author and edits.
    expected = collections.Counter((int(r['issue_url'].rsplit('/', 1)[1]), r.get('body') or '',
                                    r['user']['id'], r['user']['login'], timestamp(r['created_at']),
                                    timestamp(r.get('updated_at') or r['created_at']))
                                   for r in source['comments'])
    actual = collections.Counter((r['index'], r['content'], r['original_author_id'],
                                  r['original_author'], r['created_unix'], r['updated_unix'])
                                 for r in rows(f'SELECT i.index,c.* FROM comment c JOIN issue i ON i.id=c.issue_id '
                                               f'WHERE i.repo_id={REPO} AND c.type=0'))
    result['missing_comment_attribution'] = sum((expected - actual).values())
    if result['missing_comment_attribution']:
        result['gaps'].append('comment_attribution')
    result['verified'] = not result['gaps']
    save(directory / 'artcraft-verification.json', result)
    if not result['verified']:
        raise ValueError('Independent verification found gaps: ' + ', '.join(result['gaps']))
    # Complete the same counters/ready transition as Gitea's migration Finish.
    # This candidate has no milestones; refuse unexpected new ones.
    sql(f"""BEGIN;
    DO $finish$ BEGIN
      IF NOT EXISTS(SELECT 1 FROM repository WHERE id={REPO} AND
                    name IN ('artcraft-recovered-20261008','artcraft') AND is_private AND NOT is_mirror)
         OR EXISTS(SELECT 1 FROM milestone WHERE repo_id={REPO}) THEN
        RAISE EXCEPTION 'Candidate identity or milestones changed'; END IF;
    END $finish$;
    UPDATE repository SET
      num_watches=(SELECT count(*) FROM watch WHERE repo_id={REPO} AND mode<>2),
      num_stars=(SELECT count(*) FROM star WHERE repo_id={REPO}),
      num_issues=(SELECT count(*) FROM issue WHERE repo_id={REPO} AND NOT is_pull),
      num_pulls=(SELECT count(*) FROM issue WHERE repo_id={REPO} AND is_pull),
      num_closed_issues=(SELECT count(*) FROM issue WHERE repo_id={REPO} AND NOT is_pull AND is_closed),
      num_closed_pulls=(SELECT count(*) FROM issue WHERE repo_id={REPO} AND is_pull AND is_closed),
      status=0 WHERE id={REPO};
    UPDATE label l SET num_issues=(SELECT count(*) FROM issue_label il WHERE il.label_id=l.id),
      num_closed_issues=(SELECT count(*) FROM issue_label il JOIN issue i ON il.issue_id=i.id
                         WHERE il.label_id=l.id AND i.is_closed) WHERE l.repo_id={REPO};
    COMMIT;""")
    state = json.loads(STATE.read_text())
    entry = state['repositories'][name]
    entry.update(destination_id=REPO, phase='publishing_verified_snapshot', verification=result, error=None)
    save(STATE, state)
    publish(config, name, REPO)
    record_complete(name, REPO, source['repository'])
    entry.update(phase='complete')
    save(STATE, state)
    print('Verified and published Artcraft; original partial copy retained', flush=True)


if __name__ == '__main__':
    main()

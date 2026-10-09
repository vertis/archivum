#!/usr/bin/env python3
"""Restore the final Artcraft comment batch interrupted by GitHub's rate limit.

Specific to the retained Gitea 1.21.4 recovery candidate (3486). Dry-run rolls
back the actual transaction. The original source, reactions, database backup,
and repair receipt remain on the Pi. No repository is published by this script.
"""
import argparse
import base64
import collections
import datetime
import json
import os
import subprocess

from recover_release_assets import BASE, digest, pages, save
from sync_selected import github_token

REPO = 3486
EXPECTED_IDS = {6001985782, 6007859082, 6007926236, 6014502151, 6028491762,
                6028521896, 6032606833, 6032865462, 6032988617, 6033214601,
                6033215321, 6033215836, 6033216426, 6033217053, 6041225723,
                6051030078, 6051834478, 6054372392, 6056463143, 6057920074}
PSQL = ['docker', 'exec', '-i', 'archivum-db-1', 'psql', '-X', '-U', 'gitea',
        '-d', 'gitea', '-v', 'ON_ERROR_STOP=1', '-At']


def sql(statement):
    result = subprocess.run(PSQL, input=statement, text=True, capture_output=True)
    if result.returncode:
        # Failed SQL can echo private comment bodies; retain it locally only.
        (BASE / 'recovery/comment-repair-sql-error.txt').write_text(result.stderr)
        raise RuntimeError('Database transaction failed; private diagnostics saved on Pi')
    return result.stdout.strip()


def rows(statement):
    return json.loads(sql('SELECT coalesce(json_agg(r), \'[]\'::json) FROM (' + statement + ') r;'))


def timestamp(value):
    return int(datetime.datetime.fromisoformat(value.replace('Z', '+00:00')).timestamp())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--apply', action='store_true')
    args = parser.parse_args()
    os.umask(0o077)
    directory = BASE / 'recovery'
    source_file = directory / 'source/storytold/artcraft/comments.json'
    source = json.loads(source_file.read_text())
    repository = rows(f'SELECT id, name, status, is_private, is_mirror FROM repository WHERE id={REPO}')
    if (len(repository) != 1 or repository[0]['name'] != 'artcraft-recovered-20261008'
            or repository[0]['status'] != 1 or not repository[0]['is_private'] or repository[0]['is_mirror']):
        raise ValueError('Recovery candidate identity/state differs')
    account = rows("SELECT id FROM \"user\" WHERE lower_name='archivum'")
    if account != [{'id': 1}]:
        raise ValueError('Migration author differs')
    existing = rows(f'SELECT c.*, i.index AS issue_number FROM comment c JOIN issue i ON i.id=c.issue_id '
                    f'WHERE i.repo_id={REPO} AND c.type=0')
    counts = collections.Counter((r['issue_number'], r['content'], r['created_unix'],
                                  r['original_author_id']) for r in existing)
    missing = []
    for row in source:
        key = (int(row['issue_url'].rsplit('/', 1)[1]), row.get('body') or '',
               timestamp(row['created_at']), row['user']['id'])
        if counts[key]:
            counts[key] -= 1
        else:
            missing.append(row)
    if not {r['id'] for r in missing}.issubset(EXPECTED_IDS) or len(source) != 4772:
        raise ValueError('Missing comments differ from the audited interrupted batch')
    if not missing:
        print('All 4772 source comments already present; no changes needed')
        return
    issues = {r['index']: r['id'] for r in rows(f'SELECT id,index FROM issue WHERE repo_id={REPO}')}
    schema = rows("SELECT column_name,data_type FROM information_schema.columns WHERE table_name='comment' ORDER BY ordinal_position")
    columns = [r['column_name'] for r in schema if r['column_name'] != 'id']
    zero = {r['column_name']: (False if r['data_type'] == 'boolean' else
                             '' if r['data_type'] in ('text', 'character varying') else 0)
            for r in schema if r['column_name'] != 'id'}
    if rows("SELECT user_id FROM external_login_user WHERE provider='github'"):
        raise ValueError('External-user mapping requires a separate audit')
    token = github_token()
    payload = []
    for row in missing:
        reaction_file = directory / 'comment-reactions' / (str(row['id']) + '.json')
        if not reaction_file.exists():
            save(reaction_file, pages(row['url'] + '/reactions', token))
        reactions = json.loads(reaction_file.read_text())
        comment = dict(zero, type=0, poster_id=1, original_author=row['user']['login'],
                       original_author_id=row['user']['id'],
                       issue_id=issues[int(row['issue_url'].rsplit('/', 1)[1])],
                       content=row.get('body') or '', created_unix=timestamp(row['created_at']),
                       updated_unix=timestamp(row.get('updated_at') or row['created_at']))
        payload.append({'source_id': row['id'], 'comment': comment, 'reactions': [
            {'type': r['content'], 'user_id': 1, 'original_author': r['user']['login'],
             'original_author_id': r['user']['id'], 'created_unix': timestamp(r['created_at'])}
            for r in reactions]})
    save(directory / 'comment-repair-input.json', payload)
    backup = directory / 'gitea-before-comment-repair.dump'
    if args.apply and not backup.exists():
        temporary = backup.with_suffix('.partial')
        with temporary.open('wb') as stream:
            subprocess.run(['docker', 'exec', 'archivum-db-1', 'pg_dump', '-U', 'gitea',
                            '-d', 'gitea', '-Fc'], stdout=stream, check=True)
        with temporary.open('rb') as stream:
            subprocess.run(['docker', 'exec', '-i', 'archivum-db-1', 'pg_restore', '--list'],
                           stdin=stream, stdout=subprocess.DEVNULL, check=True)
        temporary.replace(backup)
    encoded = base64.b64encode(json.dumps(payload).encode()).decode()
    names = ','.join('"' + c + '"' for c in columns)
    values = ','.join('cm."' + c + '"' for c in columns)
    affected = ','.join(str(r['comment']['issue_id']) for r in payload)
    transaction = f"""
BEGIN;
SET LOCAL lock_timeout='10s';
LOCK TABLE comment,reaction,issue,repository,issue_index IN SHARE ROW EXCLUSIVE MODE;
DO $repair$
DECLARE item jsonb; rr jsonb; cm comment; cid bigint;
BEGIN
 IF NOT EXISTS(SELECT 1 FROM repository WHERE id={REPO} AND name='artcraft-recovered-20261008'
               AND status=1 AND is_private AND NOT is_mirror) THEN
   RAISE EXCEPTION 'Candidate changed'; END IF;
 IF (SELECT count(*) FROM comment c JOIN issue i ON i.id=c.issue_id WHERE i.repo_id={REPO} AND c.type=0) <> {len(existing)} THEN
   RAISE EXCEPTION 'Comment inventory changed'; END IF;
 FOR item IN SELECT value FROM jsonb_array_elements(convert_from(decode('{encoded}','base64'),'UTF8')::jsonb) LOOP
   cm := jsonb_populate_record(NULL::comment,item->'comment');
   IF NOT EXISTS(SELECT 1 FROM issue WHERE id=cm.issue_id AND repo_id={REPO}) THEN
     RAISE EXCEPTION 'Issue identity changed'; END IF;
   INSERT INTO comment ({names}) VALUES ({values}) RETURNING id INTO cid;
   FOR rr IN SELECT value FROM jsonb_array_elements(item->'reactions') LOOP
     INSERT INTO reaction(type,issue_id,comment_id,user_id,original_author_id,original_author,created_unix)
     VALUES(rr->>'type',cm.issue_id,cid,(rr->>'user_id')::bigint,
            (rr->>'original_author_id')::bigint,rr->>'original_author',(rr->>'created_unix')::bigint);
   END LOOP;
 END LOOP;
 UPDATE issue i SET num_comments=(SELECT count(*) FROM comment c WHERE c.issue_id=i.id AND c.type=0)
 WHERE i.id IN ({affected});
 INSERT INTO issue_index(group_id,max_index) SELECT {REPO},max(index) FROM issue WHERE repo_id={REPO}
 ON CONFLICT(group_id) DO UPDATE SET max_index=greatest(issue_index.max_index,excluded.max_index);
 IF (SELECT count(*) FROM comment c JOIN issue i ON i.id=c.issue_id WHERE i.repo_id={REPO} AND c.type=0) <> 4772 THEN
   RAISE EXCEPTION 'Final comment count differs'; END IF;
END $repair$;
{'COMMIT' if args.apply else 'ROLLBACK'};
"""
    sql(transaction)
    receipt = {'applied': args.apply, 'destination_id': REPO, 'source_sha256': digest(source_file),
               'comments': len(payload), 'reactions': sum(len(r['reactions']) for r in payload),
               'backup': str(backup) if args.apply else None}
    save(directory / ('comment-repair-applied.json' if args.apply else 'comment-repair-dry-run.json'), receipt)
    print(json.dumps(receipt))


if __name__ == '__main__':
    main()

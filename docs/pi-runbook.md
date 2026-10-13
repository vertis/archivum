# Archivum on archivist

Recovered 2026-10-07. The Pi is the archive server; the Mac is the management and
build machine. No Gitea server was started on the Mac.

## Access

- SSH: `vertis@100.108.235.125` (Tailscale), using this Mac's normal `id_rsa`.
- The saved host key is under `archivist.local`; `scripts/pi.sh` verifies it.
- Current LAN address: `192.168.0.160`.
- Gitea: <http://archivist.local:8086> or <http://100.108.235.125:8086>.
- Gitea admin account: `archivum`. Credentials remain in private configuration
  files; they are not committed to this repository.
- Windscribe blocked local discovery during recovery. Tailscale provides an
  alternative route, subject to the VPN allowing access to it.

## Existing data

The Pi runs Raspberry Pi OS / Debian 12 on ARM64 with an approximately 2 TB NVMe
drive. Gitea 28.1.0 with the Archivum patches and PostgreSQL 14 run in Docker as
`gitea` and `archivum-db-1`. The recovered Gitea version was 1.21.4.
The Gitea volume is `archivum_gitea`; PostgreSQL uses `archivum_postgres`.
There were 535 existing repositories visible to the recovered admin token.

The old `/home/vertis/archivum` checkout contains uncommitted changes. It was left
intact. The new source lives at `/home/vertis/dev/archivum`, and the new executable
is `/home/vertis/.local/bin/archivum`.

At recovery, only approximately 14.6 GiB remained free. These two directories
each occupy approximately 641.3 GiB:

```
/home/vertis/huggingface/deepseek-ai/DeepSeek-R1
/home/vertis/huggingface/deepseek-ai/DeepSeek-R1-Zero
```

The owner subsequently authorized moving both models to the attached T9 SSD,
and moving T9's `mirror-elmo` archive into the Pi's Gitea. The queued workflow
below verifies every file before removing any original copy.

## T9 swap complete

Both models were moved to T9 and every file passed SHA-256 verification before
the Pi originals were removed. The raw `mirror-elmo` archive was likewise
verified on the Pi before its T9 original was removed. All 2,892 repositories
subsequently passed the Gitea import's ref comparison and Git fsck checks.
The storage swap completed on 2026-10-08; the recovery jobs below run entirely
on the Pi and do not require the Mac or T9.

T9 is ExFAT, volume UUID `756E36F8-3B4F-39BC-9A19-E947106EAA59`, mounted at
`/Volumes/T9`. Each model has approximately 688.6 billion bytes / 641.3 GiB.
`mirror-elmo` contains 2,892 bare Git repositories (18F: 1,209, GSA: 1,028,
GSA-TTS: 99, NASA: 556), totaling 106.5 billion bytes / 99.2 GiB of file contents,
and occupies approximately 119.4 GiB on ExFAT. No LFS object directories or Git
object alternates were found in that source archive. This imports the existing
Git archive; it does not reconstruct missing GitHub metadata or LFS data.

Operation logs and machine-readable status files on the Mac:

For a concise live summary, run `python3 scripts/swap-status.py` from this checkout.

```
/Users/vertis/Documents/dev/archivum/mirror/operations/t9-swap-2026-10-07/
```

`r1-zero-rsync.log` is the initial copy progress. `pipeline.log` is the supervisor
log. `DeepSeek-R1-Zero-status.json`, `mirror-elmo-status.json`, and
`DeepSeek-R1-status.json` record subsequent phases. During transfers, the Mac
supervisor uses `caffeinate` and fails closed if T9's mount identity changes or
any verification fails. That transfer supervisor has finished.

The queue does the following:

1. Resume the first copy into `T9/huggingface/deepseek-ai/DeepSeek-R1-Zero`.
2. Verify every file with SHA-256. For model shards, the expected digest comes
   from the original Hugging Face LFS metadata; other files are hashed on the Pi.
3. Recheck that the Pi source inventory has not changed, then remove only the
   verified `DeepSeek-R1-Zero` source directory.
4. Start `archivum-storytold.service` on the Pi.
5. Copy `T9/mirror-elmo` into the Gitea volume's
   `/data/archivum-import/mirror-elmo`, verify every file with SHA-256, then remove
   the verified T9 source. This raw archive remains on the Pi permanently.
6. Start `archivum-mirror-elmo.service`, which creates private Gitea repositories,
   pushes all refs without pruning unrelated refs, compares source/destination
   refs, and runs Git fsck. A separate hardlinked view filters AppleDouble files
   so they cannot be mistaken for Git pack/index files; raw files are retained.
7. Wait until T9 has room for the second model plus 16 GiB headroom, then copy,
   hash-verify, and remove only the verified Pi copy of `DeepSeek-R1`.

The Storytold and mirror-elmo Gitea jobs run independently on the Pi after being
started. A completed storage-move pipeline does not mean their imports have
finished. Inspect their reports and systemd state separately. Import failures
retain all staged source data and appear in the reports.

The first real local-import test preserved all 12 refs of
`GSA/json-schema-web-component`, including six pull-request refs. Gitea's policy
disabling local-path migrations was left unchanged; imports use its normal API
and authenticated Git HTTP pushes.

To inspect the local import:

```sh
./scripts/pi.sh 'systemctl status archivum-mirror-elmo.service --no-pager'
./scripts/pi.sh 'journalctl -u archivum-mirror-elmo.service -n 30 --no-pager'
./scripts/pi.sh 'cat ~/.local/share/archivum/mirror-elmo-import.json'
```

Do not launch a second copy of the pipeline. If a phase fails, inspect the status
and verification files before resuming: a successfully verified previous phase
may already have removed its original source.

## Storytold snapshot

The source inventory on 2026-10-07 contained 41 public repositories, including
forks and archived repositories. GitHub reported approximately 5.26 GiB of Git
data. Eight repositories had releases: 62 releases with 657 uploaded assets,
approximately 71.37 GiB. These estimates exclude additional LFS objects.

Configuration lives in `/home/vertis/.config/archivum/storytold.toml` (mode 0600).
Dedicated GitHub CLI authentication is under the `github` subdirectory there.
The expired original GitHub CLI credentials were left unchanged.

The import report lives at:

```
/home/vertis/.local/share/archivum/storytold/archive-report.json
```

Two small initial imports have been verified: `storytold/html_test` and
`storytold/cadcraft`. They are private, non-mirroring snapshots in Gitea.
`html_test` passed Git fsck, ref comparison, an independent restore clone, and
resuming an already-completed import. Cadcraft's issue #1 and PR #2 were imported
with their original numbers and titles. Full release and LFS validation remains
pending the complete import.

The command's exact coverage and limitations are documented in the README.
In particular, a successful Gitea import is not sufficient evidence to claim a
complete archival copy of all GitHub-hosted data. Independently inspect release
asset sizes/hashes, Git refs and objects, LFS availability, issue/PR/comment
counts, submodule dependencies, and any attachment links. Discussions, Actions
artifacts, packages, and attachment file contents are outside this command's
current coverage.

## Run and inspect

The systemd service is installed for explicit starts, with no recurring timer
and no boot-time enablement. Its preflight requires at least 100 GiB free on the
Docker filesystem. That is a starting allowance, not an LFS size guarantee.

From this checkout on the Mac:

```sh
./scripts/pi.sh 'df -h /; docker ps'
./scripts/pi.sh 'sudo systemctl start --no-block archivum-storytold.service'
./scripts/pi.sh 'systemctl status archivum-storytold.service --no-pager'
./scripts/pi.sh 'journalctl -u archivum-storytold.service -n 40 --no-pager'
./scripts/pi.sh 'cat ~/.local/share/archivum/storytold/archive-report.json'
```

The service prevents overlapping invocations with `flock`. Do not run manual
copies of `archivum archive` while the service is active. Rerunning resumes the
initial import and adds newly discovered repositories; it does not update
previously completed snapshots. Do not overwrite or delete an existing
destination just because a retry reports that it exists without a checkpoint:
inspect it first. An interrupted HTTP response can leave a successful import
without its local completion record.

## Build and deploy

On the Mac, run `cargo test --locked` and `cargo clippy --locked -- -D warnings`.
Build an ARM64 Linux binary:

```sh
docker build --platform linux/arm64 --target binary --output type=local,dest=target/pi .
scp -o HostKeyAlias=archivist.local target/pi/archivum vertis@100.108.235.125:~/.local/bin/archivum.new
./scripts/pi.sh 'chmod 755 ~/.local/bin/archivum.new; mv ~/.local/bin/archivum.new ~/.local/bin/archivum'
```

Source configuration examples contain no credentials. Keep real configuration
and GitHub tokens out of Git, image layers, command arguments, and logs.

Gitea was subsequently upgraded on 2026-10-13; see the
[upgrade record](gitea-upgrade-2026-10-13.md). Before another upgrade, back up both
the database and `/data` volume together and verify that they restore. Do not
apply the repository's old Compose file to this existing installation.

## Import recovery on 2026-10-08

The initial pass imported 39 repositories; `artcraft` failed while downloading a
pull-request patch and `storyteller-bevy` deadlocked while processing review
comments. Gitea 1.21.4's review importer starts concurrent reads through the same
Git repository object. A process stack dump confirmed a blocked cat-file read
and unfinished pipe writers. The recovery build serializes review-diff reads
through temporary files and retries interrupted patch downloads.

Independent disk checks also found that the old GitHub importer saved redirect
URL strings as release files. Its allowlist did not recognize
`release-assets.githubusercontent.com`, and attachment sizes in the database
still described the original files. **API asset counts and sizes alone did not
prove the files were preserved.** The recovery build accepts the exact GitHub
asset host, rejects unexpected hosts and HTTP errors, and checks bytes written.

`scripts/gitea-1.21.4-recovery.patch` records the changes and a regression test.
The base release source archive's SHA-256 is
`6e4448da6eda1eb407e7041b9b8328ca0ac5e5d6bb8f88bc41dfdaa0c25b852d`.
The deployed ARM64 binary is version `1.21.4+archivum-recovery`, SHA-256
`2b9f6edf2bb31d2fe057d1da0beff88aa228435312d283ed4bf1946b2150863a`.
Gitea's migration and Git module tests passed, including the regression test.
This is the same database schema as the installed version, not a version upgrade.

Recovery jobs:

- `archivum-release-recovery.service`: download the actual release bytes,
  verify sizes and available GitHub SHA-256 digests, retain local hashes, and
  atomically repair attachments while retaining their previous bytes.
- `archivum-storytold-metadata.service`: preserve raw GitHub repository,
  issue, PR, comment, review, label, milestone and release JSON.
- `archivum-storytold-recovery.service`: import the two failed repositories
  under separate names, independently verify them, then rename them to the
  canonical names. Original partial repositories are retained with a
  `-partial-20261008` suffix.
- `archivum-storytold-finalize.service`: wait for those jobs, refresh the
  Cadcraft, Deckcraft and Gridcraft snapshots to include all releases, then audit all 41
  repositories including refs, fsck, LFS hashes and review/comment contents.

The current release inventory contains **732 assets / 73.74 GiB** across 12
repositories. Completion must be determined from the verification reports,
not these inventory numbers or a service merely having started.

Reports and retained backups on the Pi are under
`/home/vertis/.local/share/archivum/storytold/recovery/`:

- `final-status.json`: overall completion or the phase requiring attention.
- `import-recovery.json`, `release-recovery.json`, `snapshot-report.json`,
  `verification-report.json`: detailed work and verification checkpoints.
- `source/storytold/`: original GitHub JSON and independent audit evidence.
- `gitea-before-recovery.dump`: PostgreSQL backup, with its catalog verified.
- `app.ini.before-recovery`, `container.before-recovery.json`, and
  `archive-report.before-recovery.json`: private configuration and state backups.

Inside the Gitea volume, `/data/archivum-recovery/assets/` contains verified
release bytes indexed by GitHub asset ID. The importer can reuse these through
the explicit `[migrations] ARCHIVUM_ASSET_CACHE_DIR` setting. Replaced attachment
bytes are retained in `replaced-attachments/`; the original executable is
`gitea-original-1.21.4`. No partial repository or old attachment was deleted.

The patched executable survives restarting the existing container. A matching
local image, `archivum/gitea:1.21.4-recovery-20261008`, was also built from the
original pinned image without copying credentials into it. If recreating the
container, use `/home/vertis/.config/archivum/gitea-recovery.compose.yml` as an
override of `/home/vertis/archivum/gitea-docker-compose.yml` (service `server`).
Do not recreate it from the unpatched image during recovery.

Generated links now use `http://100.108.235.125:8086/`. The `archivum` password
was reset and authenticated successfully. Its new value is stored only in the
Mac user's private `~/.config/archivum/gitea-login.txt`, not in this repository.

## Recurring selected archives

Restored on 2026-10-09 from the Mac configuration at
`/Users/vertis/Documents/dev/4rch1v1st/archivum/config.toml`. That configuration
selected 18F, NASA, GSA and GSA-TTS. GitHub stars were enabled at the owner's
request; the authenticated star owner is verified as `vertis` before each run.
The original configuration and original mirror-elmo files remain intact.

The active private configuration is
`/home/vertis/.config/archivum/selected.toml` (0600). Its non-secret template is
`config.selected.toml.example`. Discovery on 2026-10-09 found 415 stars, 1,208
18F repositories, 632 NASA repositories, 1,018 GSA repositories and 197 GSA-TTS
repositories, before deduplication. Discovery runs again for each new full run.
The service uses `--resume` to continue an unfinished saved inventory, skipping
verified repositories and retrying failures first. New stars are discovered
after that inventory finishes. A temporary authentication failure does not
erase the saved progress.

`archivum-selected.timer` is enabled across reboots. It starts
`archivum-selected.service` daily at 03:15 Europe/Berlin, with up to ten minutes
of random delay. The first full run was explicitly started on 2026-10-09.
Systemd and a file lock prevent overlapping runs. A missed timer run is caught
up after boot. Per-repository failures do not stop the rest of the selection;
the completed service returns failure if any repository or discovery failed.

This job preserves **Git refs/history and Git LFS bytes**. It does not refresh
issues, reviews, releases, wikis, or external submodule repositories. Storytold
has a separate metadata recovery workflow. Its authoritative completion record
is `storytold/recovery/final-status.json`; an active regular Git job is not
evidence that metadata recovery has finished.

The Artcraft HTTP 422 was traced to a GitHub reaction request hitting the API
rate limit. The retained candidate (repository 3486) had all saved issues, pull
requests and reviews but lacked the final 20 ordinary comments. The bounded
`repair_artcraft_comments.py` repair restores those comments with original
authors, creation/edit timestamps and reactions. It defaults to a real SQL
transaction followed by rollback; `--apply` first takes a PostgreSQL backup.
Repeated application checks the existing comments and makes no duplicate rows.
The source comment snapshot's SHA-256 and repair receipts are retained in the
recovery directory. `publish_artcraft_repair.py` independently verifies the
whole snapshot before marking it ready and replacing the canonical name;
the earlier partial copy is retained. Metadata is checked against the saved
source snapshot, while Git refs are refreshed against current upstream refs.
The final organization audit also refreshes Git refs that advanced during the
recovery, preserving displaced tips before checking again.
Its first full pass also found ten older imports missing 276 pull requests
present in the saved export. Their identities and missing numbers are recorded
in `recovery/additional-recovery.json`. The recovery worker accepts additional
targets only from the original inventory, with fixed destination IDs, and
retains each original before publishing its independently verified replacement.
The first full audit is retained as `verification-before-additional-recovery.json`.
Fresh Cadcraft, Deckcraft and Gridcraft imports use versioned source metadata
under `recovery/source-refresh/`, selected by their import checkpoints. The
original `recovery/source/` exports remain intact. This lets the audit compare
a fresh import with current upstream titles/states while preserving the older
metadata too.

The final audit's success triggers `archivum-storytold-enable-updates.service`.
Its guarded `enable_storytold_updates.py` checks the full verification report,
backs up the private configuration, adds Storytold to the organizations, and
removes its temporary deferral. Other settings and credentials are preserved.
`recovery/recurring-updates-enabled.json` records completion. The running saved
inventory continues normally; Storytold enters the next newly discovered full
inventory. Its recurring coverage is Git and LFS, while the dated metadata
exports remain separate.

The 2026-10-10 Gitea revision also fixes a missing retry wrapper around
repository-wide comment downloads (`GetAllComments`). The prior retry wrapper
covered other metadata calls but let this one bypass retries, causing the
Artcraft rate-limit failure. `scripts/gitea-1.21.4-comment-retry.patch` adds the
wrapper and its regression test on top of the original recovery patch.
The binary deployed on 2026-10-10 was `1.21.4+archivum-recovery2`, SHA-256
`f6d77ed8882a5fc56600609c3eb4605bde000531c1a92e7465985489019b00d5`.
Its retained image is `archivum/gitea:1.21.4-recovery2-20261010`; the private
Compose override now points to the 28.1.0 build. `/data/archivum-recovery/gitea.before-comment-retry`
retains the earlier working binary. Migration-package tests passed before the
replacement was installed, and the live API version and binary hash were checked
after restart. The regular mirror resumed its existing saved inventory.

The updater saves changed old Git tips under `refs/archivum/<attempt>/<origin>/`
before replacing canonical refs. A retained branch such as `fix` can conflict
with an upstream replacement such as `fix/auth`. In that case the old tip is
pushed and verified under its preservation ref before its conflicting branch
alias is removed. Changed refs are pushed in atomic batches of at most 250.
Removed upstream refs remain available, and
neither unstarred nor deleted upstream repositories cause local deletions.
Fetch pruning is confined to two temporary cache namespaces, which are never
pushed. Each successful result includes local and Gitea fsck, ref comparisons,
and SHA-256 checks of Gitea's LFS objects. LFS uploads explicitly enumerate all
object IDs, including those reachable only through pull-request refs (which
`git lfs push --all` omits). Credentials are supplied through
scoped Git environment configuration, not clone URLs or command arguments.

The service runs as root for independent reads of the Docker volume; it uses
the existing `vertis` GitHub authentication. It works sequentially, with low
CPU/I/O priority, and checks for at least 100 GiB free before every repository.
That reserve check is between repositories, not a hard quota on one transfer.

Status, inventories, local Git caches, and past run reports live under
`/home/vertis/.local/share/archivum/selected/`. `sync-report.json` describes the
current full run; `last-success.json` retains each repository's last successful
verification. `runs/<timestamp>/` retains inventories and reports. A `verified`
result has passed the checks; an active service alone is not completion.

```sh
./scripts/pi.sh 'systemctl list-timers archivum-selected.timer --no-pager'
./scripts/pi.sh 'sudo journalctl -u archivum-selected.service -n 30 --no-pager'
./scripts/pi.sh 'sudo cat /home/vertis/.local/share/archivum/selected/sync-report.json'
./scripts/pi.sh 'sudo systemctl start --no-block archivum-selected.service'
```

The initial live checks verified `GSA/back-soon` and the starred repository
`bradbase/Perfomance_testing_Python_Excel_calculators`. Local regression tests
exercise an upstream force-push and deletion, verify retained destination tips,
rerun the update to check safe repetition, and check bounded push arguments for
100,000 refs. They also cover parent/child branch-name collisions in both
directions, explicit LFS object uploads, and resuming interrupted inventories.
A temporary private Gitea repository also passed a real LFS upload
and destination SHA-256 check; that test repository was removed afterward.
Run the 19 local tests with
`python3 -m unittest discover -s scripts -p 'test_*.py'`.

## Gitea upgrade and cached upstream view — 2026-10-13

The live version is `28.1.0+archivum-recovery3.upstream5`. The administrator's
home now opens the [combined upstream archive](http://100.108.235.125:8086/upstream):
all local repositories, organizations, upstream stars, cached activity and
changes since saved archive baselines. The existing Gitea feed remains at
`/?local=1`. The catalog includes every Gitea repository, even when outside the
configured source selection; untracked sources are labelled explicitly.

The hourly `archivum-upstream.timer` refreshes metadata and star state separately
from the daily Git/LFS mirror. Images are captured by the Pi on first viewing
and retained locally without expiry or remote fallback. The browser reads
cached data and images from Gitea. Preserve `/data/gitea/archivum/` and the
collector state in backups; see [upstream-view.md](upstream-view.md) for scope,
paths and operations.

The upgrade preserved all 3,595 repositories and the checked metadata counts
and Git refs. Both recurring jobs resumed. The paired database and volume
rollback backup, restore evidence, build hashes and live verification are
documented in [gitea-upgrade-2026-10-13.md](gitea-upgrade-2026-10-13.md). Existing
per-repository Git/LFS failures and incomplete Storytold metadata recovery
remain visible in their own reports; upgrading does not mark those complete.

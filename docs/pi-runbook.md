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
drive. Gitea 1.21.4 and PostgreSQL 14 run in Docker as `gitea` and `archivum-db-1`.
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

## T9 swap in progress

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
`DeepSeek-R1-status.json` record subsequent phases. The Mac is kept awake with
`caffeinate`; keep it powered, its lid open, and T9 connected. The supervisor
fails closed if T9's mount identity changes or any verification fails.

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

Gitea has not been upgraded as part of recovery. Before a future upgrade, back up
both the database and `/data` volume together and verify that they restore. Do
not apply the repository's old Compose file to this existing installation.

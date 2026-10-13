# Gitea upgrade record — 2026-10-13

Completed **2026-10-13 at 08:34:27 UTC**: Gitea **28.1.0**, retaining the Archivum
recovery fixes and adding the cached personal upstream view. Previous version:
`1.21.4+archivum-recovery2`. The live API, authenticated browser and Git/LFS/release
checks passed. Both recurring timers and jobs resumed. The authoritative
completion record is `upgrade-complete.json` below.

## Build

- Upstream source: tag `v28.1.0`, commit
  `4ebd5e319b6a9e629bfd7a04292a6fe85b08dee9`.
- Recovery port: `c21b9a9` in the local Gitea checkout.
- Cached source interface and media cache: `a774530`.
- Version: `28.1.0+archivum-recovery3.upstream4`.
- Image: `archivum/gitea:28.1.0-recovery3-upstream4-20261013`.
- Image ID:
  `sha256:98b91d107d1b30bcdfa8e85ec0ccca91889e7a78b60d409e93047b3e98a0adb1`.
- ARM64 executable SHA-256:
  `fa709c44b5a1efa4c4ff9b8d4cefd43e0833ef85738d895e41bd5f7d9ac870f0`.
- Verified intermediate image:
  `archivum/gitea:28.1.0-recovery3-20261013`, ID
  `sha256:fa217fe2907cef32ae0f04a3dc54b2b0afa2be03dda9c6e5852c9f7399dd2b88`.
- Intermediate static executable SHA-256:
  `9c896fb9e9617a730328872e789ca49f416fa242afe7530a54025a5e91639c0d`.

The private Compose override remains
`/home/vertis/.config/archivum/gitea-recovery.compose.yml`, applied to the
existing `/home/vertis/archivum/gitea-docker-compose.yml` with project
`archivum`, service `server`. The original checkout and PostgreSQL 14 container
are preserved. No database credentials are embedded in the image or patches.

The two recovery patches retain comment/PR retries and the verified release
asset cache. The old review-import deadlock workaround was not reapplied over
the new upstream implementation, which already uses the corrected context and
Git access pattern.

## Private rollback data and receipts

On the Pi, all operation files live under:

```
/home/vertis/.local/share/archivum/gitea-upgrade-20261013/
```

- `backup/data/`: independent file copy of the active Gitea data and Git volume.
- `before-upgrade.dump`: final PostgreSQL custom-format dump after stopping
  Gitea and archive writers.
- `before-upgrade.catalog`: validated dump catalog.
- `consistent-backup.json`: database counts, selected ref hashes and dump hash.
- `app.ini.before`, `compose.before.yml`, `compose-override.before.yml`:
  private original settings.
- `app.ini.upgraded-before-upstream`: new-version settings before enabling the
  custom interface and local media rewriting.
- `rehearsal-ok.json`, `web-rehearsal-ok.json`, `feature-browser-ok.json`:
  isolated migration, API and offline browser verification.
- `cutover.py`, `cutover-status.json`, `upgrade-complete.json`:
  guarded one-time deployment and its stage/completion records.
- `final-rsync.log`: consistent volume delta results.
- `static-baseline-verified.json`: intermediate binary/image hashes and actual
  container CLI startup checks for both images.
- `live-verification.json`: final live browser and Git/LFS/release smoke checks.
- `gitea-v28.1.0.tar.gz`: the upstream source archive, SHA-256
  `0038bf9de9556d552710798ec8ded0887a6f134e19c40694a9914c9160035a48`.
  The two custom patches are retained in the deployed Archivum checkout.

The volume copy intentionally excludes `/data/archivum-import` and
`/data/archivum-recovery`. Those immutable original sources and retained recovery
artifacts stay in place. Hardlinked release bytes needed by Gitea are copied
through their active attachment paths, so excluding the source cache does not
omit the active attachments. These are rollback copies on the Pi's same NVMe,
not an independent off-device disaster backup.

## Cutover and recovery

`archivum-gitea-cutover.service` waits for the initial file copy, then stops the
selected/upstream jobs and Gitea. A final successful rsync makes the data copy
consistent, followed by the database dump. That final dump is restored into
`rollback_check` on the isolated `archivum-upgrade-db` container and its counts
are compared before proceeding.

The service first deploys the base `28.1.0+archivum-recovery3` build and checks
version, authentication, repositories, database counts and preserved refs.
It then enables the cached interface, deploys the reviewed image, repeats the
checks, tests Git HTTP and resumes the two recurring timers and jobs. The
review receipt pins the exact image ID, so a different image under the same tag
does not silently pass the preflight.

If only the custom interface needs reverting, use the preserved base 28.1.0
image and `app.ini.upgraded-before-upstream`, with Gitea stopped during the
change. Reverting to 1.21.4 requires restoring the **paired old database and
data/configuration backup**; switching only the image is not a supported
downgrade. Stop all writers before any restore and inspect the recorded stage.
The script refuses to restart a cutover after `cutover-started.json` exists,
so an interrupted operation cannot overwrite its own rollback snapshot.

The first intermediate image could not execute in Alpine because its Go binary
was dynamically linked. It never started Gitea or migrated the database. The
binary was rebuilt with `CGO_ENABLED=0`, and both actual Docker images passed
their CLI version checks before continuing. The explicit
`--resume-base-deployment` recovery path checks the stopped container, recorded
stage, database counts, refs, backup hash, restored backup counts and reviewed
image ID. It resumes after the backup rather than replacing it. The successful
resume ran as `archivum-gitea-cutover-resume.service`; the production database
finished at schema version 358.

```sh
./scripts/pi.sh 'sudo cat ~/.local/share/archivum/gitea-upgrade-20261013/cutover-status.json'
./scripts/pi.sh 'sudo journalctl -u archivum-gitea-cutover.service -n 30 --no-pager'
./scripts/pi.sh 'sudo journalctl -u archivum-gitea-cutover-resume.service -n 30 --no-pager'
./scripts/pi.sh 'systemctl list-timers archivum-selected.timer archivum-upstream.timer --no-pager'
```

## Verification scope

The isolated and live migrations preserved 3,595 repositories, 7,227 issues, 9,817
comments, 1,192 attachments and 59,408 release/tag records. The feature was
tested with the original Git and attachment directories mounted read-only.
Authenticated Git HTTP passed; a 45-byte LFS object matched its SHA-256, and a
64 KiB range of an Artcraft installer was served successfully. These are upgrade
smoke checks, not a replacement for the separate full archive audits.

The browser checks cover the overview, stars, mirror-elmo comparisons, activity,
cached repository/event detail pages and Artcraft's repository. Desktop and
390-pixel mobile layouts have no horizontal overflow or JavaScript errors.
All 17 tested images remained accessible after removing the preview server's
internet connection; their cached file hashes also matched their receipts.
No browser request went to a third-party origin.

The live deployment passed the same browser routes on desktop and mobile,
including all 17 cached images, with zero external requests or JavaScript
errors. Git HTTP, the LFS object's full SHA-256 and the Artcraft installer's
64 KiB prefix matched the preview results. The final stopped-server volume
copy contains 395,223,225,755 logical bytes. The final PostgreSQL dump SHA-256 is
`a60ee4e409b332b1e2054d83ff14fe752fdf419de2ec96bb3ff6dd4d0469b872`;
restoring that exact dump into the isolated database passed the count checks.

Source/coverage, hourly refresh and image capture behavior are described in
[upstream-view.md](upstream-view.md). Existing Git/LFS per-repository failures
and Storytold recovery checkpoints remain separate from this upgrade.

The later `upstream5` interface correction includes every local repository and
uses neutral archive labels; its deployment record is in
[upstream-view.md](upstream-view.md#full-archive-correction--2026-10-13).

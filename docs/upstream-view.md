# Cached upstream view

The personal Gitea fork has a combined organization/repository view at
`/upstream`, covering every local repository plus tracked sources awaiting
archive. It includes source star counts, the authenticated account's stars,
source activity, and comparisons against saved archive baselines.
It is available only to the Gitea administrator. Git pushes from the backup
script remain visible through `/?local=1`.

## Collector and schedule

`archivum-upstream.timer` runs hourly with up to three minutes of jitter. Its
independent service reads `/home/vertis/.config/archivum/selected.toml`, checks
the GitHub account identity, and collects the configured organizations, users,
explicit repositories, current stars, Storytold and recorded mirror-elmo source
remotes. Known sources remain in the catalog after unstars or disappearance.

Every refresh first reconciles the full paginated Gitea inventory. Local
repositories are included even when absent from the selected source set,
including old imports and additional recovery copies. This stage does not
contact source providers, and its result survives a later upstream failure.
The **Local repositories** count opens the local-only subset. The owner filter
includes every catalog owner, rather than highlighting just configured source
organizations.

Untracked local repositories are labelled **Upstream not tracked**. Their
local commit and any recorded original URL are retained; no GitHub identity or
upstream star count is inferred from their Gitea name. Recorded source links
exclude credentials and query strings. This inclusion does not automatically
add repositories to the Git/LFS synchronization selection.

The collector reads sources and Gitea; it never changes upstream stars or
repositories. It writes the catalog atomically at:

```
/var/lib/docker/volumes/archivum_gitea/_data/gitea/archivum/upstream.json
```

Gitea reads that file locally. Browsing and searching the catalog makes no
source API calls. A failed refresh leaves the previous catalog available. The
UI flags partial collections, unknown comparisons and data older than three
hours. Missing branch responses preserve the previous observed commit and
its check time, without claiming the local branch is current.

Collector state is under `/home/vertis/.local/share/archivum/upstream/`:

- `source-cache.json`: source repository API responses.
- `baseline-heads.json`: original mirror-elmo HEADs.
- `provider-events.json`: retained raw provider event payloads.
- `activity-history.json`: accumulated normalized observations.
- `refresh-status.json`: latest attempt, counts and collection errors.

The web catalog displays the latest 3,000 observed events. Provider feeds expose
limited recent history, so this is not a reconstruction of all historical
GitHub activity. Full event payloads and the accumulated history remain on disk.
Commit messages, issue/comment/review/release text present in events, source
metadata and star state are cached. Event text is displayed without executing
HTML or fetching embedded media. Only configured GitHub sources are currently
collected; the data model also records provider and host for future adapters.

## Links and images

Repository links open local repositories when present; activity links open
cached detail pages. **View original** explicitly opens the upstream website.
A source commit that is not yet mirrored has a cached message but no claimed
local diff. Comparisons link to local Git objects only when the observed
default-branch commit is present locally.

The fork also uses Gitea's Camo rewriting with a local persistent image cache.
On first viewing, an external README/issue image is downloaded by the server
and retained under `/data/gitea/archivum/media/`. Subsequent views read local
bytes even if the source disappears. Each capture has a JSON receipt with URL,
content type, byte count, SHA-256 and capture time. There is no automatic expiry
or eviction. Preserve this directory in backups.

Unseen images are not automatically predownloaded. Unavailable images have no
remote fallback. Downloads are restricted to public HTTP(S) hosts on standard
ports, including redirects; private IPs and DNS rebinding are blocked. Each
image has a 20 MiB limit and a 20-second download timeout. SVGs are served with
a restrictive sandbox policy. Responsive pictures use the cached fallback
image. Video files and arbitrary linked websites are outside this image cache.

The private app.ini uses `[archivum] ENABLED=true, HOME=true`, and `[camo]
ENABLED=true, ALWAYS=true, SERVER_URL=<Gitea root>/upstream/media`, with a random
private HMAC key. Do not use a third-party image proxy in its place.

## Git backup remains independent

The daily `archivum-selected.timer` still updates Git refs and LFS. Its existing
saved inventory must finish before it discovers new stars for Git backup.
The hourly catalog discovers stars independently, so newly starred sources
can appear as awaiting archive. Matching default branches are not equivalent
to completed checks of all refs, LFS, metadata and release assets.

**Changes since archived** compares source default branches with saved archive
baselines. Imported mirror-elmo repositories use their preserved original HEADs;
other local repositories retain their first observed local HEAD, keyed by Gitea
repository ID. Subsequent refreshes do not advance that baseline. Import names
appear only as provenance in repository details. Missing baseline/source heads
are not treated as matches. Branch deletions and non-default-branch-only changes
are outside this comparison.

## Operations

```sh
./scripts/pi.sh 'systemctl list-timers archivum-upstream.timer --no-pager'
./scripts/pi.sh 'sudo journalctl -u archivum-upstream.service -n 30 --no-pager'
./scripts/pi.sh 'sudo cat ~/.local/share/archivum/upstream/refresh-status.json'
./scripts/pi.sh 'sudo systemctl start --no-block archivum-upstream.service'
./scripts/pi.sh 'sudo python3 /home/vertis/dev/archivum/scripts/refresh_upstream.py --config /home/vertis/.config/archivum/selected.toml --local-only'
```

The service lock prevents overlap. Its timeout is 50 minutes, and the last
good catalog survives termination. Metadata and image cache storage are
separate from the immutable original sources and verified release-asset cache.

The Gitea checkout is `/Users/vertis/Documents/dev/gitea`, on
`feat/archivum-upstream-view`, based on upstream tag `v28.1.0` at
`4ebd5e319b6a9e629bfd7a04292a6fe85b08dee9`.
The recovery port is commit `c21b9a9`; the cached interface is `a774530`, with
full local archive support and neutral comparison labels in `5b4cca6`.
Their portable patches are also retained in this repository as
`scripts/gitea-28.1.0-recovery.patch` and
`scripts/gitea-28.1.0-upstream.patch`, followed by
`scripts/gitea-28.1.0-archive-view.patch`, to apply in that order with `git am`.
Build frontend assets before the `bindata` backend. With the checked-in lockfile,
`npx --yes pnpm@12.6.0 exec vite build` works around this Mac's stale Corepack
launcher. Build the ARM64 Go backend with `CGO_ENABLED=0`, `TAGS=bindata`, and
an explicit `GITEA_VERSION` retaining `archivum-recovery` for the recovery
worker's version guard. After template/asset-only changes, run
`make generate TAGS=bindata` and explicitly rebuild with
`CGO_ENABLED=0 go build -tags bindata -ldflags '-s -w -X main.Version=28.1.0+archivum-recovery3.upstream5 -X main.Tags=bindata' -o gitea .`;
the Makefile executable target does not notice every embedded-asset change.
The official Docker base is pinned to digest
`sha256:f505a0d3a41323b786e05942fc7a4075e07ae7c169fd9485649aa55ee543a21a`.

Validation includes the Python collector tests, Gitea catalog/media/markup
tests, `TestArchivumAccessAndRendering`, Go/CSS/template lint, and browser
checks with third-party requests blocked. The isolated preview was also
tested without internet access after capturing Artcraft's images.

## Full archive correction — 2026-10-13

The `upstream5` build deployed at 09:28:21 UTC fixes the omission of 301 local
repositories from the source-driven catalog. At deployment, its 3,595 distinct
local repository IDs exactly matched the database. The full catalog contains
3,889 entries, including 294 tracked sources awaiting archive. Local repositories
with untracked sources retain their own identity, including additional copies
of a tracked source. All owners are available in the filter.

The main labels are **Your archive**, **Archive**, and **Changes since archived**;
individual import names appear only in baseline provenance. Existing original
snapshots are preserved. Source selection and Git backup jobs are unchanged.

Image: `archivum/gitea:28.1.0-recovery3-upstream5-20261013`.
Image ID: `sha256:340fa229529328560a76d23d0b6fb0a6b83276c1c3edc2779572ca5e6ca3d239`.
Binary SHA-256: `f77afe30b4b3076247ce97e3b28ea89a7a470e28474ed3dc84855f0e806df3d8`.
This update leaves the database at schema 358. Repository, issue, comment,
attachment and release counts matched before/after deployment.

Private operation records, prior collector/catalog/deployment settings and
verification receipts are in
`/home/vertis/.local/share/archivum/gitea-archive-view-20261013/`.
The previous `upstream4` image is retained. Tests cover all 32 Python cases,
Gitea catalog tests, the rendering/access integration test, Go and template
lint, previously omitted organizations, local repository links, mobile layouts,
cached images, Git HTTP, LFS and the Artcraft installer range smoke check.

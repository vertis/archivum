# Archivum

**Alpha Software Warning**: Please note that Archivum is currently in alpha. It may contain bugs and incomplete features. We welcome contributions and feedback to improve it.

Archivum is a Rust application designed to mirror GitHub repositories for specified users or organizations. It supports operations like downloading, uploading, and managing repositories. It currently supports downloading from GitHub and uploading to Gitea.

[**Archivum** (_Latin_)](https://en.wiktionary.org/wiki/archivum): public records office; archives; archive room.

## Motivation

As a developer and open-source enthusiast, I deeply value the wealth of knowledge and collaborative spirit found within the GitHub community. However, I've witnessed instances where valuable repositories and user accounts have been taken down due to DMCA claims or other legal issues, often without proper consideration for the public interest.

This experience, coupled with the inspiring work of the Long Now Foundation, has motivated me to create Archivum. The Long Now Foundation promotes long-term thinking and responsibility, encouraging society to consider the bigger picture and the long-term consequences of our actions. In the spirit of their mission, Archivum is designed to be a durable solution for mirroring and preserving GitHub repositories.

By making it easy to create backups of important projects and contributions, Archivum aims to ensure that this knowledge remains accessible and resilient in the face of potential censorship or erasure. I believe that the open-source community thrives on the free exchange of ideas and information, and Archivum is one of my contributions to this cause.

Through features like automated mirroring and the ability to upload to alternative platforms, Archivum is designed to be a reliable and long-lasting solution for preserving the history and progress of software development. It's my hope that this tool will serve the community by promoting the longevity and accessibility of open-source projects for years to come, embodying the principles championed by the Long Now Foundation.

## Features

- **Download Repositories**: Download all repositories for a specified user or organization.
- **Upload Repositories**: Upload mirrored repositories to a specified destination.
- **Repository Management**: Automatically create organizations and repositories if they do not exist at the destination.

## Requirements

- Rust
- Cargo
- Git
- GitHub CLI

## Installation

### From Source

Clone the repository and build the project:

```bash
git clone https://github.com/vertis/archivum.git
cd archivum
cargo build --release
```

### From Releases

You can download pre-built binaries for your platform from the [GitHub Releases page](https://github.com/vertis/archivum/releases).

## Releases and Deployment

This project uses GitHub Actions to automatically build and release binaries for multiple platforms when a new release tag is pushed.

### Supported Platforms

- Linux (AMD64 and ARM64)
- macOS (AMD64 and ARM64)
- Windows (AMD64)

### Creating a Release

To create a new release:

1. Tag the commit you want to release:

   ```bash
   git tag -a v0.1.0 -m "Release v0.1.0"
   ```

2. Push the tag to GitHub:

   ```bash
   git push origin v0.1.0
   ```

3. GitHub Actions will automatically build the binaries for all platforms and attach them to the release.

### Building for Specific Platforms

You can use the included build script to build for a specific target:

```bash
./scripts/build.sh x86_64-unknown-linux-gnu
```

For Linux builds, you can use musl targets for better portability across different Linux distributions:

```bash
./scripts/build.sh x86_64-unknown-linux-gnu true
```

This creates statically linked binaries that don't depend on specific glibc versions, making them more portable across different Linux distributions.

If no target is specified, it will build for your current architecture.

## Usage

### Preservation snapshots, including GitHub metadata

`archivum archive -c config.storytold.toml` uses Gitea's GitHub migration API to
import Git history, Git LFS objects, available wikis, issues and comments, labels,
milestones, pull requests and reviews, and releases with uploaded assets. Both
`gh` authentication and a Gitea API token are required. See
`config.storytold.toml.example` and [the Pi runbook](docs/pi-runbook.md).

Imports are private, non-mirroring snapshots: subsequent upstream deletion or
force pushes cannot automatically remove the imported history. A rerun resumes
the initial import; it does **not** refresh an already imported snapshot.
Existing repositories without a matching successful checkpoint are never
overwritten. Use a separate Gitea instance or explicitly plan a new destination
for a later independent snapshot.

`output_dir/archive-report.json` records the selected repositories, source
metadata, destination IDs, and per-repository import outcomes. Failed imports
produce a nonzero exit code and do not prevent attempts on the remaining
repositories. The report records successful API imports, **not** an independent
integrity audit. Verify Git refs, object integrity, release assets, and metadata
counts before calling a backup complete.

Coverage depends on the Gitea version and what GitHub exposes to the authenticated
account. GitHub Discussions, Actions artifacts/logs, packages, private settings,
and the contents of external links or issue attachments are not covered by this
command. Submodule definitions are preserved, but independently hosted submodule
repositories must be included separately in the configuration. GitHub-hosted
metadata is converted to Gitea's data model, not retained as a raw API export.

The Dockerfile can build a CLI image (`docker build -t archivum .`) or an ARM64
binary for the Pi without compiling on its nearly-full disk:

```sh
docker build --platform linux/arm64 --target binary --output type=local,dest=target/pi .
```

When using the CLI image, mount the configuration, output directory, and GitHub
CLI authentication directory, or supply `GH_TOKEN` at runtime. Credentials and
existing mirrors are excluded from the image build context.

Archivum supports several commands for mirroring and downloading repositories. Each command can be run with an optional configuration file. If no configuration file is specified, it will use the default `config.toml` in the current directory.

### Mirror Repositories

For recurring preservation updates on the recovered Pi, use the job described
in [the Pi runbook](docs/pi-runbook.md#recurring-selected-archives). Its private
`selected.toml` includes the saved organization selection and GitHub stars.
`scripts/sync_selected.py` refreshes Git and LFS, retains displaced Git tips,
verifies the destination, and records each result. It requires Python 3.11+,
Git LFS, GitHub CLI authentication, and local access to the Pi's Gitea volume.
It does not refresh GitHub issue/review/release metadata; the `archive` workflow
above handles that separate scope. The legacy `mirror` command below uses exact
mirror pushes and can remove destination refs, so it is not the scheduled job.

To mirror repositories based on the configuration file:

```bash
cargo run -- mirror [-c <CONFIG_FILE>] [--new-only]
```

If you've set `include_starred = true` in your config, this will also mirror your starred repositories.

### Download Repositories

To download repositories based on the configuration file:

```bash
cargo run -- download [-c <CONFIG_FILE>] [--new-only]
```

If you've set `include_starred = true` in your config, this will also download your starred repositories.

### Upload Repositories

To upload repositories based on the configuration file:

```bash
cargo run -- upload [-c <CONFIG_FILE>]
```

### Configuration File

The configuration file (default: `config.toml`) should contain the necessary settings for the GitHub source and the destination (e.g., Gitea). Make sure to set up this file correctly before running any commands.

Example `config.toml`:

```toml
# List of GitHub users to mirror
users = ["user1", "user2"]

# List of GitHub organizations to mirror
organizations = ["org1", "org2"]

# List of specific repositories to mirror (in the format "owner/repo")
repositories = ["owner1/repo1", "owner2/repo2"]

# Whether to include your starred repositories (true/false)
include_starred = false

# Output directory for mirrored repositories
output_dir = "/path/to/output/directory"

# Gitea configuration (optional)
[gitea]
url = "https://gitea.example.com"
token = "your_gitea_api_token"
username = "your_gitea_username"
password = "your_gitea_password"
```

## Configuration

Ensure that your `.gitignore` is set up to ignore the appropriate directories and files:

```plaintext
/target
mirror
```

## Contributing

Contributions are welcome! Please fork the repository and open a pull request with your changes.

## License

This project is licensed under the terms of the MIT license. For more details, please see the [LICENSE](LICENSE) file.

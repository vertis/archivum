use anyhow::{anyhow, Result};
use archivum::config::Config;
use archivum::utils;
use clap::{Parser, Subcommand};
use log::{debug, error, info};
use crate::commands::{download, download_repo, download_starred, mirror, upload};

#[derive(Parser)]
#[command(author, version, about, long_about = None)]
struct Cli {
    #[command(subcommand)]
    command: Commands,
}

#[derive(Subcommand)]
enum Commands {
    Download { user_or_org: String },
    Mirror { repo: String },
    #[command(flatten)]
    Download(download::Args),
    #[command(flatten)]
    DownloadRepo(download_repo::Args),
    #[command(flatten)]
    DownloadStarred(download_starred::Args),
    #[command(flatten)]
    Upload(upload::Args),
    #[command(flatten)]
    Mirror(mirror::Args),
}

#[tokio::main]
async fn main() -> Result<()> {
    env_logger::init();

    let cli = Cli::parse();

    let config = Config::load("config.toml")?;

    match cli.command {
        Commands::Download { user_or_org } => download_repos(&config, &user_or_org).await?,
        Commands::Mirror { repo } => mirror_repo(&config, &repo).await?,
        Commands::Download(args) => download::run(args, &config).await?,
        Commands::DownloadRepo(args) => download_repo::run(args, &config).await?,
        Commands::DownloadStarred(args) => download_starred::run(args, &config).await?,
        Commands::Upload(args) => upload::run(args, &config).await?,
        Commands::Mirror(args) => mirror::run(args, &config).await?,
    }

    Ok(())
}

// ... (rest of the file remains the same)

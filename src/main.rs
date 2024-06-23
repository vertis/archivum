use anyhow::{anyhow, Result};
use archivum::config::Config;
use archivum::utils;
use clap::{Parser, Subcommand};
use log::{debug, error, info};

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
    // Other subcommands...
}

#[tokio::main]
async fn main() -> Result<()> {
    env_logger::init();

    let cli = Cli::parse();

    let config = Config::load("config.toml")?;

    match cli.command {
        Commands::Download { user_or_org } => download_repos(&config, &user_or_org).await?,
        Commands::Mirror { repo } => mirror_repo(&config, &repo).await?,
        // Other subcommand handlers...
    }

    Ok(())
}

async fn download_repos(config: &Config, user_or_org: &str) -> Result<()> {
    info!("Starting download process for user/organization: {}", user_or_org);

    let repos = utils::get_repositories(user_or_org)
        .await
        .map_err(|e| {
            error!("Failed to fetch repositories for {}: {}", user_or_org, e);
            anyhow!("Failed to fetch repositories for {}", user_or_org)
        })?;

    debug!("Fetched {} repositories for {}", repos.len(), user_or_org);

    let output_dir = config.base_dir.join(user_or_org);
    std::fs::create_dir_all(&output_dir)?;

    for repo in &repos {
        let (user_or_org, repo_name) = split_repo_name(repo).map_err(|e| {
            error!("Invalid repository name format for '{}': {}", repo, e);
            anyhow!("Invalid repository name format for '{}'", repo)
        })?;
        let repo_path = output_dir.join(format!("{}/{}", user_or_org, repo_name));

        info!("Processing repository: {}/{}", user_or_org, repo_name);

        if repo_path.exists() {
            // Update the existing repository
            info!("Updating repository: {}", repo_name);
            update_repository(&repo_path, repo_name).await.map_err(|e| {
                error!("Failed to update repository '{}': {}", repo_name, e);
                anyhow!("Failed to update repository '{}'", repo_name)
            })?;
        } else {
            // Clone the repository
            info!("Cloning repository: {}", repo_name);
            clone_repository(user_or_org, repo_name, &repo_path).await.map_err(|e| {
                error!("Failed to clone repository '{}': {}", repo_name, e);
                anyhow!("Failed to clone repository '{}'", repo_name)
            })?;
        }
    }

    info!("Download process completed for user/organization: {}", user_or_org);

    Ok(())
}

async fn clone_repository(user_or_org: &str, repo_name: &str, repo_path: &Path) -> Result<()> {
    let repo_url = format!("https://github.com/{}/{}.git", user_or_org, repo_name);
    let _repo = Repository::clone(&repo_url, repo_path)?;
    Ok(())
}

async fn update_repository(repo_path: &Path, repo_name: &str) -> Result<()> {
    let repo = Repository::open(repo_path)?;
    repo.pull(None, None, None)?;
    Ok(())
}

fn split_repo_name(repo: &str) -> Result<(&str, &str)> {
    let parts: Vec<&str> = repo.split('/').collect();
    if parts.len() != 2 {
        return Err(anyhow!("Invalid repository name format. Expected 'user/repo'"));
    }
    Ok((parts[0], parts[1]))
}

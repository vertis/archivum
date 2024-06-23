use crate::config::{Config, GiteaConfig};
use crate::actions;
use crate::github::get_repositories;
use std::path::{Path, PathBuf};
use crate::gitea::{create_org_if_no_conflict, check_repo_exists, create_repo};
use futures::future::{self, FutureExt};

pub async fn execute(config: &Config) -> Result<(), Box<dyn std::error::Error + Send + Sync>> {
    let output_dir = Path::new(&config.output_dir);

    // Process users and organizations
    let mut tasks = Vec::new();
    for user_or_org in config.users.iter().chain(config.organizations.iter()) {
        let user_or_org = user_or_org.clone();
        let output_dir = output_dir.to_path_buf();
        let gitea_config = config.gitea.clone();
        tasks.push(process_user_or_org(user_or_org, output_dir, gitea_config).boxed());
    }

    // Process individual repositories
    for full_repo_name in &config.repositories {
        let full_repo_name = full_repo_name.clone();
        let output_dir = output_dir.to_path_buf();
        let gitea_config = config.gitea.clone();
        tasks.push(process_individual_repo(full_repo_name, output_dir, gitea_config).boxed());
    }

    // Wait for all tasks to complete
    future::try_join_all(tasks).await?;

    // Create Gitea organizations and repositories if configuration is provided
    if let Some(gitea_config) = &config.gitea {
        process_gitea_tasks(config, output_dir, gitea_config).await?;
    }

    Ok(())
}

async fn process_user_or_org(
    user_or_org: String,
    output_dir: PathBuf,
    gitea_config: Option<GiteaConfig>,
) -> Result<(), Box<dyn std::error::Error + Send + Sync>> {
    let repos = get_repositories(&user_or_org).await?;
    actions::process_repositories(&repos, &output_dir.join(&user_or_org).to_string_lossy(), &user_or_org, gitea_config.as_ref());
    Ok(())
}

async fn process_individual_repo(
    full_repo_name: String,
    output_dir: PathBuf,
    gitea_config: Option<GiteaConfig>,
) -> Result<(), Box<dyn std::error::Error + Send + Sync>> {
    let split: Vec<&str> = full_repo_name.split('/').collect();
    if split.len() == 2 {
        let user_or_org = split[0];
        let repo = split[1];
        actions::process_repositories(&[repo.to_string()], &output_dir.join(user_or_org).to_string_lossy(), user_or_org, gitea_config.as_ref());
    } else {
        eprintln!("Invalid repository name format: {}", full_repo_name);
    }
    Ok(())
}

async fn process_gitea_tasks(
    config: &Config,
    output_dir: &Path,
    gitea_config: &GiteaConfig,
) -> Result<(), Box<dyn std::error::Error + Send + Sync>> {
    for user_or_org in config.users.iter().chain(config.organizations.iter()) {
        // Check if the organization exists, create if not
        if let Err(e) = create_org_if_no_conflict(&gitea_config.url, &gitea_config.token, user_or_org).await {
            eprintln!("Failed to create organization {}: {}", user_or_org, e);
            continue;
        }

        let repos = get_repositories(user_or_org).await?;
        for repo in repos {
            process_gitea_repo(gitea_config, user_or_org, &repo, output_dir).await?;
        }
    }

    // Process individual repositories for Gitea upload
    for full_repo_name in &config.repositories {
        let split: Vec<&str> = full_repo_name.split('/').collect();
        if split.len() == 2 {
            let user_or_org = split[0];
            let repo = split[1];
            process_gitea_repo(gitea_config, user_or_org, repo, output_dir).await?;
        }
    }

    Ok(())
}

async fn process_gitea_repo(
    gitea_config: &GiteaConfig,
    user_or_org: &str,
    repo: &str,
    output_dir: &Path,
) -> Result<(), Box<dyn std::error::Error + Send + Sync>> {
    // Check if the repository exists within the organization, create if not
    if !check_repo_exists(&gitea_config.url, &gitea_config.token, user_or_org, repo).await {
        if create_repo(&gitea_config.url, &gitea_config.token, user_or_org, repo).await {
            println!("Repository {}/{} created successfully.", user_or_org, repo);
        } else {
            eprintln!("Failed to create repository {}/{}.", user_or_org, repo);
            return Ok(());
        }
    }

    // Push the repository to Gitea
    let repo_path = output_dir.join(user_or_org).join(repo);
    if let Err(e) = actions::push_to_gitea(gitea_config, &repo_path.to_string_lossy(), user_or_org, repo) {
        eprintln!("Failed to push repository {}/{} to Gitea: {}", user_or_org, repo, e);
    } else {
        println!("Successfully pushed repository {}/{} to Gitea.", user_or_org, repo);
    }

    Ok(())
}

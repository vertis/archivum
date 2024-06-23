use duct::cmd;
use std::path::Path;
use crate::config::GiteaConfig;

pub fn process_repositories(repos: &[String], output_dir: &str, user_or_org: &str, gitea_config: Option<&GiteaConfig>) {
    for repo in repos {
        println!("Processing repository: {}/{}", user_or_org, repo);
        process_repository(repo, output_dir, user_or_org, gitea_config);
    }
}

fn process_repository(repo: &str, output_dir: &str, user_or_org: &str, gitea_config: Option<&GiteaConfig>) {
    let repo_path = format!("{}/{}.git", output_dir, repo);
    let repo_dir = Path::new(&repo_path);

    if let Some(config) = gitea_config {
        if check_repo_exists_in_gitea(config, user_or_org, repo) {
            clone_from_gitea(config, user_or_org, repo, &repo_path);
        } else {
            clone_from_github(user_or_org, repo, &repo_path);
        }
    } else {
        clone_from_github(user_or_org, repo, &repo_path);
    }

    if repo_dir.exists() {
        update_repository(&repo_path, repo);
    }

    if let Some(config) = gitea_config {
        if let Err(e) = push_to_gitea(config, &repo_path, user_or_org, repo) {
            eprintln!("Failed to push repository to Gitea: {}", e);
        }
    }
}

fn check_repo_exists_in_gitea(config: &GiteaConfig, user_or_org: &str, repo: &str) -> bool {
    let client = reqwest::blocking::Client::new();
    let url = format!("{}/api/v1/repos/{}/{}", config.url, user_or_org, repo);
    
    match client.get(&url)
        .header("Authorization", format!("token {}", config.token))
        .send() {
        Ok(response) => response.status().is_success(),
        Err(_) => false,
    }
}

fn clone_from_gitea(config: &GiteaConfig, user_or_org: &str, repo: &str, repo_path: &str) {
    let gitea_url = format!("{}/{}/{}.git", config.url, user_or_org, repo);
    if let Err(e) = cmd!("git", "clone", "--mirror", &gitea_url, repo_path).run() {
        eprintln!("Failed to clone repository from Gitea {}: {}", repo, e);
    }
}

fn clone_from_github(user_or_org: &str, repo: &str, repo_path: &str) {
    if let Err(e) = cmd!(
        "git",
        "clone",
        "--mirror",
        &format!("https://github.com/{}/{}.git", user_or_org, repo),
        repo_path
    )
    .run()
    {
        eprintln!("Failed to clone repository from GitHub {}: {}", repo, e);
    }
    // Initialize and fetch LFS objects after cloning
    if let Err(e) = cmd!("git", "lfs", "install").run() {
        eprintln!(
            "Failed to initialize Git LFS for repository {}: {}",
            repo, e
        );
    }
    if let Err(e) = cmd!("git", "lfs", "fetch", "--all", repo_path).run() {
        eprintln!("Failed to fetch LFS objects for repository {}: {}", repo, e);
    }
}

fn download_from_gitea(config: &GiteaConfig, org_name: &str, repo_name: &str, repo_path: &str) {
    let gitea_url = format!("{}/{}/{}.git", config.url, org_name, repo_name);
    if let Err(e) = cmd!("git", "clone", "--mirror", &gitea_url, repo_path).run() {
        eprintln!("Failed to download repository from Gitea {}: {}", repo_name, e);
    }
}

fn update_repository(repo_path: &str, repo: &str) {
    if let Err(e) = cmd!("git", "--git-dir", repo_path, "fetch", "--all").run() {
        eprintln!("Failed to fetch changes for repository {}: {}", repo, e);
    }
    // Handle LFS objects after fetching changes
    if let Err(e) = cmd!("git", "lfs", "fetch", "--all", repo_path).run() {
        eprintln!("Failed to fetch LFS objects for repository {}: {}", repo, e);
    }
}

fn clone_repository(user_or_org: &str, repo: &str, repo_path: &str) {
    if let Err(e) = cmd!(
        "git",
        "clone",
        "--mirror",
        &format!("https://github.com/{}/{}.git", user_or_org, repo),
        repo_path
    )
    .run()
    {
        eprintln!("Failed to clone repository {}: {}", repo, e);
    }
    // Initialize and fetch LFS objects after cloning
    if let Err(e) = cmd!("git", "lfs", "install").run() {
        eprintln!(
            "Failed to initialize Git LFS for repository {}: {}",
            repo, e
        );
    }
    if let Err(e) = cmd!("git", "lfs", "fetch", "--all", repo_path).run() {
        eprintln!("Failed to fetch LFS objects for repository {}: {}", repo, e);
    }
}

pub fn push_to_gitea(config: &GiteaConfig, repo_path: &str, org_name: &str, repo_name: &str) -> Result<(), Box<dyn std::error::Error>> {
    let gitea_url = format!("{}/{}/{}.git", config.url, org_name, repo_name);
    let authenticated_url = format!("http://{}:{}@{}", config.username, config.password, &gitea_url[7..]);
    cmd!("git", "--git-dir", repo_path, "push", "--mirror", authenticated_url).run()?;
    Ok(())
}

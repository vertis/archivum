use duct::cmd;
use std::path::Path;
use crate::config::GiteaConfig;
use crate::gitea;

pub fn process_repositories(repos: &[String], output_dir: &str, user_or_org: &str, gitea_config: Option<&GiteaConfig>) {
    for repo in repos {
        println!("Processing repository: {}/{}", user_or_org, repo);
        process_repository(repo, output_dir, user_or_org, gitea_config);
    }
}

fn process_repository(repo: &str, output_dir: &str, user_or_org: &str, gitea_config: Option<&GiteaConfig>) {
    let repo_path = format!("{}/{}.git", output_dir, repo);
    let repo_dir = Path::new(&repo_path);

    if repo_dir.exists() {
        update_repository(&repo_path, repo);
    } else {
        clone_from_github(user_or_org, repo, &repo_path);
    }

    if let Some(config) = gitea_config {
        ensure_gitea_repo_exists(config, user_or_org, repo);
        if let Err(e) = push_to_gitea(config, &repo_path, user_or_org, repo) {
            eprintln!("Failed to push repository to Gitea: {}", e);
        }
    }
}

fn ensure_gitea_repo_exists(config: &GiteaConfig, user_or_org: &str, repo: &str) {
    if !gitea::check_repo_exists(&config.url, &config.token, user_or_org, repo) {
        if gitea::create_repo(&config.url, &config.token, user_or_org, repo) {
            println!("Created new repository in Gitea: {}/{}", user_or_org, repo);
        } else {
            eprintln!("Failed to create repository in Gitea: {}/{}", user_or_org, repo);
        }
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

fn update_repository(repo_path: &str, repo: &str) {
    if let Err(e) = cmd!("git", "--git-dir", repo_path, "fetch", "--all").run() {
        eprintln!("Failed to fetch changes for repository {}: {}", repo, e);
    }
    // Handle LFS objects after fetching changes
    if let Err(e) = cmd!("git", "lfs", "fetch", "--all", repo_path).run() {
        eprintln!("Failed to fetch LFS objects for repository {}: {}", repo, e);
    }
}

pub fn push_to_gitea(config: &GiteaConfig, repo_path: &str, org_name: &str, repo_name: &str) -> Result<(), Box<dyn std::error::Error>> {
    let authenticated_url = format!("http://{}:{}@{}/{}/{}.git", 
        config.username, 
        config.password, 
        config.url.trim_start_matches("http://"),
        org_name, 
        repo_name
    );
    cmd!("git", "--git-dir", repo_path, "push", "--mirror", authenticated_url).run()?;
    Ok(())
}

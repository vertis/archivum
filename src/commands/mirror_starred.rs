use crate::actions;
use crate::github::get_starred_repositories;
use crate::config::Config;
use std::path::Path;

pub fn execute(config: &Config) -> Result<(), Box<dyn std::error::Error>> {
    let output_dir = Path::new(&config.output_dir);

    let starred_repos = get_starred_repositories()?;

    println!("Mirroring starred repositories:");
    for full_repo_name in &starred_repos {
        let split: Vec<&str> = full_repo_name.split('/').collect();
        if split.len() == 2 {
            let user_or_org = split[0];
            let repo = split[1];
            let repo_output_dir = output_dir.join(user_or_org);
            println!("Processing repository: {}/{}", user_or_org, repo);
            actions::process_repositories(&[repo.to_string()], &repo_output_dir.to_string_lossy(), user_or_org, config.gitea.as_ref())
                .map_err(|e| format!("Error processing repository {}/{}: {}", user_or_org, repo, e))?;
        } else {
            eprintln!("Invalid repository name format: {}", full_repo_name);
        }
    }

    Ok(())
}

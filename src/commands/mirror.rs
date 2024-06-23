use crate::config::Config;
use crate::actions;
use crate::github::{get_repositories, get_starred_repositories};
use std::path::Path;

pub async fn execute(config: &Config) -> Result<(), Box<dyn std::error::Error>> {
    let output_dir = Path::new(&config.output_dir);

    // Process users
    for user in &config.users {
        let repos = get_repositories(user)?;
        actions::process_repositories(&repos, &output_dir.join(user).to_string_lossy(), user);
    }

    // Process organizations
    for org in &config.organizations {
        let repos = get_repositories(org)?;
        actions::process_repositories(&repos, &output_dir.join(org).to_string_lossy(), org);
    }

    // Process individual repositories
    for full_repo_name in &config.repositories {
        let split: Vec<&str> = full_repo_name.split('/').collect();
        if split.len() == 2 {
            let user_or_org = split[0];
            let repo = split[1];
            actions::process_repositories(&[repo.to_string()], &output_dir.join(user_or_org).to_string_lossy(), user_or_org);
        } else {
            eprintln!("Invalid repository name format: {}", full_repo_name);
        }
    }

    Ok(())
}

use crate::config::Config;
use crate::actions;
use crate::github::get_repositories;
use std::path::Path;
use crate::gitea::{create_org_if_no_conflict, check_repo_exists, create_repo, mirror_push_repo};
use glob::glob;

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

    // Upload to Gitea if configuration is provided
    if let Some(gitea_config) = &config.gitea {
        for entry in glob(&format!("{}/**/*.git", output_dir.display()))? {
            match entry {
                Ok(repo_path) => {
                    let repo_name = repo_path.file_name().unwrap().to_str().unwrap();
                    let org_name = repo_path.parent().unwrap().file_name().unwrap().to_str().unwrap();

                    // Strip the .git from the end of repo_name if it exists
                    let repo_name = repo_name.strip_suffix(".git").unwrap_or(repo_name);

                    println!("Processing repository: {}", repo_name);

                    // Check if the organization exists, create if not
                    if let Err(e) = create_org_if_no_conflict(&gitea_config.api_url, &gitea_config.token, org_name).await {
                        eprintln!("Failed to create organization {}: {}", org_name, e);
                        continue;
                    }

                    // Check if the repository exists within the organization, create if not
                    if !check_repo_exists(&gitea_config.api_url, &gitea_config.token, org_name, repo_name).await {
                        if create_repo(&gitea_config.api_url, &gitea_config.token, org_name, repo_name).await {
                            println!("Repository {}/{} created successfully.", org_name, repo_name);
                        } else {
                            eprintln!("Failed to create repository {}/{}.", org_name, repo_name);
                            continue;
                        }
                    }

                    // Mirror push the repository
                    if let Err(e) = mirror_push_repo(&repo_path, &gitea_config.api_url, org_name, repo_name, &gitea_config.username, &gitea_config.password).await {
                        eprintln!("Failed to mirror push repository {}/{}: {}", org_name, repo_name, e);
                    } else {
                        println!("Successfully mirrored repository {}/{} to destination.", org_name, repo_name);
                    }
                },
                Err(e) => eprintln!("Error processing entry: {}", e),
            }
        }
    }

    Ok(())
}

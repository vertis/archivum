use crate::config::Config;
use crate::actions;
use crate::github::get_repositories;
use std::path::Path;
use crate::gitea::{create_org_if_no_conflict, check_repo_exists, create_repo};

pub async fn execute(config: &Config) -> Result<(), Box<dyn std::error::Error + Send + Sync>> {
    let output_dir = Path::new(&config.output_dir);

    let mut tasks = Vec::new();

    // Process users
    for user in &config.users {
        let user = user.clone();
        let output_dir = output_dir.to_path_buf();
        let gitea_config = config.gitea.clone();
        tasks.push(tokio::spawn(async move {
            let repos = get_repositories(&user).await?;
            actions::process_repositories(&repos, &output_dir.join(&user).to_string_lossy(), &user, gitea_config.as_ref());
            Ok::<_, Box<dyn std::error::Error + Send + Sync>>(())
        }));
    }

    // Process organizations
    for org in &config.organizations {
        let org = org.clone();
        let output_dir = output_dir.to_path_buf();
        let gitea_config = config.gitea.clone();
        tasks.push(tokio::spawn(async move {
            let repos = get_repositories(&org).await?;
            actions::process_repositories(&repos, &output_dir.join(&org).to_string_lossy(), &org, gitea_config.as_ref());
            Ok::<_, Box<dyn std::error::Error + Send + Sync>>(())
        }));
    }

    // Process individual repositories
    for full_repo_name in &config.repositories {
        let full_repo_name = full_repo_name.clone();
        let output_dir = output_dir.to_path_buf();
        let gitea_config = config.gitea.clone();
        tasks.push(tokio::spawn(async move {
            let split: Vec<&str> = full_repo_name.split('/').collect();
            if split.len() == 2 {
                let user_or_org = split[0];
                let repo = split[1];
                actions::process_repositories(&[repo.to_string()], &output_dir.join(user_or_org).to_string_lossy(), user_or_org, gitea_config.as_ref());
            } else {
                eprintln!("Invalid repository name format: {}", full_repo_name);
            }
            Ok::<_, Box<dyn std::error::Error + Send + Sync>>(())
        }));
    }

    // Wait for all tasks to complete
    for task in tasks {
        task.await??;
    }

    // Create Gitea organizations and repositories if configuration is provided
    if let Some(gitea_config) = &config.gitea {
        for user_or_org in config.users.iter().chain(config.organizations.iter()) {
            // Check if the organization exists, create if not
            if let Err(e) = create_org_if_no_conflict(&gitea_config.url, &gitea_config.token, user_or_org).await {
                eprintln!("Failed to create organization {}: {}", user_or_org, e);
                continue;
            }

            let repos = get_repositories(user_or_org).await?;
            for repo in repos {
                // Check if the repository exists within the organization, create if not
                if !check_repo_exists(&gitea_config.url, &gitea_config.token, user_or_org, &repo).await {
                    if create_repo(&gitea_config.url, &gitea_config.token, user_or_org, &repo).await {
                        println!("Repository {}/{} created successfully.", user_or_org, repo);
                    } else {
                        eprintln!("Failed to create repository {}/{}.", user_or_org, repo);
                    }
                }

                // Push the repository to Gitea
                let repo_path = output_dir.join(user_or_org).join(&repo);
                if let Err(e) = actions::push_to_gitea(gitea_config, &repo_path.to_string_lossy(), user_or_org, &repo) {
                    eprintln!("Failed to push repository {}/{} to Gitea: {}", user_or_org, repo, e);
                } else {
                    println!("Successfully pushed repository {}/{} to Gitea.", user_or_org, repo);
                }
            }
        }

        // Process individual repositories for Gitea upload
        for full_repo_name in &config.repositories {
            let split: Vec<&str> = full_repo_name.split('/').collect();
            if split.len() == 2 {
                let user_or_org = split[0];
                let repo = split[1];
                let repo_path = output_dir.join(user_or_org).join(repo);
                if let Err(e) = actions::push_to_gitea(gitea_config, &repo_path.to_string_lossy(), user_or_org, repo) {
                    eprintln!("Failed to push repository {}/{} to Gitea: {}", user_or_org, repo, e);
                } else {
                    println!("Successfully pushed repository {}/{} to Gitea.", user_or_org, repo);
                }
            }
        }
    }

    Ok(())
}

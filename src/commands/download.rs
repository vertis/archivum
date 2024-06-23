use crate::actions;
use crate::github::get_repositories;
use std::path::PathBuf;

pub fn execute(user_or_org: &str, base_output_dir: &PathBuf) {
    let output_dir = format!("{}/{}", base_output_dir.display(), user_or_org);

    let repos = get_repositories(user_or_org).unwrap_or_else(|e| {
        eprintln!("Failed to list repositories: {}", e);
        std::process::exit(1);
    });

    actions::process_repositories(&repos, &output_dir, user_or_org);
}

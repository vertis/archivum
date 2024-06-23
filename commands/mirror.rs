use crate::config::Config;
use crate::utils;
use clap::ArgMatches;
use std::path::PathBuf;

// ... (command function remains the same) ...

pub fn run(sub_matches: &ArgMatches, config: &Config) {
    let user_or_org = sub_matches.get_one::<String>("user-org").expect("required");
    let base_output_dir = &config.base_dir;
    let destination = sub_matches.get_one::<String>("destination").expect("required");
    let output_dir = format!("{}/{}", base_output_dir.display(), user_or_org);
    let token = &config.github_token;

    let repos = utils::get_repositories(user_or_org).unwrap_or_else(|e| {
        eprintln!("Failed to list repositories: {}", e);
        std::process::exit(1);
    });

    // ... (rest of the function remains the same) ...
}

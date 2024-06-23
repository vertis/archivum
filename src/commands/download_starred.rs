use crate::utils;
use clap::ArgMatches;
use std::path::PathBuf;

pub fn command() -> clap::Command<'static> {
    clap::Command::new("download-starred")
        .about("Downloads starred repositories for the logged in user")
        .arg(
            clap::Arg::new("basedir")
                .long("basedir")
                .value_name("BASE_OUTPUT_DIR")
                .help("Specifies the base output directory where starred repositories will be mirrored")
                .required(true)
                .value_parser(clap::value_parser!(PathBuf)),
        )
}

pub fn run(sub_matches: &ArgMatches) {
    let base_output_dir = sub_matches.get_one::<PathBuf>("basedir").expect("required");

    let starred_repos = utils::get_starred_repositories().unwrap_or_else(|e| {
        eprintln!("Failed to list starred repositories: {}", e);
        std::process::exit(1);
    });

    println!("Starred repositories:");
    for full_repo_name in &starred_repos {
        println!("{}", full_repo_name);
        let split: Vec<&str> = full_repo_name.split('/').collect();
        if split.len() == 2 {
            let user_or_org = split[0];
            let repo = split[1];
            let output_dir = format!("{}/{}", base_output_dir.display(), user_or_org);
            utils::process_repository(repo, &output_dir, user_or_org);
        } else {
            eprintln!("Invalid repository name format: {}", full_repo_name);
        }
    }
}

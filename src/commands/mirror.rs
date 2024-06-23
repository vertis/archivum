use crate::utils;
use clap::ArgMatches;
use std::path::PathBuf;

pub fn command() -> clap::Command<'static> {
    clap::Command::new("mirror")
        .about("Mirrors repositories for the specified user or organization")
        .arg(
            clap::Arg::new("user-org")
                .long("user-org")
                .value_name("USER_OR_ORG")
                .help("Specifies the GitHub user or organization")
                .required(true)
                .value_parser(clap::value_parser!(String)),
        )
        .arg(
            clap::Arg::new("basedir")
                .long("basedir")
                .value_name("BASE_OUTPUT_DIR")
                .help("Specifies the base output directory where repositories will be mirrored")
                .required(true)
                .value_parser(clap::value_parser!(PathBuf)),
        )
        .arg(
            clap::Arg::new("destination")
                .long("destination")
                .value_name("DESTINATION")
                .help("Specifies the destination for uploading repositories")
                .required(true)
                .value_parser(clap::value_parser!(String)),
        )
}

pub fn run(sub_matches: &ArgMatches) {
    let user_or_org = sub_matches.get_one::<String>("user-org").expect("required");
    let base_output_dir = sub_matches.get_one::<PathBuf>("basedir").expect("required");
    let destination = sub_matches.get_one::<String>("destination").expect("required");
    let output_dir = format!("{}/{}", base_output_dir.display(), user_or_org);
    let token = "bf88e1f7759c52fdd08d3fc8e4105f1a0a689987"; // This should be securely retrieved or passed as an argument

    let repos = utils::get_repositories(user_or_org).unwrap_or_else(|e| {
        eprintln!("Failed to list repositories: {}", e);
        std::process::exit(1);
    });

    for repo in &repos {
        println!("Processing repository: {}/{}", user_or_org, repo);

        if utils::check_repo_exists(destination, token, user_or_org, repo).await {
            let temp_dir = utils::clone_to_temp_dir(destination, token, user_or_org, repo).await;
            utils::update_repository(&temp_dir, repo);
            utils::mirror_push_repo(&temp_dir, destination, user_or_org, repo, token).await;
        } else {
            utils::process_repository(repo, &output_dir, user_or_org);
            utils::create_org_if_no_conflict(destination, token, user_or_org).await;
            utils::create_repo(destination, token, user_or_org, repo).await;
            utils::mirror_push_repo(&PathBuf::from(&output_dir), destination, user_or_org, repo, token).await;
        }
    }
}

use crate::utils;
use clap::ArgMatches;
use std::path::PathBuf;

pub fn command() -> clap::Command<'static> {
    clap::Command::new("download-repo")
        .about("Downloads a specific repository for the specified user or organization")
        .arg(
            clap::Arg::new("user-org")
                .long("user-org")
                .value_name("USER_ORG")
                .help("Specifies the GitHub user or organization")
                .required(true)
                .value_parser(clap::value_parser!(String)),
        )
        .arg(
            clap::Arg::new("repo")
                .long("repo")
                .value_name("REPO_NAME")
                .help("Specifies the name of the repository to download")
                .required(true)
                .value_parser(clap::value_parser!(String)),
        )
        .arg(
            clap::Arg::new("basedir")
                .long("basedir")
                .value_name("BASE_OUTPUT_DIR")
                .help("Specifies the base output directory where the repository will be mirrored")
                .required(true)
                .value_parser(clap::value_parser!(PathBuf)),
        )
}

pub fn run(sub_matches: &ArgMatches) {
    let user_or_org = sub_matches.get_one::<String>("user-org").expect("required");
    let repo_name = sub_matches.get_one::<String>("repo").expect("required");
    let base_output_dir = sub_matches.get_one::<PathBuf>("basedir").expect("required");
    let output_dir = format!("{}/{}", base_output_dir.display(), user_or_org);

    println!("Processing single repository: {}/{}", user_or_org, repo_name);
    utils::process_repository(repo_name, &output_dir, user_or_org);
}

use crate::utils;
use clap::ArgMatches;
use std::path::PathBuf;

pub fn command() -> clap::Command<'static> {
    clap::Command::new("download")
        .about("Downloads repositories for the specified user or organization")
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
}

pub fn run(sub_matches: &ArgMatches) {
    let user_or_org = sub_matches.get_one::<String>("user-org").expect("required");
    let base_output_dir = sub_matches.get_one::<PathBuf>("basedir").expect("required");
    let output_dir = format!("{}/{}", base_output_dir.display(), user_or_org);

    let repos = utils::get_repositories(user_or_org).unwrap_or_else(|e| {
        eprintln!("Failed to list repositories: {}", e);
        std::process::exit(1);
    });

    utils::process_repositories(&repos, &output_dir, user_or_org);
}

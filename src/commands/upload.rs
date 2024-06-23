use crate::utils;
use clap::ArgMatches;
use std::path::PathBuf;

pub fn command() -> clap::Command<'static> {
    clap::Command::new("upload")
        .about("Uploads mirrored repositories to a specified destination")
        .arg(
            clap::Arg::new("destination")
                .long("destination")
                .value_name("DESTINATION")
                .help("Specifies the destination for uploading repositories")
                .required(true)
                .value_parser(clap::value_parser!(String)),
        )
        .arg(
            clap::Arg::new("path")
                .long("path")
                .value_name("PATH")
                .help("Specifies the path of the mirrored repositories to upload")
                .required(true)
                .value_parser(clap::value_parser!(PathBuf)),
        )
}

pub fn run(sub_matches: &ArgMatches) {
    let destination = sub_matches.get_one::<String>("destination").expect("required");
    let path = sub_matches.get_one::<PathBuf>("path").expect("required");
    let token = "bf88e1f7759c52fdd08d3fc8e4105f1a0a689987"; // This should be securely retrieved or passed as an argument

    // Glob pattern to match all git repositories in the specified path
    let pattern = format!("{}/**/*.git", path.display());
    let repos = glob::glob(&pattern).expect("Failed to read glob pattern");

    for entry in repos {
        match entry {
            Ok(repo_path) => {
                let mut repo_name = repo_path.file_name().unwrap().to_str().unwrap();
                let org_name = repo_path.parent().unwrap().file_name().unwrap().to_str().unwrap();

                // Strip the .git from the end of repo_name if it exists
                if repo_name.ends_with(".git") {
                    repo_name = &repo_name[..repo_name.len() - 4];
                }

                println!("Processing repository: {}", repo_name);

                utils::create_org_if_no_conflict(destination, token, org_name).await;

                if !utils::check_repo_exists(destination, token, org_name, repo_name).await {
                    utils::create_repo(destination, token, org_name, repo_name).await;
                    println!("Repository {}/{} created successfully.", org_name, repo_name);
                }

                if let Err(e) = utils::mirror_push_repo(&repo_path, destination, org_name, repo_name, token).await {
                    eprintln!("Failed to mirror push repository {}/{}: {}", org_name, repo_name, e);
                } else {
                    println!("Successfully mirrored repository {}/{} to destination.", org_name, repo_name);
                }
            }
            Err(e) => eprintln!("Error processing entry: {}", e),
        }
    }
}

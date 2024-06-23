mod actions;
mod commands;
mod config;
mod gitea;
mod github;
use clap::{Arg, Command};
use std::path::PathBuf;

fn main() -> Result<(), Box<dyn std::error::Error>> {
    let matches = Command::new("archivum")
        .version("0.1.0")
        .author("Your Name <your.email@example.com>")
        .about("Mirrors GitHub repositories for a specified user or organization")
        .subcommand(
            Command::new("download")
                .about("Downloads repositories for the specified user or organization")
                .arg(
                    Arg::new("user-org")
                        .short('u')
                        .long("user-org")
                        .value_name("USER_OR_ORG")
                        .help("Specifies the GitHub user or organization")
                        .required(true),
                )
                .arg(
                    Arg::new("basedir")
                        .short('b')
                        .long("basedir")
                        .value_name("BASE_OUTPUT_DIR")
                        .help("Specifies the base output directory where repositories will be mirrored")
                        .required(true),
                ),
        )
        .subcommand(
            Command::new("download-repo")
                .about("Downloads a specific repository for the specified user or organization")
                .arg(
                    Arg::new("user-org")
                        .short('u')
                        .long("user-org")
                        .value_name("USER_ORG")
                        .help("Specifies the GitHub user or organization")
                        .required(true),
                )
                .arg(
                    Arg::new("repo")
                        .short('r')
                        .long("repo")
                        .value_name("REPO_NAME")
                        .help("Specifies the name of the repository to download")
                        .required(true),
                )
                .arg(
                    Arg::new("basedir")
                        .short('b')
                        .long("basedir")
                        .value_name("BASE_OUTPUT_DIR")
                        .help("Specifies the base output directory where the repository will be mirrored")
                        .required(true),
                ),
        )
        .subcommand(
            Command::new("download-starred")
                .about("Downloads starred repositories for the logged in user")
                .arg(
                    Arg::new("basedir")
                        .short('b')
                        .long("basedir")
                        .value_name("BASE_OUTPUT_DIR")
                        .help("Specifies the base output directory where starred repositories will be mirrored")
                        .required(true),
                ),
        )
        .subcommand(
            Command::new("upload")
                .about("Uploads mirrored repositories to a specified destination")
                .arg(
                    Arg::new("destination")
                        .short('d')
                        .long("destination")
                        .value_name("DESTINATION")
                        .help("Specifies the destination for uploading repositories")
                        .required(true),
                )
                .arg(
                    Arg::new("path")
                        .short('p')
                        .long("path")
                        .value_name("PATH")
                        .help("Specifies the path of the mirrored repositories to upload")
                        .required(true),
                )
                .arg(
                    Arg::new("token")
                        .short('t')
                        .long("token")
                        .value_name("TOKEN")
                        .help("Specifies the Gitea API token")
                        .required(true),
                ),
        )
        .subcommand(
            Command::new("mirror")
                .about("Mirrors repositories based on the configuration file")
                .arg(
                    Arg::new("config")
                        .short('c')
                        .long("config")
                        .value_name("CONFIG_FILE")
                        .help("Specifies the path to the configuration file")
                        .default_value("config.toml"),
                ),
        )
        .get_matches();

    match matches.subcommand() {
        Some(("download", sub_matches)) => {
            let user_org = sub_matches.get_one::<String>("user-org").expect("required");
            let basedir = sub_matches.get_one::<String>("basedir").expect("required");
            commands::download::execute(user_org, basedir)?;
        }
        Some(("download-repo", sub_matches)) => {
            let user_org = sub_matches.get_one::<String>("user-org").expect("required");
            let repo = sub_matches.get_one::<String>("repo").expect("required");
            let basedir = sub_matches.get_one::<String>("basedir").expect("required");
            commands::download_repo::execute(user_org, repo, basedir)?;
        }
        Some(("download-starred", sub_matches)) => {
            let basedir = sub_matches.get_one::<String>("basedir").expect("required");
            commands::download_starred::execute(basedir)?;
        }
        Some(("upload", sub_matches)) => {
            let destination = sub_matches.get_one::<String>("destination").expect("required");
            let path = sub_matches.get_one::<String>("path").expect("required");
            let token = sub_matches.get_one::<String>("token").expect("required");
            commands::upload::execute(destination, path, token)?;
        }
        Some(("mirror", sub_matches)) => {
            let config_path = sub_matches.get_one::<String>("config").expect("required");
            let config = config::Config::from_file(config_path)?;
            commands::mirror::execute(&config)?;
        }
        _ => eprintln!("No valid subcommand was used."),
    }

    Ok(())
}

mod actions;
mod commands;
mod config;
mod gitea;
mod github;
use clap::{arg, command, value_parser};
use std::path::PathBuf;

#[tokio::main]
async fn main() -> Result<(), Box<dyn std::error::Error>> {
    let matches = command!("archivum")
            .version("0.1.0")
            .author("Your Name <your.email@example.com>")
            .about("Mirrors GitHub repositories for a specified user or organization")
            .subcommand(
                command!("download")
                    .about("Downloads repositories for the specified user or organization")
                    .arg(
                        arg!(
                            -u --"user-org" <USER_OR_ORG> "Specifies the GitHub user or organization"
                        )
                        .required(true)
                        .value_parser(value_parser!(String)),
                    )
                    .arg(
                        arg!(
                            -b --basedir <BASE_OUTPUT_DIR> "Specifies the base output directory where repositories will be mirrored"
                        )
                        .required(true)
                        .value_parser(value_parser!(PathBuf)),
                    ),
            )
            .subcommand(
                command!("download-repo")
                    .about("Downloads a specific repository for the specified user or organization")
                    .arg(
                        arg!(
                            -u --"user-org" <USER_ORG> "Specifies the GitHub user or organization"
                        )
                        .required(true)
                        .value_parser(value_parser!(String)),
                    )
                    .arg(
                        arg!(
                            -r --repo <REPO_NAME> "Specifies the name of the repository to download"
                        )
                        .required(true)
                        .value_parser(value_parser!(String)),
                    )
                    .arg(
                        arg!(
                            -b --basedir <BASE_OUTPUT_DIR> "Specifies the base output directory where the repository will be mirrored"
                        )
                        .required(true)
                        .value_parser(value_parser!(PathBuf)),
                    ),
            )
            .subcommand(
                command!("download-starred")
                    .about("Downloads starred repositories for the logged in user")
                    .arg(
                        arg!(
                            -b --basedir <BASE_OUTPUT_DIR> "Specifies the base output directory where starred repositories will be mirrored"
                        )
                        .required(true)
                        .value_parser(value_parser!(PathBuf)),
                    ),
            )
            .subcommand(
                command!("upload")
                    .about("Uploads mirrored repositories to a specified destination")
                    .arg(
                        arg!(
                            -d --destination <DESTINATION> "Specifies the destination for uploading repositories"
                        )
                        .required(true)
                        .value_parser(value_parser!(String)),
                    )
                    .arg(
                        arg!(
                            -p --path <PATH> "Specifies the path of the mirrored repositories to upload"
                        )
                        .required(true)
                        .value_parser(value_parser!(PathBuf)),
                    )
                    .arg(
                        arg!(
                            -t --token <TOKEN> "Specifies the Gitea API token"
                        )
                        .required(true)
                        .value_parser(value_parser!(String)),
                    ),
            )
            .subcommand(
                command!("mirror")
                    .about("Mirrors repositories based on the configuration file")
                    .arg(
                        arg!(
                            -c --config <CONFIG_FILE> "Specifies the path to the configuration file"
                        )
                        .required(false)
                        .default_value("config.toml")
                        .value_parser(value_parser!(PathBuf)),
                    ),
            )
            .get_matches();

        match matches.subcommand() {
            Some(("download", sub_matches)) => {
                crate::commands::download::execute(sub_matches).await;
            }
            Some(("download-repo", sub_matches)) => {
                crate::commands::download_repo::execute(sub_matches);
            },
            Some(("download-starred", sub_matches)) => {
                crate::commands::download_starred::execute(sub_matches);
            },
            Some(("upload", sub_matches)) => {
                crate::commands::upload::execute(sub_matches).await;
            }
            Some(("mirror", sub_matches)) => {
                let config_path = sub_matches.get_one::<PathBuf>("config").expect("required");
                let config = config::Config::from_file(config_path)?;
                if let Err(e) = crate::commands::mirror::execute(&config).await {
                    eprintln!("Error executing mirror command: {}", e);
                    std::process::exit(1);
                }
            }
            _ => eprintln!("No valid subcommand was used."),
        }

        Ok(())
}

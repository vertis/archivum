mod commands;
mod config;
mod utils;

use clap::{command, value_parser, ArgMatches};
use commands::{download, download_repo, download_starred, mirror, upload};
use std::path::PathBuf;

fn main() {
    let rt = tokio::runtime::Builder::new_multi_thread()
        .enable_all()
        .build()
        .unwrap();

    rt.block_on(async {
        let matches = command!("live-mirror")
            .version("0.1.0")
            .author("Your Name <your.email@example.com>")
            .about("Mirrors GitHub repositories for a specified user or organization")
            .subcommand(download::command())
            .subcommand(download_repo::command())
            .subcommand(download_starred::command())
            .subcommand(upload::command())
            .subcommand(mirror::command())
            .get_matches();

        let config = config::Config::load("config.toml").unwrap_or_else(|err| {
            eprintln!("Failed to load configuration: {}", err);
            std::process::exit(1);
        });

        match matches.subcommand() {
            Some(("download", sub_matches)) => download::run(sub_matches, &config),
            Some(("download-repo", sub_matches)) => download_repo::run(sub_matches, &config),
            Some(("download-starred", sub_matches)) => download_starred::run(sub_matches, &config),
            Some(("upload", sub_matches)) => upload::run(sub_matches, &config),
            Some(("mirror", sub_matches)) => mirror::run(sub_matches, &config),
            _ => eprintln!("No valid subcommand was used."),
        }
    });
}

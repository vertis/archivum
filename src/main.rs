mod actions;
mod commands;
mod config;
mod gitea;
mod github;
use clap::{Arg, Command};

fn main() -> Result<(), Box<dyn std::error::Error>> {
    let matches = Command::new("archivum")
        .version("0.1.0")
        .author("Your Name <your.email@example.com>")
        .about("Mirrors GitHub repositories for a specified user or organization")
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

    if let Some(("mirror", sub_matches)) = matches.subcommand() {
        let config_path = sub_matches.get_one::<String>("config").expect("required");
        let config = config::Config::from_file(config_path)?;
        commands::mirror::execute(&config)?;
    } else {
        eprintln!("No valid subcommand was used.");
    }

    Ok(())
}

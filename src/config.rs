use serde::Deserialize;
use std::fs;
use std::path::PathBuf;

#[derive(Deserialize)]
pub struct Config {
    pub github_token: String,
    pub base_dir: PathBuf,
    pub destinations: Vec<String>,
    pub starred_repos: Vec<String>,
    pub repos_to_mirror: Vec<RepoToMirror>,
}

#[derive(Deserialize)]
pub struct RepoToMirror {
    pub user_or_org: String,
    pub repo_name: String,
}

impl Config {
    pub fn load(config_file: &str) -> Result<Config, Box<dyn std::error::Error>> {
        let config_str = fs::read_to_string(config_file)?;
        let config: Config = toml::from_str(&config_str)?;
        Ok(config)
    }
}

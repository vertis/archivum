use crate::{config::Config, github};
use clap::ArgMatches;
use duct::cmd;
use reqwest::{blocking::Client, StatusCode};
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use std::{
    collections::BTreeMap,
    fs,
    path::Path,
    time::{Duration, SystemTime, UNIX_EPOCH},
};

type Result<T> = std::result::Result<T, Box<dyn std::error::Error>>;

#[derive(Default, Deserialize, Serialize)]
struct Report {
    #[serde(default)]
    destination_url: String,
    #[serde(default)]
    selected: Vec<String>,
    #[serde(default)]
    finished: bool,
    repositories: BTreeMap<String, Entry>,
}

#[derive(Deserialize, Serialize)]
struct Entry {
    status: String,
    destination_id: Option<u64>,
    #[serde(default)]
    imported_at_unix: Option<u64>,
    source: Value,
    error: Option<String>,
}

fn valid_name(name: &str) -> bool {
    !name.is_empty()
        && name != "."
        && name != ".."
        && name
            .bytes()
            .all(|c| c.is_ascii_alphanumeric() || b"._-".contains(&c))
}

fn repo_parts(full_name: &str) -> Result<(&str, &str)> {
    match full_name.split_once('/') {
        Some((owner, repo)) if valid_name(owner) && valid_name(repo) => Ok((owner, repo)),
        _ => Err(format!("Invalid GitHub repository: {full_name}").into()),
    }
}

fn migration_options(full_name: &str, source: &Value, token: &str) -> Result<Value> {
    let (owner, repo) = repo_parts(full_name)?;
    Ok(json!({
        "clone_addr": format!("https://github.com/{full_name}.git"),
        "repo_owner": owner,
        "repo_name": repo,
        "service": "github",
        "auth_token": token,
        "private": true,
        // These are preservation snapshots. Automatic mirror pruning could erase
        // branches after a source takeover or deletion.
        "mirror": false,
        "issues": source["has_issues"].as_bool().unwrap_or(true),
        "labels": true,
        "milestones": true,
        "pull_requests": true,
        "releases": true,
        "wiki": source["has_wiki"].as_bool().unwrap_or(true),
        "lfs": true,
        "description": source["description"].as_str().unwrap_or("")
    }))
}

fn save(path: &Path, report: &Report) -> Result<()> {
    let temporary = path.with_extension("json.tmp");
    fs::write(&temporary, serde_json::to_vec_pretty(report)?)?;
    fs::rename(temporary, path)?;
    Ok(())
}

fn source_metadata(full_name: &str) -> Result<Value> {
    let output = cmd!("gh", "api", format!("repos/{full_name}")).read()?;
    Ok(serde_json::from_str(&output)?)
}

fn archive_one(
    client: &Client,
    config: &crate::config::GiteaConfig,
    full_name: &str,
    source: &Value,
    token: &str,
    previous: Option<&Entry>,
) -> Result<u64> {
    let (owner, _) = repo_parts(full_name)?;
    let api = format!("{}/api/v1", config.url.trim_end_matches('/'));
    let existing = client
        .get(format!("{api}/repos/{full_name}"))
        .bearer_auth(&config.token)
        .send()?;
    if existing.status().is_success() {
        let repository: Value = existing.json()?;
        let id = repository["id"].as_u64().ok_or("Missing destination id")?;
        if previous.is_some_and(|entry| entry.destination_id == Some(id)) {
            return Ok(id);
        }
        return Err(format!(
            "Destination {full_name} already exists without a completed checkpoint; \
             inspect it before retrying. No existing repository was overwritten."
        )
        .into());
    }
    if existing.status() != StatusCode::NOT_FOUND {
        return Err(format!("Checking destination {full_name}: {}", existing.status()).into());
    }
    let org = client
        .get(format!("{api}/orgs/{owner}"))
        .bearer_auth(&config.token)
        .send()?;
    if org.status() == StatusCode::NOT_FOUND {
        client
            .post(format!("{api}/orgs"))
            .bearer_auth(&config.token)
            .json(&json!({"username": owner, "visibility": "private"}))
            .send()?
            .error_for_status()?;
    } else {
        org.error_for_status()?;
    }
    let response = client
        .post(format!("{api}/repos/migrate"))
        .bearer_auth(&config.token)
        .json(&migration_options(full_name, source, token)?)
        .send()?;
    if response.status() != StatusCode::CREATED {
        // Do not log the response body: some server errors echo credential URLs.
        return Err(format!(
            "Migration of {full_name}: HTTP {}. Inspect Gitea's logs for details.",
            response.status()
        )
        .into());
    }
    let repository: Value = response.json()?;
    repository["id"]
        .as_u64()
        .ok_or_else(|| "Migration response omitted the destination id".into())
}

/// Import a preservation snapshot using Gitea's GitHub migration support.
/// The report is a resumable import checkpoint, not an independent integrity audit.
pub fn execute(_matches: &ArgMatches, config: &Config) -> Result<()> {
    let destination = config
        .gitea
        .as_ref()
        .ok_or("Gitea configuration is required")?;
    let token = cmd!("gh", "auth", "token", "--hostname", "github.com").read()?;
    let mut names = config.repositories.clone();
    for owner in config.users.iter().chain(&config.organizations) {
        if !valid_name(owner) {
            return Err(format!("Invalid GitHub owner: {owner}").into());
        }
        names.extend(
            github::get_repositories(owner)?
                .into_iter()
                .map(|name| format!("{owner}/{name}")),
        );
    }
    if config.include_starred {
        names.extend(github::get_starred_repositories()?);
    }
    names.sort();
    names.dedup();
    if names.is_empty() {
        return Err("No repositories selected for archival".into());
    }
    for name in &names {
        repo_parts(name)?;
    }
    fs::create_dir_all(&config.output_dir)?;
    let path = Path::new(&config.output_dir).join("archive-report.json");
    let mut report: Report = if path.exists() {
        serde_json::from_slice(&fs::read(&path)?)?
    } else {
        Report::default()
    };
    let destination_url = destination.url.trim_end_matches('/').to_string();
    if !report.destination_url.is_empty() && report.destination_url != destination_url {
        return Err("Report belongs to a different Gitea server; use a new output_dir".into());
    }
    report.destination_url = destination_url;
    report.selected = names.clone();
    report.finished = false;
    save(&path, &report)?;
    let client = Client::builder()
        .connect_timeout(Duration::from_secs(30))
        .timeout(Duration::from_secs(24 * 60 * 60))
        .build()?;
    let mut failed = 0;
    for name in &names {
        println!("Archiving {name}");
        let source = match report.repositories.get(name) {
            Some(entry) if entry.destination_id.is_some() => Ok(entry.source.clone()),
            _ => source_metadata(name),
        };
        let result = source.and_then(|source| {
            let id = archive_one(
                &client,
                destination,
                name,
                &source,
                token.trim(),
                report.repositories.get(name),
            )?;
            Ok((source, id))
        });
        let entry = match result {
            Ok((source, id)) => Entry {
                status: "complete".into(),
                destination_id: Some(id),
                imported_at_unix: report
                    .repositories
                    .get(name)
                    .and_then(|entry| entry.imported_at_unix)
                    .or(Some(
                        SystemTime::now().duration_since(UNIX_EPOCH)?.as_secs(),
                    )),
                source,
                error: None,
            },
            Err(error) => {
                failed += 1;
                eprintln!("Archiving {name} failed: {error}");
                Entry {
                    status: "failed".into(),
                    destination_id: report
                        .repositories
                        .get(name)
                        .and_then(|entry| entry.destination_id),
                    imported_at_unix: report
                        .repositories
                        .get(name)
                        .and_then(|entry| entry.imported_at_unix),
                    source: report
                        .repositories
                        .get(name)
                        .map(|entry| entry.source.clone())
                        .unwrap_or(Value::Null),
                    error: Some(error.to_string()),
                }
            }
        };
        report.repositories.insert(name.clone(), entry);
        save(&path, &report)?;
    }
    report.finished = true;
    save(&path, &report)?;
    println!("Import report: {}", path.display());
    if failed > 0 {
        return Err(format!("{failed} of {} repository imports failed", names.len()).into());
    }
    println!(
        "{} repository snapshots imported. Verify before relying on them.",
        names.len()
    );
    Ok(())
}

#[cfg(test)]
#[path = "archive_tests.rs"]
mod tests;

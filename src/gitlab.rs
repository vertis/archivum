use duct::cmd;
use serde_json::Value;
use std::process::Command;

pub fn get_starred_projects() -> Result<Vec<String>, Box<dyn std::error::Error>> {
    let output = cmd!(
        "glab",
        "api",
        "/user/starred_projects?per_page=100",
        "-q",
        ".[].name"
    )
    .read()?;
    let projects = output
        .lines()
        .map(|line| line.to_string())
        .collect::<Vec<String>>();
    Ok(projects)
}

pub fn get_projects(user_or_group: &str) -> Result<Vec<String>, Box<dyn std::error::Error>> {
    let output = Command::new("glab")
        .args(&[
            "api",
            &format!("users/{}/projects", user_or_group),
            "--paginate",
        ])
        .output()?;

    if !output.status.success() {
        return Err(format!(
            "GitLab CLI command failed: {}",
            String::from_utf8_lossy(&output.stderr)
        )
        .into());
    }

    let stdout = String::from_utf8(output.stdout)?;
    let projects: Value = serde_json::from_str(&stdout)?;

    if let Value::Array(projects) = projects {
        let projects = projects
            .into_iter()
            .filter_map(|project| project["name"].as_str().map(|s| s.to_string()))
            .collect();
        Ok(projects)
    } else {
        Err("Unexpected response format from GitLab API".into())
    }
}

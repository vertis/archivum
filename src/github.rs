use std::process::Command;
use serde_json::Value;

pub fn get_starred_repositories() -> Result<Vec<String>, Box<dyn std::error::Error>> {
    let args = &["api", "user/starred", "--paginate"];
    println!("Executing command: gh {}", args.join(" "));
    
    let output = Command::new("gh")
        .args(args)
        .output()?;

    if !output.status.success() {
        let stderr = String::from_utf8_lossy(&output.stderr);
        println!("Command failed. Error output: {}", stderr);
        return Err(format!("GitHub CLI command failed: {}", stderr).into());
    }

    let stdout = String::from_utf8_lossy(&output.stdout);
    println!("Command output: {}", stdout);

    let stdout = String::from_utf8(output.stdout)?;
    let mut repos = Vec::new();

    for line in stdout.lines() {
        if let Ok(json) = serde_json::from_str::<Value>(line) {
            if let Value::Array(array) = json {
                for repo in array {
                    if let Some(full_name) = repo["full_name"].as_str() {
                        repos.push(full_name.to_string());
                    }
                }
            }
        }
    }

    if repos.is_empty() {
        Err("No repositories found or unexpected response format from GitHub API".into())
    } else {
        Ok(repos)
    }
}

pub fn get_repositories(user_or_org: &str) -> Result<Vec<String>, Box<dyn std::error::Error>> {
    let output = Command::new("gh")
        .args(&["api", &format!("users/{}/repos", user_or_org), "--paginate"])
        .output()?;

    if !output.status.success() {
        return Err(format!("GitHub CLI command failed: {}", String::from_utf8_lossy(&output.stderr)).into());
    }

    let stdout = String::from_utf8(output.stdout)?;
    let repos: Value = serde_json::from_str(&stdout)?;

    if let Value::Array(repos) = repos {
        let repos = repos
            .into_iter()
            .filter_map(|repo| repo["name"].as_str().map(|s| s.to_string()))
            .collect();
        Ok(repos)
    } else {
        Err("Unexpected response format from GitHub API".into())
    }
}

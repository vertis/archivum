use std::process::Command;

pub fn get_starred_repositories() -> Result<Vec<String>, Box<dyn std::error::Error>> {
    let output = Command::new("gh")
        .args(&["api", "/user/starred?per_page=100", "-q", ".[].full_name"])
        .output()?;
    let repos = String::from_utf8(output.stdout)?
        .lines()
        .map(|line| line.to_string())
        .collect();
    Ok(repos)
}

pub fn get_repositories(user_or_org: &str) -> Result<Vec<String>, Box<dyn std::error::Error>> {
    let output = Command::new("gh")
        .args(&["repo", "list", user_or_org, "--json", "name"])
        .output()?;
    let output_str = String::from_utf8(output.stdout)?;
    let repos: Vec<serde_json::Value> = serde_json::from_str(&output_str)?;
    let repos = repos
        .into_iter()
        .filter_map(|repo| repo["name"].as_str().map(|s| s.to_string()))
        .collect();
    Ok(repos)
}

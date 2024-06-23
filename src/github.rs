use reqwest::blocking::Client;

pub fn get_starred_repositories() -> Result<Vec<String>, Box<dyn std::error::Error>> {
    let client = Client::new();
    let response = client
        .get("https://api.github.com/user/starred?per_page=100")
        .header("User-Agent", "archivum")
        .send()?;

    if !response.status().is_success() {
        return Err(format!("GitHub API request failed with status: {}", response.status()).into());
    }

    let repos: serde_json::Value = response.json()?;
    if let serde_json::Value::Array(repos) = repos {
        let repos = repos
            .into_iter()
            .filter_map(|repo| repo["full_name"].as_str().map(|s| s.to_string()))
            .collect();
        Ok(repos)
    } else {
        Err("Unexpected response format from GitHub API".into())
    }
}

pub fn get_repositories(user_or_org: &str) -> Result<Vec<String>, Box<dyn std::error::Error>> {
    let client = Client::new();
    let url = format!("https://api.github.com/users/{}/repos?per_page=100", user_or_org);
    let response = client
        .get(&url)
        .header("User-Agent", "archivum")
        .send()?;

    let repos: Vec<serde_json::Value> = response.json()?;
    let repos = repos
        .into_iter()
        .filter_map(|repo| repo["name"].as_str().map(|s| s.to_string()))
        .collect();
    Ok(repos)
}

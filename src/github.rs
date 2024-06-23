use duct::cmd;
use serde_json::Value;

pub fn get_starred_repositories() -> Result<Vec<String>, Box<dyn std::error::Error>> {
    let output = cmd!(
        "gh",
        "api",
        "/user/starred?per_page=100",
        "-q",
        ".[].full_name"
    )
    .read()?;
    let repos = output
        .lines()
        .map(|line| line.to_string())
        .collect::<Vec<String>>();
    Ok(repos)
}

pub async fn get_repositories(user_or_org: &str) -> Result<Vec<String>, Box<dyn std::error::Error + Send + Sync>> {
    let output = tokio::process::Command::new("gh")
        .args(&["repo", "list", user_or_org, "--json", "name"])
        .output()
        .await?;
    let output_str = String::from_utf8(output.stdout)?;
    let repos = serde_json::from_str::<Vec<Value>>(&output_str)?
        .into_iter()
        .map(|repo| {
            repo["name"]
                .as_str()
                .expect("Expected a string")
                .to_string()
        })
        .collect::<Vec<String>>();
    Ok(repos)
}

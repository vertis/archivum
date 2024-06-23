use archivum::config::{Config, RepoToMirror};
use std::path::PathBuf;

#[test]
fn test_load_config() {
    let config = Config::load("tests/test_config.toml").unwrap();

    assert_eq!(config.github_token, "test_token");
    assert_eq!(config.base_dir, PathBuf::from("/test/base/dir"));
    assert_eq!(config.destinations, vec!["github.com", "gitlab.com"]);
    assert_eq!(config.starred_repos, vec!["user1/repo1", "user2/repo2"]);
    assert_eq!(
        config.repos_to_mirror,
        vec![
            RepoToMirror {
                user_or_org: "user1".to_string(),
                repo_name: "repo1".to_string(),
            },
            RepoToMirror {
                user_or_org: "user2".to_string(),
                repo_name: "repo2".to_string(),
            },
        ]
    );
}

#[test]
fn test_load_config_file_not_found() {
    let result = Config::load("tests/nonexistent_config.toml");
    assert!(result.is_err());
}

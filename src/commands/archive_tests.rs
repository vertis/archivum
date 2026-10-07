use super::*;
use std::io::{Read, Write};
use std::net::TcpListener;
use std::thread;

fn server(
    responses: Vec<(u16, &'static str)>,
) -> (crate::config::GiteaConfig, thread::JoinHandle<Vec<String>>) {
    let listener = TcpListener::bind("127.0.0.1:0").unwrap();
    let address = listener.local_addr().unwrap();
    let handle = thread::spawn(move || {
        let mut requests = Vec::new();
        for (status, body) in responses {
            let (mut stream, _) = listener.accept().unwrap();
            stream
                .set_read_timeout(Some(Duration::from_secs(5)))
                .unwrap();
            let mut request = Vec::new();
            loop {
                let mut byte = [0];
                stream.read_exact(&mut byte).unwrap();
                request.push(byte[0]);
                if request.ends_with(b"\r\n\r\n") {
                    break;
                }
            }
            let headers = String::from_utf8(request.clone()).unwrap();
            let length: usize = headers
                .lines()
                .find_map(|line| {
                    line.to_lowercase()
                        .strip_prefix("content-length: ")
                        .map(|n| n.parse().unwrap())
                })
                .unwrap_or(0);
            let mut body_bytes = vec![0; length];
            stream.read_exact(&mut body_bytes).unwrap();
            request.extend(body_bytes);
            requests.push(String::from_utf8(request).unwrap());
            write!(stream, "HTTP/1.1 {status} Test\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{body}", body.len()).unwrap();
        }
        requests
    });
    (
        crate::config::GiteaConfig {
            url: format!("http://{address}"),
            token: "gitea-token".into(),
            username: "unused".into(),
            password: "unused".into(),
        },
        handle,
    )
}

#[test]
fn imports_into_private_organization_and_checks_created_response() {
    let (config, handle) = server(vec![
        (404, "{}"),
        (404, "{}"),
        (201, "{}"),
        (201, r#"{"id":42}"#),
    ]);
    let id = archive_one(
        &Client::new(),
        &config,
        "org/repo",
        &json!({}),
        "github-token",
        None,
    )
    .unwrap();
    assert_eq!(id, 42);
    let requests = handle.join().unwrap();
    assert!(requests[2].starts_with("POST /api/v1/orgs "));
    assert!(requests[2].contains(r#""visibility":"private""#));
    assert!(requests[3].starts_with("POST /api/v1/repos/migrate "));
    assert!(requests[3].contains(r#""mirror":false"#));
    assert!(requests[3].contains(r#""lfs":true"#));
}

#[test]
fn does_not_overwrite_an_untracked_existing_repository() {
    let (config, handle) = server(vec![(200, r#"{"id":42}"#)]);
    let error = archive_one(
        &Client::new(),
        &config,
        "org/repo",
        &json!({}),
        "token",
        None,
    )
    .unwrap_err();
    assert!(error.to_string().contains("already exists"));
    assert_eq!(handle.join().unwrap().len(), 1);
}

#[test]
fn authentication_failure_is_not_mistaken_for_a_missing_repository() {
    let (config, handle) = server(vec![(403, "{}")]);
    assert!(archive_one(
        &Client::new(),
        &config,
        "org/repo",
        &json!({}),
        "token",
        None
    )
    .is_err());
    assert_eq!(handle.join().unwrap().len(), 1);
}

#[test]
fn resumes_a_known_import_without_mutating_it() {
    let (config, handle) = server(vec![(200, r#"{"id":42}"#)]);
    let entry = Entry {
        status: "failed".into(),
        destination_id: Some(42),
        imported_at_unix: Some(1),
        source: json!({}),
        error: Some("transient connection failure".into()),
    };
    assert_eq!(
        archive_one(
            &Client::new(),
            &config,
            "org/repo",
            &json!({}),
            "token",
            Some(&entry)
        )
        .unwrap(),
        42
    );
    assert_eq!(handle.join().unwrap().len(), 1);
}

#[test]
fn migration_errors_do_not_echo_server_response_secrets() {
    let (config, handle) = server(vec![
        (404, "{}"),
        (200, "{}"),
        (500, r#"{"message":"secret-token"}"#),
    ]);
    let error = archive_one(
        &Client::new(),
        &config,
        "org/repo",
        &json!({}),
        "token",
        None,
    )
    .unwrap_err();
    assert!(!error.to_string().contains("secret-token"));
    assert!(error.to_string().contains("500"));
    handle.join().unwrap();
}

#[test]
fn snapshot_requests_all_preservation_features_without_pruning() {
    let options = migration_options("org/repo", &json!({}), "test-token").unwrap();
    for feature in [
        "issues",
        "labels",
        "milestones",
        "pull_requests",
        "releases",
        "wiki",
        "lfs",
        "private",
    ] {
        assert_eq!(options[feature], true, "{feature}");
    }
    assert_eq!(options["mirror"], false);
    assert_eq!(options["service"], "github");
    assert_eq!(options["clone_addr"], "https://github.com/org/repo.git");
}

#[test]
fn rejects_paths_and_extra_repository_components() {
    for name in [
        "../repo",
        "org/..",
        "org/one/two",
        "/repo",
        "org/",
        "org/repo?x=y",
    ] {
        assert!(repo_parts(name).is_err(), "{name}");
    }
}

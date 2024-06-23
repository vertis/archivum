match matches.subcommand() {
    Some(("download", sub_matches)) => download::run(sub_matches, &config).await,
    Some(("download-repo", sub_matches)) => download_repo::run(sub_matches, &config).await,
    Some(("download-starred", sub_matches)) => download_starred::run(sub_matches, &config).await,
    Some(("upload", sub_matches)) => upload::run(sub_matches, &config).await,
    Some(("mirror", sub_matches)) => mirror::run(sub_matches, &config).await,
    _ => eprintln!("No valid subcommand was used."),
}

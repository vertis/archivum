#!/usr/bin/env python3
"""Import a staged set of bare repositories into Gitea without contacting upstreams."""
import argparse
import base64
import json
import os
from pathlib import Path
import subprocess
import time
import tomllib
import urllib.error
import urllib.request

STAGING = Path("/var/lib/docker/volumes/archivum_gitea/_data/archivum-import/mirror-elmo")
GITEA_REPOS = Path("/var/lib/docker/volumes/archivum_gitea/_data/git/repositories")
VIEW = STAGING.parent / "git-view"
REPORT = Path("/home/vertis/.local/share/archivum/mirror-elmo-import.json")


def git(path, *args):
    return subprocess.check_output(["git", "--git-dir", str(path), *args], text=True,
                                   stderr=subprocess.PIPE)


def refs(path):
    return dict(line.split(" ", 1)[::-1] for line in
                git(path, "for-each-ref", "--format=%(objectname) %(refname)").splitlines())


def clean_view(source):
    """Keep raw staging intact; hardlink a Git-readable view without AppleDouble files."""
    destination = VIEW / source.relative_to(STAGING)
    destination.mkdir(parents=True, exist_ok=True, mode=0o755)
    for path in source.rglob("*"):
        target = destination / path.relative_to(source)
        if path.is_symlink():
            raise ValueError("Unexpected symlink in staged archive")
        if path.is_dir():
            target.mkdir(parents=True, exist_ok=True, mode=0o755)
            continue
        if path.name == ".DS_Store":
            continue
        if path.name.startswith("._"):
            with path.open("rb") as stream:
                if stream.read(4) == b"\x00\x05\x16\x07":
                    continue
        target.parent.mkdir(parents=True, exist_ok=True, mode=0o755)
        if target.exists():
            if not os.path.samefile(path, target):
                raise ValueError("Unexpected file in Git import view")
        else:
            os.link(path, target)
        # These are bare Git files, not executable application files.
        target.chmod(0o644)
    return destination


def api(config, endpoint, payload=None, missing=False):
    request = urllib.request.Request(config["url"].rstrip("/") + "/api/v1/" + endpoint,
                                     data=None if payload is None else json.dumps(payload).encode(),
                                     headers={"Authorization": "token " + config["token"],
                                              "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=86400) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        if missing and error.code == 404:
            return None
        raise RuntimeError(f"Gitea {endpoint}: HTTP {error.code}") from None


def verify_git(source, destination):
    source_refs, destination_refs = refs(source), refs(destination)
    if any(destination_refs.get(ref) != oid for ref, oid in source_refs.items()):
        raise ValueError("Destination does not preserve all source references")
    git(destination, "fsck", "--full")
    return len(source_refs)


def upload(config, source, full_name):
    # Supply credentials only through the child environment, never URLs,
    # command arguments, Git config files, or logs.
    auth = base64.b64encode((config["username"] + ":" + config["token"]).encode()).decode()
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0", GIT_CONFIG_COUNT="1",
               GIT_CONFIG_KEY_0="http.extraHeader", GIT_CONFIG_VALUE_0="Authorization: Basic " + auth)
    subprocess.run(["git", "--git-dir", str(source), "-c", "core.hooksPath=/dev/null",
                    "push", config["url"].rstrip("/") + "/" + full_name + ".git",
                    "+refs/*:refs/*"], check=True, env=env)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repository", help="Limit a smoke test to owner/repo.git")
    args = parser.parse_args()
    config = tomllib.loads(Path("/home/vertis/.config/archivum/storytold.toml").read_text())["gitea"]
    repositories = sorted(p for p in STAGING.glob("*/*.git") if (p / "HEAD").is_file())
    if args.repository:
        repositories = [p for p in repositories if str(p.relative_to(STAGING)) == args.repository]
    if not repositories:
        raise RuntimeError("No staged bare repositories found")
    report = json.loads(REPORT.read_text()) if REPORT.exists() else {"repositories": {}}
    report.update(selected=len(repositories), finished=False)
    REPORT.parent.mkdir(parents=True, exist_ok=True)

    def save():
        temporary = REPORT.with_suffix(".tmp")
        temporary.write_text(json.dumps(report, indent=2) + "\n")
        temporary.replace(REPORT)

    save()
    failures = 0
    for index, source in enumerate(repositories, 1):
        owner, name = source.parent.name, source.name[:-4]
        full_name = f"{owner}/{name}"
        print(f"[{index}/{len(repositories)}] {full_name}", flush=True)
        previous = report["repositories"].get(full_name, {})
        entry = dict(previous)
        try:
            view = clean_view(source)
            git(view, "fsck", "--full")
            existing = api(config, f"repos/{full_name}", missing=True)
            if existing is not None and previous.get("destination_id") != existing["id"]:
                raise ValueError("Destination exists without an import checkpoint; refusing overwrite")
            if existing is None:
                if api(config, f"orgs/{owner}", missing=True) is None:
                    api(config, "orgs", {"username": owner, "visibility": "private"})
                existing = api(config, f"orgs/{owner}/repos", {
                    "name": name, "private": True, "auto_init": False,
                    "description": "Preserved from the mirror-elmo archive (February 2025).",
                })
                # Save the destination ID before pushing so a failed transfer
                # can resume without treating our own import as an unknown repo.
                entry.update(destination_id=existing["id"], status="created", imported_at=time.time())
                report["repositories"][full_name] = entry
                save()
            if not existing.get("private") or existing.get("mirror"):
                raise ValueError("Destination is not a private, non-mirroring snapshot")
            if entry.get("status") != "verified" and refs(view):
                upload(config, view, full_name)
                branch = git(view, "symbolic-ref", "HEAD").strip()
                if branch.startswith("refs/heads/") and branch in refs(view):
                    request = urllib.request.Request(
                        config["url"].rstrip("/") + "/api/v1/repos/" + full_name,
                        data=json.dumps({"default_branch": branch.removeprefix("refs/heads/")}).encode(),
                        headers={"Authorization": "token " + config["token"], "Content-Type": "application/json"},
                        method="PATCH")
                    with urllib.request.urlopen(request, timeout=30):
                        pass
            destination = GITEA_REPOS / existing["owner"]["login"].lower() / (existing["name"].lower() + ".git")
            entry.update(status="verified", refs=verify_git(view, destination), error=None)
        except Exception as error:
            failures += 1
            entry.update(status="failed", error=str(error))
            print(f"FAILED {full_name}: {error}", flush=True)
        report["repositories"][full_name] = entry
        save()
    report.update(finished=True, failures=failures)
    save()
    print(json.dumps({"repositories": len(repositories), "failures": failures}), flush=True)
    if failures:
        raise SystemExit(1)


if __name__ == "__main__":
    main()

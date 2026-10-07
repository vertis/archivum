#!/usr/bin/env python3
"""Move mirror-elmo from T9 to verified Pi staging, then import it into Gitea."""
import argparse
import datetime
import fcntl
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess

from model_transfer import check_mount, remote, PI, SSH
from tree_manifest import build, inventory, assert_unchanged

SOURCE = Path("/Volumes/T9/mirror-elmo")
STAGING = "/var/lib/docker/volumes/archivum_gitea/_data/archivum-import/mirror-elmo"
REMOTE_SCRIPTS = "/home/vertis/dev/archivum/scripts"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--operations", type=Path, required=True)
    args = parser.parse_args()
    lock = (args.operations / "mirror-elmo.lock").open("a")
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    state_path = args.operations / "mirror-elmo-status.json"
    state = {"pid": os.getpid(), "source": str(SOURCE), "staging": STAGING, "source_removed": False}

    def update(**fields):
        state.update(fields, updated_at=datetime.datetime.now(datetime.timezone.utc).isoformat())
        temporary = state_path.with_suffix(".tmp")
        temporary.write_text(json.dumps(state, indent=2) + "\n")
        temporary.replace(state_path)
        print(json.dumps(fields), flush=True)

    try:
        check_mount()
        initial = inventory(SOURCE)
        available = int(remote("df -B1 --output=avail / | tail -1", capture_output=True, text=True).stdout)
        # Preserve headroom for Storytold and Gitea's import copy. Git's local
        # cloning may hardlink objects, but the estimate does not rely on that.
        required = initial["total_bytes"] * 2 + 120 * 1024**3
        if available < required:
            raise RuntimeError(f"Pi has {available} bytes free; need {required} for staging/import/headroom")
        remote("sudo -n mkdir -p " + shlex.quote(STAGING))
        update(phase="copying", source_files=len(initial["files"]), source_bytes=initial["total_bytes"])
        command = ["/opt/homebrew/bin/rsync", "-rlt", "--protect-args", "--fsync",
                   "--partial", "--partial-dir=.rsync-partial", "--info=progress2,stats2",
                   "--human-readable", "--rsync-path=sudo -n rsync", "-e", shlex.join(SSH),
                   str(SOURCE) + "/", f"{PI}:{STAGING}/"]
        with (args.operations / "mirror-elmo-rsync.log").open("ab", buffering=0) as log:
            subprocess.run(command, stdout=log, stderr=subprocess.STDOUT, check=True)
        check_mount()
        assert_unchanged(SOURCE, initial)
        update(phase="hashing_source")
        manifest = build(SOURCE)
        manifest_path = args.operations / "mirror-elmo-source-manifest.json"
        manifest_path.write_text(json.dumps(manifest, indent=2))
        update(phase="verifying_staging_sha256")
        code = f"""import sys,json
sys.path.insert(0,{REMOTE_SCRIPTS!r})
from tree_manifest import verify
print(json.dumps(verify({STAGING!r},json.load(sys.stdin))))
"""
        result = json.loads(remote("sudo -n python3 -c " + shlex.quote(code),
                                   input=json.dumps(manifest), capture_output=True, text=True).stdout)
        remote("sudo -n sync")
        proof = {**result, "source": str(SOURCE), "staging": STAGING,
                 "verified_at": datetime.datetime.now(datetime.timezone.utc).isoformat()}
        (args.operations / "mirror-elmo-staging-verification.json").write_text(json.dumps(proof, indent=2))
        update(phase="staging_verified", **result)
        # Keep the verified raw staging copy permanently. It preserves original
        # refs, config, and unreachable objects even beyond Gitea's import model.
        check_mount()
        assert_unchanged(SOURCE, manifest)
        if str(SOURCE) != "/Volumes/T9/mirror-elmo" or SOURCE.is_symlink():
            raise RuntimeError("Refusing an unexpected source path")
        update(phase="removing_verified_t9_source")
        shutil.rmtree(SOURCE)
        update(phase="importing_gitea", source_removed=True)
        remote("sudo -n systemctl start --no-block archivum-mirror-elmo.service")
        update(phase="complete", gitea_import_queued=True, gitea_import_complete=False)
    except Exception as error:
        update(phase="failed", error=str(error))
        raise


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""Resume and verify a Pi-to-T9 model move, then release the original Pi storage."""
import argparse
import datetime
import fcntl
import json
import os
from pathlib import Path
import plistlib
import shlex
import shutil
import subprocess
import time

from tree_manifest import verify

PI = "vertis@192.168.0.160"
SSH = ["ssh", "-T", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes",
       "-o", "HostKeyAlias=archivist.local", "-o", "ConnectTimeout=10",
       "-o", "ServerAliveInterval=30", "-o", "ServerAliveCountMax=6",
       "-o", "Compression=no"]
MOUNT = Path("/Volumes/T9")
VOLUME_UUID = "756E36F8-3B4F-39BC-9A19-E947106EAA59"
SOURCE_BASE = "/home/vertis/huggingface/deepseek-ai"
REMOTE_SCRIPTS = "/home/vertis/dev/archivum/scripts"


def check_mount():
    data = plistlib.loads(subprocess.check_output(["diskutil", "info", "-plist", str(MOUNT)]))
    if data.get("VolumeUUID") != VOLUME_UUID or data.get("MountPoint") != str(MOUNT):
        raise RuntimeError("The expected T9 volume is not mounted")


def remote(command, **kwargs):
    return subprocess.run(SSH + [PI, command], check=True, **kwargs)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model", choices=["DeepSeek-R1", "DeepSeek-R1-Zero"])
    parser.add_argument("--operations", type=Path, required=True)
    parser.add_argument("--wait-pid", type=int)
    parser.add_argument("--remove-source", action="store_true")
    parser.add_argument("--start-storytold", action="store_true")
    parser.add_argument("--then-import-local", action="store_true")
    parser.add_argument("--then-second-model", action="store_true")
    args = parser.parse_args()
    args.operations.mkdir(parents=True, exist_ok=True)
    lock = (args.operations / f"{args.model}.lock").open("a")
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    source = f"{SOURCE_BASE}/{args.model}"
    destination = MOUNT / "huggingface/deepseek-ai" / args.model
    state_path = args.operations / f"{args.model}-status.json"
    manifest_path = args.operations / f"{args.model}-source-manifest.json"
    state = {"model": args.model, "pid": os.getpid(), "source": source,
             "destination": str(destination), "source_removed": False}

    def update(**fields):
        state.update(fields)
        state["updated_at"] = datetime.datetime.now(datetime.timezone.utc).isoformat()
        temporary = state_path.with_suffix(".tmp")
        temporary.write_text(json.dumps(state, indent=2) + "\n")
        temporary.replace(state_path)
        print(json.dumps(fields), flush=True)

    try:
        check_mount()
        update(phase="capturing_source_manifest")
        command = f"python3 {REMOTE_SCRIPTS}/tree_manifest.py {shlex.quote(source)} --huggingface"
        manifest = json.loads(remote(command, capture_output=True, text=True).stdout)
        manifest_path.write_text(json.dumps(manifest, indent=2) + "\n")
        update(source_files=len(manifest["files"]), source_bytes=manifest["total_bytes"])
        if args.wait_pid:
            update(phase="waiting_for_initial_copy", initial_copy_pid=args.wait_pid)
            while True:
                process = subprocess.run(["ps", "-p", str(args.wait_pid), "-o", "command="],
                                         capture_output=True, text=True)
                if process.returncode or args.model not in process.stdout:
                    break
                check_mount()
                time.sleep(30)
        check_mount()
        destination.mkdir(parents=True, exist_ok=True)
        update(phase="copying")
        # This resume also obtains a reliable exit status if the initial copy
        # ran outside this supervisor. Never delete destination or source files.
        command = ["/opt/homebrew/bin/rsync", "-rlt", "--protect-args", "--fsync",
                   "--modify-window=2", "--partial", "--partial-dir=.rsync-partial",
                   "--info=progress2,stats2", "--human-readable", "-e", shlex.join(SSH),
                   f"{PI}:{source}/", str(destination) + "/"]
        with (args.operations / f"{args.model}-resume.log").open("ab", buffering=0) as log:
            subprocess.run(command, stdout=log, stderr=subprocess.STDOUT, check=True)
        check_mount()
        update(phase="verifying_sha256")
        result = verify(destination, manifest, lambda done, total, size, expected:
                        update(verified_files=done, total_files=total,
                               verified_bytes=size, total_bytes=expected))
        subprocess.run(["/bin/sync"], check=True)
        check_mount()
        proof = {**result, "verified_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
                 "volume_uuid": VOLUME_UUID, "source": source, "destination": str(destination)}
        (args.operations / f"{args.model}-verification.json").write_text(json.dumps(proof, indent=2))
        (destination.parent / f"{args.model}-verification.json").write_text(json.dumps(proof, indent=2))
        update(phase="verified", **result)
        if args.remove_source:
            # The remote helper rejects any changed source tree. The fixed
            # parent and model allowlist prevent a bad path from widening deletion.
            cleanup = f"""import json,sys,shutil
from pathlib import Path
sys.path.insert(0, {REMOTE_SCRIPTS!r})
from tree_manifest import assert_unchanged
m=json.load(sys.stdin)
p=Path({source!r})
if str(p.parent)!={SOURCE_BASE!r} or p.name not in ('DeepSeek-R1','DeepSeek-R1-Zero'):
 raise ValueError('Unexpected source path')
assert_unchanged(p,m)
shutil.rmtree(p)
print('Removed verified source model:',p)
"""
            check_mount()
            update(phase="removing_verified_source")
            remote("python3 -c " + shlex.quote(cleanup), input=json.dumps(manifest), text=True)
            update(phase="moved", source_removed=True)
        if args.start_storytold:
            if not state["source_removed"]:
                raise RuntimeError("Refusing the large backup before freeing Pi storage")
            remote("sudo -n systemctl start --no-block archivum-storytold.service")
            update(storytold_service_started=True)
        if args.then_import_local:
            if not state["source_removed"]:
                raise RuntimeError("Local import needs the released Pi space")
            update(phase="importing_mirror_elmo")
            subprocess.run(["python3", str(Path(__file__).with_name("local_archive.py")),
                            "--operations", str(args.operations)], check=True)
        if args.then_second_model:
            if args.model != "DeepSeek-R1-Zero":
                raise RuntimeError("The second-model queue is only valid after R1-Zero")
            command = f"python3 {REMOTE_SCRIPTS}/tree_manifest.py {SOURCE_BASE}/DeepSeek-R1 --huggingface"
            second = json.loads(remote(command, capture_output=True, text=True).stdout)
            required = second["total_bytes"] + 16 * 1024**3
            while True:
                check_mount()
                free = shutil.disk_usage(MOUNT).free
                if free >= required:
                    break
                update(phase="waiting_for_t9_space", free_bytes=free, required_bytes=required)
                time.sleep(60)
            update(phase="moving_second_model")
            subprocess.run(["python3", str(Path(__file__)), "DeepSeek-R1", "--operations",
                            str(args.operations), "--remove-source"], check=True)
        update(phase="complete")
    except Exception as error:
        update(phase="failed", error=str(error))
        raise


if __name__ == "__main__":
    main()

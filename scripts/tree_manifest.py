#!/usr/bin/env python3
"""Inventory, hash, and verify ordinary-file archives without executing their contents."""
import argparse
import hashlib
import json
from pathlib import Path
import re


def sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(8 * 1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def inventory(root):
    root = Path(root)
    if root.is_symlink() or not root.is_dir():
        raise ValueError("Archive root must be a real directory")
    files = {}
    directories = []
    for path in sorted(root.rglob("*")):
        relative = path.relative_to(root).as_posix()
        if path.is_symlink():
            raise ValueError(f"Symlinks are not supported on the ExFAT destination: {relative}")
        if path.is_dir():
            directories.append(relative)
        elif path.is_file():
            stat = path.stat()
            files[relative] = {"size": stat.st_size, "mtime_ns": stat.st_mtime_ns}
        else:
            raise ValueError(f"Unsupported file type: {relative}")
    stat = root.stat()
    return {"root": str(root), "device": stat.st_dev, "inode": stat.st_ino,
            "directories": directories, "files": files,
            "total_bytes": sum(f["size"] for f in files.values())}


def build(root, huggingface=False):
    root = Path(root)
    result = inventory(root)
    for relative, entry in result["files"].items():
        path = root / relative
        metadata = root / ".cache/huggingface/download" / (relative + ".metadata")
        expected = None
        if huggingface and path.suffix == ".safetensors" and metadata.is_file():
            lines = metadata.read_text().splitlines()
            if len(lines) > 1 and re.fullmatch(r"[0-9a-f]{64}", lines[1]):
                expected = lines[1]
        # Hugging Face's LFS ETag is the original SHA-256. Using it also detects
        # pre-existing corruption in the Pi copy, instead of blessing that copy.
        entry["sha256"] = expected or sha256(path)
        entry["hash_source"] = "huggingface-lfs-etag" if expected else "source-bytes"
    assert_unchanged(root, result)
    return result


def assert_unchanged(root, manifest):
    current = inventory(root)
    for key in ("root", "device", "inode", "directories", "total_bytes"):
        if current[key] != manifest[key]:
            raise ValueError(f"Source changed: {key}")
    expected = {name: {k: entry[k] for k in ("size", "mtime_ns")}
                for name, entry in manifest["files"].items()}
    if current["files"] != expected:
        raise ValueError("Source file inventory changed; refusing cleanup")


def verify(root, manifest, progress=None):
    root = Path(root)
    current = inventory(root)
    # Finder may add these files to an otherwise exact copy.
    expected = set(manifest["files"])
    actual = {name for name in current["files"]
              if name in expected or (Path(name).name != ".DS_Store"
                                      and not Path(name).name.startswith("._"))}
    if actual != expected:
        raise ValueError(f"File set differs: missing={len(expected-actual)}, extra={len(actual-expected)}")
    if not set(manifest["directories"]).issubset(current["directories"]):
        raise ValueError("Destination is missing directories")
    completed = 0
    for number, (relative, entry) in enumerate(manifest["files"].items(), 1):
        if current["files"][relative]["size"] != entry["size"]:
            raise ValueError(f"Size mismatch: {relative}")
        if sha256(root / relative) != entry["sha256"]:
            raise ValueError(f"SHA-256 mismatch: {relative}")
        completed += entry["size"]
        if progress:
            progress(number, len(expected), completed, manifest["total_bytes"])
    return {"files": len(expected), "bytes": completed, "sha256_verified": True}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--huggingface", action="store_true")
    args = parser.parse_args()
    print(json.dumps(build(args.root, args.huggingface)))


if __name__ == "__main__":
    main()

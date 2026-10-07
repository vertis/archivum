import hashlib
from pathlib import Path
import shutil
import tempfile
import unittest

from tree_manifest import build, verify, assert_unchanged


class ManifestTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.source = self.root / "source"
        self.source.mkdir()
        (self.source / "weights.bin").write_bytes(b"example model bytes")

    def test_exact_copy_checks_every_file(self):
        (self.source / "empty").mkdir()
        manifest = build(self.source)
        destination = self.root / "destination"
        shutil.copytree(self.source, destination)
        result = verify(destination, manifest)
        self.assertTrue(result["sha256_verified"])
        self.assertEqual(result["files"], 1)

    def test_same_size_corruption_is_rejected(self):
        manifest = build(self.source)
        destination = self.root / "destination"
        shutil.copytree(self.source, destination)
        (destination / "weights.bin").write_bytes(b"X" * manifest["files"]["weights.bin"]["size"])
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            verify(destination, manifest)

    def test_changed_source_cannot_be_cleaned_up(self):
        manifest = build(self.source)
        (self.source / "new-file").write_text("do not delete this")
        with self.assertRaisesRegex(ValueError, "changed"):
            assert_unchanged(self.source, manifest)

    def test_symlinks_are_not_silently_dereferenced(self):
        (self.source / "outside").symlink_to(self.root)
        with self.assertRaisesRegex(ValueError, "Symlinks"):
            build(self.source)

    def test_original_apple_metadata_is_verified_but_new_finder_files_are_tolerated(self):
        (self.source / "._weights.bin").write_bytes(b"original metadata")
        manifest = build(self.source)
        destination = self.root / "destination"
        shutil.copytree(self.source, destination)
        (destination / ".DS_Store").write_bytes(b"finder metadata")
        self.assertEqual(verify(destination, manifest)["files"], 2)
        (destination / "._weights.bin").write_bytes(b"bad metadata")
        with self.assertRaises(ValueError):
            verify(destination, manifest)

    def test_huggingface_expected_hash_detects_corruption_already_at_source(self):
        weights = self.source / "model.safetensors"
        weights.write_bytes(b"corrupt")
        metadata = self.source / ".cache/huggingface/download/model.safetensors.metadata"
        metadata.parent.mkdir(parents=True)
        metadata.write_text("commit\n" + hashlib.sha256(b"correct").hexdigest() + "\n123\n")
        manifest = build(self.source, huggingface=True)
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            verify(self.source, manifest)


if __name__ == "__main__":
    unittest.main()

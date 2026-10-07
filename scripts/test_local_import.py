from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import import_local_repos


class LocalImportTests(unittest.TestCase):
    def test_git_view_preserves_raw_appledouble_without_presenting_it_as_a_pack(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            staging, view = root / "raw", root / "view"
            repo = staging / "owner/repo.git"
            objects = repo / "objects/pack"
            objects.mkdir(parents=True)
            (objects / "pack-example.pack").write_bytes(b"Git pack data")
            (objects / "._pack-example.pack").write_bytes(b"\x00\x05\x16\x07AppleDouble metadata")
            (repo / "._legitimate").write_bytes(b"not AppleDouble")
            with patch.object(import_local_repos, "STAGING", staging), patch.object(import_local_repos, "VIEW", view):
                result = import_local_repos.clean_view(repo)
                self.assertFalse((result / "objects/pack/._pack-example.pack").exists())
                self.assertTrue((objects / "._pack-example.pack").exists())
                self.assertTrue((result / "._legitimate").exists())
                self.assertTrue((result / "objects/pack/pack-example.pack").samefile(objects / "pack-example.pack"))
                self.assertEqual(import_local_repos.clean_view(repo), result)


if __name__ == "__main__":
    unittest.main()

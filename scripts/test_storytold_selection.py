import os
from pathlib import Path
import tempfile
import tomllib
import unittest

from enable_storytold_updates import enable


class StorytoldSelectionTests(unittest.TestCase):
    def test_handoff_preserves_settings_backup_and_permissions_and_is_repeatable(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'selected.toml'
            original = ('organizations = ["18F", "nasa"]\ninclude_starred = true\n'
                        '[sync]\ngithub_user = "vertis"\ndefer_owners = ["storytold", "another"]\n'
                        '[gitea]\ntoken = "private-test-token"\n')
            path.write_text(original)
            path.chmod(0o600)
            backup = enable(path)
            actual = tomllib.loads(path.read_text())
            self.assertEqual(actual['organizations'], ['18F', 'nasa', 'storytold'])
            self.assertEqual(actual['sync']['defer_owners'], ['another'])
            self.assertEqual(actual['gitea']['token'], 'private-test-token')
            self.assertTrue(actual['include_starred'])
            self.assertEqual(Path(backup).read_text(), original)
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            self.assertEqual(path.stat().st_uid, os.getuid())
            self.assertIsNone(enable(path))

    def test_unexpected_layout_does_not_partially_rewrite_configuration(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'selected.toml'
            original = 'organizations = [\n "18F"\n]\n[sync]\ndefer_owners = ["storytold"]\n'
            path.write_text(original)
            with self.assertRaises(ValueError):
                enable(path)
            self.assertEqual(path.read_text(), original)


if __name__ == '__main__':
    unittest.main()

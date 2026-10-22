"""Exercise filesystem validation for generation and named component publication."""

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tools.generators import named

ROOT = Path(__file__).resolve().parents[1] / ".tmp"


class StrictFilesystemTests(unittest.TestCase):
    def test_long_path_file_is_included_and_readable(self):
        with tempfile.TemporaryDirectory(dir=ROOT, ignore_cleanup_errors=True) as temp:
            root = named.filesystem_path(temp)
            folder = root
            while len(str(folder)) < 285:
                folder /= "segment_1234567890"
            folder.mkdir(parents=True)
            expected = folder / "input.txt"
            expected.write_bytes(b"complete")
            entries = named.strict_entries(root)
            self.assertIn(expected, entries)
            self.assertEqual(expected.read_bytes(), b"complete")

    def test_directory_read_error_is_not_suppressed(self):
        root = named.filesystem_path(ROOT)
        with mock.patch.object(named.os, "scandir", side_effect=PermissionError("denied")):  # noqa: SIM117
            with self.assertRaisesRegex(PermissionError, "denied"):
                named.strict_entries(root)

    def test_entry_stat_error_is_not_suppressed(self):
        root = named.filesystem_path(ROOT)

        class BrokenEntry:
            path = str(root / "unreadable")

            def stat(self, **kwargs):
                raise PermissionError("stat denied")

        class Entries:
            def __enter__(self):
                return iter([BrokenEntry()])

            def __exit__(self, *args):
                return False

        with mock.patch.object(named.os, "scandir", return_value=Entries()):  # noqa: SIM117
            with self.assertRaisesRegex(PermissionError, "stat denied"):
                named.strict_entries(root)


if __name__ == "__main__":
    unittest.main(verbosity=2)

import contextlib
import importlib.util
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

spec = importlib.util.spec_from_file_location(
    'roadmap_extra', Path(__file__).resolve().parents[1] / 'tools/scripts/check-roadmap.py'
)
checker = importlib.util.module_from_spec(spec)
spec.loader.exec_module(checker)


class AdditionalRoadmapCases(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        (self.root / 'docs').mkdir()
        (self.root / 'src').mkdir()
        self.doc = self.root / 'docs/index.md'

    def test_absolute_paths_and_self_closing_html_anchor(self):
        (self.root / 'src/target.md').write_text('<span id="place" />\n', encoding='utf-8')
        self.doc.write_text('[target](/src/target.md#place)', encoding='utf-8')
        self.assertEqual(([], []), checker.inspect(self.root))

    def test_invalid_utf8_is_reported(self):
        self.doc.write_bytes(b'\xff')
        errors, _ = checker.inspect(self.root)
        self.assertTrue(any('cannot read document' in error for error in errors))

    def test_main_reports_success_and_errors(self):
        output, errors = io.StringIO(), io.StringIO()
        with patch.object(checker.Path, 'cwd', return_value=self.root), \
             contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
            self.doc.write_text('# Valid\n', encoding='utf-8')
            self.assertEqual(0, checker.main())
            self.doc.write_text('[broken](missing.md)', encoding='utf-8')
            self.assertEqual(1, checker.main())
        self.assertIn('CommonMark', output.getvalue())
        self.assertIn('missing or outside project', errors.getvalue())


if __name__ == '__main__':
    unittest.main()

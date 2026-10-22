import importlib.util
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

spec = importlib.util.spec_from_file_location(
    'roadmap_check', Path(__file__).resolve().parents[1] / 'tools/scripts/check-roadmap.py'
)
checker = importlib.util.module_from_spec(spec)
spec.loader.exec_module(checker)


class RoadmapLinks(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        (self.root / 'docs').mkdir()
        (self.root / 'src').mkdir()
        self.doc = self.root / 'docs/index.md'

    def write(self, text):
        self.doc.write_text(text, encoding='utf-8')
        return checker.inspect(self.root)

    def test_inline_reference_and_heading_anchors(self):
        (self.root / 'docs/цель.md').write_text(
            '# Привет, мир!\n\n## Один *два*\n\n## Один два\n'
            '\n<a id="custom"></a>\n<a name="legacy"></a>\n', encoding='utf-8'
        )
        errors, warnings = self.write(
            '# Главная\n[inline](#главная) [full][target] [target][] [target] '
            '[dup](%D1%86%D0%B5%D0%BB%D1%8C.md#один-два-1) '
            '[html](цель.md#custom) [name](цель.md#legacy)\n\n'
            '[TARGET]: цель.md#привет-мир\n'
        )
        self.assertEqual([], errors)
        self.assertEqual([], warnings)

    def test_missing_file_and_anchors_are_errors(self):
        (self.root / 'docs/target.md').write_text('# Present\n', encoding='utf-8')
        errors, _ = self.write(
            '[broken][file] [bad](target.md#absent) [self](#absent)\n\n'
            '[file]: missing.md#x\n'
        )
        self.assertEqual(3, len(errors), errors)
        self.assertTrue(any('missing.md' in error for error in errors))
        self.assertEqual(2, sum('missing anchor' in error for error in errors))

    def test_code_blocks_escaped_text_and_external_links(self):
        text = (
            '```markdown\n[bad](missing.md)\n```\n'
            '`[bad](missing.md)` \\[escaped](missing.md)\n'
            '[external][ref] ![remote](https://example.invalid/a.png) '
            '[mail](mailto:a@example.invalid)\n\n[ref]: https://example.invalid/#x\n'
        )
        with patch('socket.socket', side_effect=AssertionError('network must not be used')):
            self.assertEqual(([], []), self.write(text))

    def test_undefined_explicit_references(self):
        errors, _ = self.write(
            '[text][missing] [collapsed][] `code [x][y]` \\[escaped][text] '
            '[ordinary prose]\n'
        )
        self.assertEqual(2, len(errors), errors)
        self.assertTrue(all('undefined reference' in error for error in errors))

    def test_outside_paths_and_non_markdown_anchor(self):
        (self.root / 'src/file.txt').write_text('anything', encoding='utf-8')
        errors, warnings = self.write(
            '[escape](../../outside.md) [text](../src/file.txt#section)'
        )
        self.assertEqual(1, len(errors), errors)
        self.assertIn('outside project', errors[0])
        self.assertEqual(1, len(warnings), warnings)
        self.assertIn('anchor not checked', warnings[0])

    def test_missing_directory_and_symlink_escape(self):
        (self.root / 'src').rmdir()
        errors, _ = self.write('[escape](../../outside.md)')
        self.assertTrue(any('missing directory: src' in error for error in errors))
        with tempfile.TemporaryDirectory() as outside:
            foreign = Path(outside) / 'foreign.md'
            foreign.write_text('# Foreign', encoding='utf-8')
            try:
                (self.root / 'docs/foreign.md').symlink_to(foreign)
            except OSError:
                self.skipTest('symlinks are unavailable')
            errors, _ = self.write('[foreign](foreign.md#foreign)')
            self.assertTrue(any('outside project' in error for error in errors))


if __name__ == '__main__':
    unittest.main()

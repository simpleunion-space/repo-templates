#!/usr/bin/env python3
"""Check local CommonMark links and documented heading anchors offline."""
import re
import sys
import unicodedata
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urlsplit

from markdown_it import MarkdownIt
from markdown_it.rules_inline.link import link as parse_link


class HTMLAnchors(HTMLParser):
    def __init__(self):
        super().__init__()
        self.anchors = set()

    def handle_starttag(self, tag, attrs):
        for name, value in attrs:
            if value and (name == 'id' or (tag == 'a' and name == 'name')):
                self.anchors.add(value)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)


def heading_text(children):
    return ''.join(
        ' ' if token.type in {'softbreak', 'hardbreak'} else token.content
        for token in children or []
        if token.type in {'text', 'code_inline', 'image', 'softbreak', 'hardbreak'}
    )


def heading_slug(value):
    # This is an explicitly documented convention, not a promise that every
    # Markdown renderer uses identical identifiers.
    value = value.strip().lower()
    value = ''.join(
        char for char in value
        if char in '-_' or unicodedata.category(char)[0] not in {'P', 'S', 'C'}
    )
    return re.sub(r'\s+', '-', value)


def inspect(root):
    root = root.resolve()
    parser = MarkdownIt('commonmark', {'html': True})

    def unresolved_reference(state, silent):
        # CommonMark renders unresolved references as text. Explicit two-label
        # forms are unambiguous enough to report; shortcut [text] is not.
        if silent or state.src[state.pos] != '[':
            return False
        start, maximum = state.pos, state.posMax
        first_end = state.md.helpers.parseLinkLabel(state, start, True)
        second_start = first_end + 1
        if first_end < 0 or second_start >= maximum or state.src[second_start] != '[':
            return False
        second_end = state.md.helpers.parseLinkLabel(state, second_start)
        if second_end < 0:
            return False
        try:
            valid = parse_link(state, True)
        finally:
            state.pos, state.posMax = start, maximum
        if not valid:
            state.env.setdefault('_unresolved_references', []).append(
                state.src[start:second_end + 1]
            )
        return False

    parser.inline.ruler.before('link', 'unresolved_reference', unresolved_reference)
    errors = []
    warnings = []
    cache = {}

    def parse(doc):
        if doc not in cache:
            source = doc.read_text(encoding='utf-8')
            env = {}
            tokens = parser.parse(source, env)
            anchors = set()
            used = set()
            html = HTMLAnchors()
            for index, token in enumerate(tokens):
                if token.type == 'heading_open' and index + 1 < len(tokens):
                    base = heading_slug(heading_text(tokens[index + 1].children))
                    slug = base
                    suffix = 0
                    while slug in used:
                        suffix += 1
                        slug = f'{base}-{suffix}'
                    used.add(slug)
                    anchors.add(slug)
                if token.type == 'html_block':
                    html.feed(token.content)
                for child in token.children or []:
                    if child.type == 'html_inline':
                        html.feed(child.content)
            anchors.update(html.anchors)
            cache[doc] = (tokens, anchors, env.get('_unresolved_references', []))
        return cache[doc]

    def check_link(doc, line, target):
        where = f'{doc.relative_to(root)}:{line}'
        try:
            url = urlsplit(target)
            if url.scheme or url.netloc:
                return
            path = unquote(url.path)
            if '\x00' in path:
                raise ValueError('NUL in path')
            if not path:
                resolved = doc
            elif path.startswith('/'):
                resolved = (root / path.lstrip('/')).resolve()
            else:
                resolved = (doc.parent / path).resolve()
            if not resolved.is_relative_to(root) or not resolved.exists():
                errors.append(f'{where}: missing or outside project: {target}')
                return
            if not url.fragment:
                return
            if not resolved.is_file() or resolved.suffix.lower() not in {'.md', '.markdown'}:
                warnings.append(f'{where}: anchor not checked for non-Markdown target: {target}')
                return
            fragment = unquote(url.fragment)
            if fragment not in parse(resolved)[1]:
                errors.append(f'{where}: missing anchor: {target}')
        except (OSError, ValueError, RuntimeError, UnicodeError) as exc:
            errors.append(f'{where}: cannot check {target!r}: {exc}')

    for name in ('docs', 'src'):
        directory = root / name
        if not directory.is_dir():
            errors.append(f'missing directory: {name}')
            continue
        for entry in sorted(directory.rglob('*.md')):
            try:
                doc = entry.resolve()
                if not doc.is_relative_to(root):
                    errors.append(f'{entry.relative_to(root)}: document outside project')
                    continue
                tokens, _, unresolved = parse(doc)
                for reference in unresolved:
                    errors.append(f'{doc.relative_to(root)}: undefined reference: {reference}')
                for token in tokens:
                    if token.type != 'inline':
                        continue
                    line = token.map[0] + 1 if token.map else 1
                    for child in token.children or []:
                        if child.type == 'link_open':
                            check_link(doc, line, child.attrGet('href') or '')
                        elif child.type == 'image':
                            check_link(doc, line, child.attrGet('src') or '')
            except (OSError, ValueError, RuntimeError, UnicodeError) as exc:
                errors.append(f'{entry.relative_to(root)}: cannot read document: {exc}')
    return errors, warnings


def check(root):
    return inspect(root)[0]


def main():
    errors, warnings = inspect(Path.cwd())
    if warnings:
        print('\n'.join(warnings), file=sys.stderr)
    if errors:
        print('\n'.join(errors), file=sys.stderr)
        return 1
    print('Roadmap: локальные CommonMark-ссылки проверены; сетевые запросы не выполнялись.')
    return 0


if __name__ == '__main__':
    sys.exit(main())

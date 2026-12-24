"""Validate the static documentation site built during release preparation."""

import re
import stat
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from html import unescape
from html.parser import HTMLParser
from http.client import IncompleteRead
from pathlib import Path
from time import sleep
from urllib.parse import unquote, urljoin, urlsplit
from urllib.request import Request, urlopen

from tools.scripts.template_paths import is_link, local_path, portable_path
from tools.scripts.template_receipt import SEMVER
from tools.scripts.template_receipt import version as validate_version

PAGES = {
    "index.html": "ru",
    "index_EN/index.html": "en",
    "overview/index.html": "ru",
    "overview-en/index.html": "en",
    **{
        path: language
        for name in (
            "architecture",
            "development",
            "experimental-generator",
            "root-coverage",
            "template-adoption",
            "template-update",
            "tools",
            "changelog",
        )
        for path, language in ((f"{name}/index.html", "ru"), (f"{name}_EN/index.html", "en"))
    },
    "assets/docs.css": None,
    "assets/theme.js": None,
    "issue-templates/Feature.md": None,
    "issue-templates/Bug.md": None,
}
SITE_PREFIX = "/repo-templates/"


class SiteLinks(HTMLParser):
    def __init__(self, html):
        super().__init__(convert_charrefs=True)
        self.anchors = set()
        self.links = []
        self.feed(html)
        self.close()

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if values.get("id"):
            self.anchors.add(values["id"])
        if tag == "a" and values.get("name"):
            self.anchors.add(values["name"])
        for attribute in ("href", "src"):
            if values.get(attribute):
                self.links.append(values[attribute])


def validate_links(files, pages, *, base=f"https://site.example.invalid{SITE_PREFIX}"):
    site = urlsplit(base)
    for path, page in pages.items():
        origin = urljoin(base, path)
        for link in page.links:
            resolved = urlsplit(urljoin(origin, link))
            if resolved.scheme not in {"http", "https"} or resolved.netloc != site.netloc:
                continue
            if not resolved.path.startswith(site.path):
                raise ValueError(f"Site link escapes the site root: {path}: {link}")
            target = unquote(resolved.path.removeprefix(site.path))
            if not target or target.endswith("/"):
                target += "index.html"
            if target not in files:
                raise ValueError(f"Broken static site link: {path}: {link}")
            if (
                resolved.fragment
                and target in pages
                and unquote(resolved.fragment) not in pages[target].anchors
            ):
                raise ValueError(f"Missing static site anchor: {path}: {link}")


def site_path(name):
    path = portable_path(name)
    if local_path(path) or (
        path.as_posix() != ".nojekyll" and any(part.startswith(".") for part in path.parts)
    ):
        raise ValueError(f"Local or hidden file in the static site: {name}")
    return path


def read_site(site):
    """Read only regular files in the exact reviewed static site, rejecting links."""
    files = {}
    names = set()

    def visit(directory):
        for path in directory.iterdir():
            name = site_path(path.relative_to(site).as_posix()).as_posix()
            if name.casefold() in names:
                raise ValueError(f"Case-insensitive collision in the static site: {name}")
            names.add(name.casefold())
            info = path.lstat()
            if is_link(info):
                raise ValueError(f"Link in the static site: {name}")
            if stat.S_ISDIR(info.st_mode):
                visit(path)
            elif stat.S_ISREG(info.st_mode):
                files[name] = path.read_bytes()
            else:
                raise ValueError(f"Unsupported file in the static site: {name}")

    site = Path(site)
    info = site.lstat()
    if is_link(info) or not stat.S_ISDIR(info.st_mode):
        raise ValueError("The prepared static site must be a regular directory")
    visit(site)
    return files


def changelog_version(html):
    match = re.search(r"<main\b[^>]*>.*?<h2\b[^>]*>([^<]+)</h2>", html, re.DOTALL)
    if not match:
        raise ValueError("The static site has no current changelog version")
    return validate_version(unescape(match.group(1)).strip())


def validate_site(files, version):
    """Recognize a repo-template Pages tree and its current bilingual release."""
    if files.get(".nojekyll") != b"":
        raise ValueError("The static site must contain an empty .nojekyll")
    versions = []
    pages = {}
    for path, language in PAGES.items():
        contents = files.get(path)
        if not contents:
            raise ValueError(f"The static site is missing {path}")
        if language:
            html = contents.decode("utf-8")
            if f'<html lang="{language}">' not in html or 'id="site-theme"' not in html:
                raise ValueError(f"Unexpected repo-template page: {path}")
            pages[path] = SiteLinks(html)
            if path.startswith("changelog"):
                versions.append(changelog_version(html))
    if set(versions) != {validate_version(version)}:
        raise ValueError("The static site's changelogs must match the release version")
    for path, data in files.items():
        if path.endswith(".html") and path not in pages:
            pages[path] = SiteLinks(data.decode("utf-8"))
    validate_links(files, pages)
    return versions[0]


def normalized_text(parts):
    return " ".join("".join(parts).split())


class PageContent(HTMLParser):
    """Keep the visible documentation text, headings and theme choices."""

    def __init__(self, html):
        super().__init__(convert_charrefs=True)
        self.main = []
        self.headings = []
        self.themes = set()
        self.inside_main = False
        self.inside_theme = False
        self.heading = None
        self.feed(html)
        self.close()

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if tag == "main":
            self.inside_main = True
        elif tag == "select" and values.get("id") == "site-theme":
            self.inside_theme = True
        elif tag == "option" and self.inside_theme:
            self.themes.add(values.get("value"))
        if self.inside_main and re.fullmatch(r"h[1-6]", tag):
            self.heading = []

    def handle_endtag(self, tag):
        if self.heading is not None and re.fullmatch(r"h[1-6]", tag):
            self.headings.append(normalized_text(self.heading))
            self.heading = None
        if tag == "main":
            self.inside_main = False
        elif tag == "select":
            self.inside_theme = False

    def handle_data(self, data):
        if self.inside_main:
            self.main.append(data)
            if self.heading is not None:
                self.heading.append(data)

    @property
    def text(self):
        return normalized_text(self.main)


def version_precedence(value):
    major, minor, patch, prerelease = SEMVER.fullmatch(validate_version(value)).groups()
    identifiers = (
        tuple((0, int(part)) if part.isdecimal() else (1, part) for part in prerelease.split("."))
        if prerelease
        else ()
    )
    return (int(major), int(minor), int(patch), prerelease is None, identifiers)


def documentation_source(path):
    if path == "index.html":
        return "docs/index.md"
    if path == "overview/index.html":
        return "docs/README.md"
    if path == "overview-en/index.html":
        return "docs/README_EN.md"
    if path.endswith("/index.html"):
        return f"docs/{path.removesuffix('/index.html')}.md"
    return f"docs/{path}"


def source_headings(markdown):
    """Read the Markdown headings used by the catalog, excluding fenced examples."""
    headings = []
    fence = None
    for line in markdown.splitlines():
        marker = re.match(r"^\s*(`{3,}|~{3,})", line)
        if marker:
            if fence is None:
                fence = marker[1][0]
            elif fence == marker[1][0]:
                fence = None
            continue
        if fence:
            continue
        match = re.match(r"^#{1,6}\s+(.+)$", line)
        if match:
            heading = re.sub(r"\s*\{#[^}]+\}\s*$", "", match[1])
            headings.append(unescape(heading.replace("`", "")))
    return headings


def prose_fragments(markdown):
    """Keep ordered literal prose from the tagged Markdown when Jekyll output is absent."""
    # Compare words rather than punctuation: Jekyll can replace quotes and dashes.
    # Avoid interpreting front matter, Liquid, Markdown targets and code as prose.
    markdown = re.sub(r"\A---\r?\n.*?\n---\r?\n", "", markdown, count=1, flags=re.DOTALL)
    fenced = None
    for line in markdown.splitlines():
        marker = re.match(r"^\s*(`{3,}|~{3,})", line)
        if marker:
            if fenced is None:
                fenced = marker[1][0]
            elif fenced == marker[1][0]:
                fenced = None
            continue
        if fenced or line.startswith(("#", "    ", "\t")) or "{{" in line or "{%" in line:
            continue
        line = re.sub(r"^\s*(?:\d+[.)]|[-*+])\s+", "", line)
        line = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", line)
        if line.lstrip().startswith("<"):
            # Separate adjacent links and paragraphs in HTML list items.
            line = re.sub(r"<[^>]*>", " ", line)
        for part in re.split(r"`[^`]*`|<[^>]*>|\|", line):
            words = re.findall(r"\w+", unescape(part))
            if len(words) >= 2:
                yield " ".join(words)


def verify_tagged_text(markdown, actual, path):
    text = " " + " ".join(re.findall(r"\w+", actual)) + " "
    offset = 0
    for fragment in prose_fragments(markdown):
        found = text.find(f" {fragment} ", offset)
        if found == -1:
            raise ValueError(f"Public documentation text differs from tag: {path}")
        offset = found + len(fragment) + 1


@dataclass(frozen=True)
class LiveSite:
    version: str
    main_text: dict[str, str]
    newer: bool


def validate_live_site(
    files, version, base, *, expected_site=None, read_source=None, load_reference=None
):
    """Check real public responses, including platforms that return a 200 error page."""
    validate_version(version)
    parsed = {}
    content = {}
    versions = []
    for path, language in PAGES.items():
        if not files.get(path):
            raise ValueError(f"Missing public site resource: {path}")
        if not language:
            if re.match(rb"\s*(?:<!doctype\s+html|<html\b)", files[path], re.IGNORECASE):
                raise ValueError(f"Public site resource returned an HTML page: {path}")
            continue
        html = files[path].decode("utf-8")
        page = PageContent(html)
        if (
            f'<html lang="{language}">' not in html
            or not page.text
            or page.themes != {"system", "light", "dark"}
        ):
            raise ValueError(f"Unexpected public documentation page: {path}")
        parsed[path] = SiteLinks(html)
        content[path] = page
        if path.startswith("changelog"):
            versions.append(changelog_version(html))
    if len(set(versions)) != 1:
        raise ValueError("The published Russian and English changelog versions differ")
    actual = versions[0]
    validate_links(files, parsed, base=base)
    newer = version_precedence(actual) > version_precedence(version)
    if actual != version and not newer:
        raise ValueError(f"Pages version {actual} differs from release {version}")
    if not newer:
        # У ранних тегов ещё не было всех современных страниц и журнала изменений.
        if load_reference is not None:
            expected_site, read_source = load_reference()
        for path, language in PAGES.items():
            if expected_site is not None:
                data = expected_site[path]
                if language:
                    if content[path].text != PageContent(data.decode("utf-8")).text:
                        raise ValueError(f"Public documentation text differs from review: {path}")
                elif files[path] != data:
                    raise ValueError(f"Public site resource differs from review: {path}")
            if read_source is not None:
                data = read_source(documentation_source(path))
                if language:
                    markdown = data.decode("utf-8")
                    expected = source_headings(markdown)
                    if not expected or expected != content[path].headings:
                        raise ValueError(f"Public documentation headings differ from tag: {path}")
                    if expected_site is None:
                        verify_tagged_text(markdown, " ".join(content[path].main), path)
                elif files[path] != data:
                    raise ValueError(f"Public site resource differs from tag: {path}")
    return LiveSite(actual, {path: page.text for path, page in content.items()}, newer)


def fetch_page(base, path):
    route = path.removesuffix("index.html") if path.endswith("index.html") else path
    url = urljoin(base, route)
    request = Request(
        url,
        headers={"User-Agent": "repo-template-release-verification", "Cache-Control": "no-cache"},
    )
    with urlopen(request, timeout=30) as response:
        address = urlsplit(response.geturl())
        expected = urlsplit(base)
        if (
            response.status != 200
            or address.scheme != "https"
            or address.netloc != expected.netloc
            or not address.path.startswith(expected.path)
        ):
            raise ValueError(f"Unexpected HTTP response for {path}")
        return response.read()


def read_public_site(base, version, *, load_reference=None):
    """Retry a pending Pages deployment once without modifying either site."""
    for attempt in range(2):
        try:
            with ThreadPoolExecutor(max_workers=6) as executor:
                files = dict(
                    zip(
                        PAGES, executor.map(lambda path: fetch_page(base, path), PAGES), strict=True
                    )
                )
            return files, validate_live_site(files, version, base, load_reference=load_reference)
        except (OSError, ValueError, IncompleteRead):
            if attempt:
                raise
            sleep(3)

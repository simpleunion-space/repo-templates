"""Validate the static documentation site built during release preparation."""

import re
import stat
from html import unescape
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urljoin, urlsplit

from tools.scripts.template_paths import is_link, local_path, portable_path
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


def validate_links(files, pages):
    for path, page in pages.items():
        origin = f"https://site.example.invalid{SITE_PREFIX}{path}"
        for link in page.links:
            resolved = urlsplit(urljoin(origin, link))
            if (
                resolved.scheme not in {"http", "https"}
                or resolved.netloc != "site.example.invalid"
            ):
                continue
            if not resolved.path.startswith(SITE_PREFIX):
                raise ValueError(f"Site link escapes the site root: {path}: {link}")
            target = unquote(resolved.path.removeprefix(SITE_PREFIX))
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

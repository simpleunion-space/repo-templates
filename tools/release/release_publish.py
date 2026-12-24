"""Publish and verify the prepared catalog archives on each release host."""

import json
import os
import re
from dataclasses import dataclass, field
from http.client import IncompleteRead
from itertools import count
from time import sleep
from urllib.error import HTTPError, URLError
from urllib.parse import quote, unquote, urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from uuid import uuid4

from tools.generators.release import git
from tools.release.release_config import HOSTS

RELEASE_HOSTS = tuple(HOSTS)
GITHUB_UPLOAD_BASE = "https://uploads.github.com"
GITHUB_API_VERSION = "2026-03-10"
GITVERSE_API_BASE = "https://api.gitverse.ru"
TRANSIENT_STATUS = frozenset({429, 500, 502, 503, 504})


class ApiError(ValueError):
    def __init__(self, method, url, status, code=None, retry_after=None):
        self.status = status
        self.code = code
        self.retry_after = retry_after
        detail = f"HTTP {status}, {code}" if code else f"HTTP {status}"
        super().__init__(f"{method} {url} failed ({detail})")


TRANSPORT_ERRORS = (URLError, TimeoutError, ConnectionError, IncompleteRead)
REQUEST_ERRORS = (ApiError, *TRANSPORT_ERRORS)
MUTATION_ERRORS = (*REQUEST_ERRORS, json.JSONDecodeError)


class DownloadRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if req.get_method() != "GET" or urlsplit(newurl).scheme != "https":
            return None
        redirected = super().redirect_request(req, fp, code, msg, headers, newurl)
        if urlsplit(req.full_url).netloc == urlsplit(newurl).netloc:
            for key, value in req.unredirected_hdrs.items():
                redirected.add_unredirected_header(key, value)
        return redirected


class Api:
    def __init__(self, base, credential, *, accept):
        if credential is not None and not credential.strip():
            raise ValueError("The release credential is empty")
        self.base = base
        self.credential = credential
        self.accept = accept
        self.opener = build_opener(DownloadRedirects())

    def request(self, method, path, *, data=None, content_type=None, accept=None, base=None):
        base = base or self.base
        attempts = 3 if method == "GET" else 1
        for attempt in range(attempts):
            try:
                return self.request_once(method, path, data, content_type, accept, base)
            except REQUEST_ERRORS as error:
                if attempt + 1 == attempts or not transient(error):
                    raise
                retry_after = getattr(error, "retry_after", None)
                sleep(max(2**attempt, retry_after or 0))

    def request_once(self, method, path, data, content_type, accept, base):
        request = Request(f"{base}{path}", data=data, method=method)
        if self.credential is not None:
            request.add_unredirected_header("Authorization", self.credential)
        request.add_header("Accept", accept or self.accept)
        if base in {"https://api.github.com", GITHUB_UPLOAD_BASE}:
            request.add_header("X-GitHub-Api-Version", GITHUB_API_VERSION)
        if content_type:
            request.add_header("Content-Type", content_type)
        try:
            with self.opener.open(request, timeout=30 if method == "GET" else 120) as response:
                return response.read()
        except HTTPError as error:
            code = None
            with error:
                if base == GITVERSE_API_BASE:
                    try:
                        code = json.loads(error.read(4096)).get("error", {}).get("code")
                    except (ValueError, AttributeError):
                        code = None
                    if not isinstance(code, str) or not re.fullmatch(r"[A-Z0-9_]{1,64}", code):
                        code = None
            route = urlsplit(path).path
            retry_after = error.headers.get("Retry-After", "")
            delay = (
                min(int(retry_after), 60)
                if retry_after.isascii() and retry_after.isdecimal() and len(retry_after) <= 5
                else None
            )
            raise ApiError(method, f"{base}{route}", error.code, code, delay) from None

    def json(self, method, path, payload=None):
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        result = self.request(
            method,
            path,
            data=data,
            content_type="application/json" if data is not None else None,
        )
        return json.loads(result) if result else None

    def upload(self, path, field, file, *, name=None):
        boundary = uuid4().hex
        name = name or file.name
        prefix = (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="{field}"; filename="{name}"\r\n'
            "Content-Type: application/octet-stream\r\n\r\n"
        ).encode("ascii")
        self.request(
            "POST",
            path,
            data=prefix + file.read_bytes() + f"\r\n--{boundary}--\r\n".encode("ascii"),
            content_type=f"multipart/form-data; boundary={boundary}",
        )


def component(value):
    return quote(str(value), safe="")


def transient(error):
    if isinstance(error, ApiError):
        return error.status in TRANSIENT_STATUS
    return isinstance(error, TRANSPORT_ERRORS)


def ambiguous_mutation(error):
    return (
        transient(error)
        or isinstance(error, json.JSONDecodeError)
        or (isinstance(error, ApiError) and error.status in {409, 422})
    )


def is_prerelease(tag):
    return "-" in tag.split("+", 1)[0]


def validate_repository(host, repo):
    """Require a public destination in both preflight and independent verification."""
    if (
        repo.get("private") is True
        or repo.get("visibility") not in {None, "public"}
        or (repo.get("private") is not False and repo.get("visibility") != "public")
    ):
        raise ValueError(f"The repository on {host} is not publicly accessible")


def validate_release_state(host, tag, release, *, published=False):
    """Apply the same tag, visibility and SemVer policy before and after mutations."""
    if release.get("tag_name") != tag or not isinstance(release.get("draft"), bool):
        raise ValueError(f"Unexpected release for {tag} on {host}")
    if published and release["draft"]:
        raise ValueError(f"Published release {tag} not found on {host}")
    if release.get("is_authorized_only") is True:
        raise ValueError(f"Release {tag} on {host} requires authorization")
    if release.get("prerelease") is not is_prerelease(tag):
        raise ValueError(f"Unexpected prerelease state for {tag} on {host}")


def selected_release(records, tag):
    matches = [record for record in records if record["tag_name"] == tag]
    if len(matches) > 1:
        raise ValueError(f"Multiple releases use {tag}")
    return matches[0] if matches else None


def release_page(api, path, page=1):
    releases = api.json("GET", f"{path}?per_page=30&page={page}")
    if not isinstance(releases, list):
        raise TypeError(f"GET {path} did not return a release list")
    return releases


def listed_releases(api, path):
    for page in count(1):
        batch = release_page(api, path, page)
        yield from batch
        if len(batch) < 30:
            return


def repo_path(repository):
    parts = repository.split("/")
    if len(parts) != 2 or any(not part or part in {".", ".."} for part in parts):
        raise ValueError("The release repository must identify owner/name")
    owner, name = parts
    return f"/repos/{component(owner)}/{component(name)}"


def release_api(host):
    if host not in RELEASE_HOSTS:
        raise ValueError(f"Unsupported release host: {host}")
    repository = os.environ[f"{host.upper()}_REPOSITORY"]
    token = os.environ[f"{host.upper()}_API_TOKEN"].strip()
    if not token:
        raise ValueError("The release credential is empty")
    if any(not 33 <= ord(character) <= 126 for character in token):
        raise ValueError("The release credential contains invalid characters")
    if host == "github":
        base, accept = "https://api.github.com", "application/vnd.github+json"
    else:
        base, accept = GITVERSE_API_BASE, "application/vnd.gitverse.object+json;version=1"
    return Api(base, f"Bearer {token}", accept=accept), repo_path(repository)


def gitverse_release_by_tag(api, releases, tag):
    try:
        release = api.json("GET", f"{releases}/tags/{component(tag)}")
    except ApiError as error:
        if error.status == 404 and error.code == "RELEASE_OR_TAG_NOT_FOUND":
            return None
        raise
    if release["tag_name"] != tag:
        raise ValueError(f"Unexpected GitVerse release for {tag}")
    return release


def find_release(api, host, releases, tag):
    if host == "github":
        return selected_release(listed_releases(api, releases), tag)
    return gitverse_release_by_tag(api, releases, tag)


@dataclass(frozen=True)
class ReleaseInspection:
    state: str
    missing: tuple[str, ...]
    starters: tuple[str, ...]


def inspect_release(host, tag, files=()):
    """Check read access and release lookup without creating or changing a release."""
    api, repository = release_api(host)
    validate_repository(host, api.json("GET", repository))
    display = {"github": "GitHub", "gitverse": "GitVerse"}[host]
    print(f"{display} repository is accessible: {repository}", flush=True)
    release = find_release(api, host, f"{repository}/releases", tag)
    if release is None:
        print(f"{display} has no release for the verified tag {tag}", flush=True)
        missing = files
        state = "missing"
        starters = ()
    else:
        validate_release_state(host, tag, release)
        state = "draft" if release["draft"] else "published"
        print(f"{display} release for {tag} is accessible ({state})", flush=True)
        missing = missing_archives(api, host, f"{repository}/releases", release, files)
        starters = tuple(
            file.name
            for file in missing
            if (asset := find_asset(release.get("assets", []), file.name)) is not None
            and is_starter(host, asset)
        )
        if missing and host == "github":
            github_upload_path(release, f"{repository}/releases/{component(release['id'])}")
    for file in files:
        if file.name in starters:
            asset_state = "incomplete starter (would recover)"
        elif file in missing:
            asset_state = "missing (would upload)"
        else:
            asset_state = "verified (already present)"
        print(f"{display}: {file.name}: {asset_state}", flush=True)
    return ReleaseInspection(state, tuple(file.name for file in missing), starters)


def preflight(host, tag, files=()):
    return inspect_release(host, tag, files).missing


def github_upload_path(release, path):
    address = urlsplit(release["upload_url"].split("{", 1)[0])
    if (
        f"{address.scheme}://{address.netloc}" != GITHUB_UPLOAD_BASE
        or unquote(address.path).casefold() != unquote(f"{path}/assets").casefold()
        or address.query
        or address.fragment
    ):
        raise ValueError("Unexpected GitHub asset upload URL for the verified release")
    return address.path


def gitverse_asset_path(asset, path):
    address = urlsplit(asset.get("url") or asset.get("browser_download_url") or "")
    if address.scheme == "https" and address.netloc == "api.gitverse.ru":
        return address.path + (f"?{address.query}" if address.query else "")
    return f"{path}/assets/{component(asset['id'])}/download"


def find_asset(assets, filename):
    matches = [asset for asset in assets if asset["name"] == filename]
    if not matches:
        return None
    if len(matches) != 1:
        raise ValueError(f"Conflicting release asset: {filename}")
    return matches[0]


def download_archive(api, host, releases, path, asset):
    """Read an attachment using the media type required by its platform."""
    accept = "application/octet-stream"
    if host == "github":
        download = f"{releases}/assets/{component(asset['id'])}"
    else:
        download = gitverse_asset_path(asset, path)
        accept = None
    return api.request("GET", download, accept=accept)


def matching_archive(api, host, releases, path, assets, filename, expected):
    asset = find_asset(assets, filename)
    if asset is None:
        return False
    if download_archive(api, host, releases, path, asset) != expected:
        raise ValueError(f"Conflicting release asset: {filename}")
    return "API"


def verify_published(host, tag, file):
    """Compare the completed remote release attachment with the one prepared locally."""
    api, repository = release_api(host)
    releases = f"{repository}/releases"
    release = find_release(api, host, releases, tag)
    if release is None:
        raise ValueError(f"Published release {tag} not found on {host}")
    validate_release_state(host, tag, release, published=True)
    path = f"{releases}/{component(release['id'])}"
    assets = release.get("assets", [])
    method = matching_archive(api, host, releases, path, assets, file.name, file.read_bytes())
    if not method:
        raise ValueError(f"Missing release archive: {file.name}")
    print(f"Published release {tag} on {host}: {file.name} matches ({method})")
    return method


def upload_asset(api, github, upload_path, name, file):
    destination = f"{upload_path}?{urlencode({'name': name})}"
    if github:
        api.request(
            "POST",
            destination,
            base=GITHUB_UPLOAD_BASE,
            data=file.read_bytes(),
            content_type="application/octet-stream",
        )
    else:
        api.upload(destination, "attachment", file, name=name)


def is_starter(host, asset):
    return host == "github" and asset.get("state") == "starter" and asset.get("size") == 0


def missing_archives(api, host, releases, release, files):
    """Verify all present archives before any mutation, including in an existing release."""
    path = f"{releases}/{component(release['id'])}"
    assets = release.get("assets", [])
    missing = []
    for file in files:
        asset = find_asset(assets, file.name)
        if asset is None or is_starter(host, asset):
            missing.append(file)
        else:
            matching_archive(api, host, releases, path, assets, file.name, file.read_bytes())
    if missing and release.get("immutable"):
        raise ValueError(f"Cannot add assets to immutable release {release['tag_name']}")
    return missing


@dataclass
class StagedRelease:
    host: str
    api: Api
    releases: str
    release: dict
    recovered_starters: list[str] = field(default_factory=list)

    @property
    def path(self):
        return f"{self.releases}/{component(self.release['id'])}"

    def refresh(self):
        record = self.api.json("GET", self.path)
        validate_release_state(self.host, self.release["tag_name"], record)
        if record["id"] != self.release["id"] or record["tag_name"] != self.release["tag_name"]:
            raise ValueError(f"Unexpected release for {self.release['tag_name']}")
        self.release = record
        return record


def release_description(root, ref, tag):
    """Read the selected version's notes in both languages from the Git snapshot."""
    paths = ("CHANGELOG.md", "CHANGELOG_EN.md")
    present = git(root, "ls-tree", "--name-only", ref, "--", *paths).decode("utf-8").splitlines()
    if not present:
        # Older catalog tags predate the changelog convention.
        return f"## Русский\n\nВыпуск {tag}.\n\n## English\n\nRelease {tag}."
    if set(present) != set(paths):
        raise ValueError("Both changelogs are required for the release description")
    sections = []
    for path in paths:
        content = git(root, "show", f"{ref}:{path}").decode("utf-8")
        headings = list(re.finditer(r"(?m)^##[ \t]+([^\n]+)$", content))
        matches = [index for index, heading in enumerate(headings) if heading[1].strip() == tag[1:]]
        if len(matches) != 1:
            raise ValueError(f"{path} must contain exactly one entry for {tag}")
        index = matches[0]
        end = headings[index + 1].start() if index + 1 < len(headings) else len(content)
        notes = content[headings[index].end() : end].strip()
        if not notes:
            raise ValueError(f"The release entry in {path} is empty")
        sections.append(notes)
    return f"## Русский\n\n{sections[0]}\n\n## English\n\n{sections[1]}"


def create_draft(api, host, releases, tag, check_tag, *, description=None):
    draft = {
        "tag_name": tag,
        "name": tag,
        "draft": True,
        "prerelease": is_prerelease(tag),
        "body": description or f"## Русский\n\nВыпуск {tag}.\n\n## English\n\nRelease {tag}.",
    }
    if check_tag:
        check_tag()
    try:
        release = api.json("POST", releases, draft)
    except MUTATION_ERRORS as error:
        if not ambiguous_mutation(error):
            raise
        release = find_release(api, host, releases, tag)
        if release is None:
            raise
    else:
        if release["tag_name"] != tag or not release["draft"]:
            raise ValueError(f"Unexpected draft returned for {tag}")
    return release


def stage_release(host, tag, files, check_tag, *, description=None):
    api, repository = release_api(host)
    releases = f"{repository}/releases"
    release = find_release(api, host, releases, tag)
    if release is None:
        release = create_draft(api, host, releases, tag, check_tag, description=description)
    validate_release_state(host, tag, release)
    staged = StagedRelease(host, api, releases, release)
    missing = missing_archives(api, host, releases, release, files)
    if missing and host == "github":
        github_upload_path(release, staged.path)
    for file in missing:
        if check_tag:
            check_tag()
        # Verify the whole expected collection before every mutation.
        record = staged.refresh()
        if file not in missing_archives(api, host, releases, record, files):
            continue
        asset = find_asset(record.get("assets", []), file.name)
        upload_path = (
            github_upload_path(record, staged.path) if host == "github" else f"{staged.path}/assets"
        )
        if asset is not None:
            # missing_archives admits only a verified empty GitHub starter here.
            try:
                api.request("DELETE", f"{releases}/assets/{component(asset['id'])}")
            except MUTATION_ERRORS as error:
                if not ambiguous_mutation(error) and not (
                    isinstance(error, ApiError) and error.status == 404
                ):
                    raise
            if check_tag:
                check_tag()
            record = staged.refresh()
            if file not in missing_archives(api, host, releases, record, files):
                staged.recovered_starters.append(file.name)
                print(f"Incomplete GitHub starter resolved: {file.name}", flush=True)
                continue
            if find_asset(record.get("assets", []), file.name) is not None:
                raise ValueError(f"Release starter was not removed: {file.name}")
            upload_path = github_upload_path(record, staged.path)
            staged.recovered_starters.append(file.name)
            print(f"Recovered incomplete GitHub starter: {file.name}", flush=True)
        try:
            upload_asset(api, host == "github", upload_path, file.name, file)
        except MUTATION_ERRORS as error:
            if not ambiguous_mutation(error):
                raise
            if file in missing_archives(api, host, releases, staged.refresh(), files):
                raise
    if missing or release["draft"]:
        record = staged.refresh()
        remaining = missing_archives(api, host, releases, record, files)
        if remaining:
            raise ValueError(f"Missing release archive: {remaining[0].name}")
    return staged


def complete_release(staged, files, check_tag=None):
    """Publish a verified draft after both hosts have finished uploading their archives."""
    validate_release_state(staged.host, staged.release["tag_name"], staged.release)
    if not staged.release["draft"]:
        return
    if check_tag:
        check_tag()
    record = staged.refresh()
    remaining = missing_archives(staged.api, staged.host, staged.releases, record, files)
    if remaining:
        raise ValueError(f"Missing release archive: {remaining[0].name}")
    if not record["draft"]:
        return
    try:
        published = staged.api.json("PATCH", staged.path, {"draft": False})
    except MUTATION_ERRORS as error:
        if not ambiguous_mutation(error):
            raise
        published = staged.refresh()
        if published["draft"]:
            raise
    if (
        published["id"] != record["id"]
        or published["tag_name"] != record["tag_name"]
        or published["draft"]
    ):
        raise ValueError(f"Release {record['tag_name']} was not confirmed as published")
    validate_release_state(staged.host, record["tag_name"], published, published=True)
    staged.release = published


def publish(host, tag, files, *, check_tag=None, finalize=True, description=None):
    staged = stage_release(host, tag, files, check_tag, description=description)
    if finalize:
        complete_release(staged, files, check_tag)
        print(f"Verified published release {tag} on {host}")
    return staged

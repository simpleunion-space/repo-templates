"""Publish and verify the prepared catalog archives on each release host."""

import json
import os
import re
from http.client import IncompleteRead
from itertools import count
from time import sleep
from urllib.error import HTTPError, URLError
from urllib.parse import quote, unquote, urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from uuid import uuid4

RELEASE_HOSTS = ("github", "gitverse")
GITHUB_UPLOAD_BASE = "https://uploads.github.com"
GITVERSE_API_BASE = "https://api.gitverse.ru"
TRANSIENT_STATUS = frozenset({429, 500, 502, 503, 504})


class ApiError(ValueError):
    def __init__(self, method, url, status, code=None):
        self.status = status
        self.code = code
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
                sleep(2**attempt)

    def request_once(self, method, path, data, content_type, accept, base):
        request = Request(f"{base}{path}", data=data, method=method)
        if self.credential is not None:
            request.add_unredirected_header("Authorization", self.credential)
        request.add_header("Accept", accept or self.accept)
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
            raise ApiError(method, f"{base}{route}", error.code, code) from None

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


def preflight(host, tag):
    """Check read access and release lookup without creating or changing a release."""
    api, repository = release_api(host)
    api.json("GET", repository)
    display = {"github": "GitHub", "gitverse": "GitVerse"}[host]
    print(f"{display} repository is accessible: {repository}", flush=True)
    release = find_release(api, host, f"{repository}/releases", tag)
    if release is None:
        print(f"{display} has no release for the verified tag {tag}", flush=True)
    else:
        print(f"{display} release for {tag} is accessible", flush=True)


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


def matching_archive(api, host, releases, path, assets, filename, expected):
    asset = find_asset(assets, filename)
    if asset is None:
        return False
    accept = "application/octet-stream"
    if host == "github":
        download = f"{releases}/assets/{component(asset['id'])}"
    else:
        download = gitverse_asset_path(asset, path)
        accept = None
    downloaded = api.request("GET", download, accept=accept)
    if downloaded != expected:
        raise ValueError(f"Conflicting release asset: {filename}")
    return "API"


def verify_published(host, tag, file):
    """Compare the completed remote release attachment with the one prepared locally."""
    api, repository = release_api(host)
    releases = f"{repository}/releases"
    release = find_release(api, host, releases, tag)
    if release is None or release["draft"]:
        raise ValueError(f"Published release {tag} not found on {host}")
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


def publish_draft_host(host, tag, files):
    github = host == "github"
    api, repository = release_api(host)
    releases = f"{repository}/releases"

    release = find_release(api, host, releases, tag)
    if release is None:
        draft = {
            "tag_name": tag,
            "name": tag,
            "draft": True,
            "prerelease": is_prerelease(tag),
        }
        if github:
            draft["generate_release_notes"] = True
        else:
            draft["body"] = f"Catalog release {tag}."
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

    release_id = release["id"]
    path = f"{releases}/{component(release_id)}"

    def refresh():
        result = api.json("GET", path)
        if result["id"] != release_id or result["tag_name"] != tag:
            raise ValueError(f"Unexpected release for {tag}")
        return result

    def matching_asset(assets, file):
        return matching_archive(api, host, releases, path, assets, file.name, file.read_bytes())

    assets = list(release.get("assets", []))
    starters = []
    if github and release["draft"]:
        # A failed GitHub upload may leave an empty starter placeholder.
        for file in files:
            asset = find_asset(assets, file.name)
            if asset and asset.get("state") == "starter" and asset.get("size") == 0:
                starters.append(asset)
                assets.remove(asset)
    missing = [file for file in files if not matching_asset(assets, file)]
    if not release["draft"] and not missing:
        return
    if missing and release.get("immutable"):
        raise ValueError(f"Cannot add assets to immutable release {tag}")
    for asset in starters:
        try:
            api.request("DELETE", f"{releases}/assets/{component(asset['id'])}")
        except ApiError as error:
            if error.status != 404:
                raise
    for file in missing:
        upload_path = github_upload_path(release, path) if github else f"{path}/assets"
        try:
            upload_asset(api, github, upload_path, file.name, file)
        except MUTATION_ERRORS as error:
            if not ambiguous_mutation(error):
                raise
            if not matching_asset(refresh()["assets"], file):
                raise
    release = refresh()
    for file in files:
        if not matching_asset(release["assets"], file):
            raise ValueError(f"Missing release archive: {file.name}")
    if release["draft"]:
        try:
            published = api.json("PATCH", path, {"draft": False})
        except MUTATION_ERRORS as error:
            if not ambiguous_mutation(error):
                raise
            published = refresh()
            if published["draft"]:
                raise
        if published["id"] != release_id or published["tag_name"] != tag or published["draft"]:
            raise ValueError(f"Release {tag} was not confirmed as published")


def publish(host, tag, files):
    if host not in RELEASE_HOSTS:
        raise ValueError(f"Unsupported release host: {host}")
    publish_draft_host(host, tag, files)
    print(f"Verified published release {tag} on {host}")

"""Publish verified catalog assets on GitHub and GitVerse."""

import hashlib
import json
import os
import re
from itertools import count
from urllib.error import HTTPError
from urllib.parse import quote, unquote, urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from uuid import uuid4

RELEASE_HOSTS = ("github", "gitverse")
GITHUB_UPLOAD_BASE = "https://uploads.github.com"
GITVERSE_API_BASE = "https://api.gitverse.ru"


class ApiError(ValueError):
    def __init__(self, method, url, status, code=None):
        self.status = status
        self.code = code
        detail = f"HTTP {status}, {code}" if code else f"HTTP {status}"
        super().__init__(f"{method} {url} failed ({detail})")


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
        if not credential.strip():
            raise ValueError("The release credential is empty")
        self.base = base
        self.credential = credential
        self.accept = accept
        self.opener = build_opener(DownloadRedirects())

    def request(self, method, path, *, data=None, content_type=None, accept=None, base=None):
        base = base or self.base
        request = Request(f"{base}{path}", data=data, method=method)
        request.add_unredirected_header("Authorization", self.credential)
        request.add_header("Accept", accept or self.accept)
        if content_type:
            request.add_header("Content-Type", content_type)
        try:
            with self.opener.open(request, timeout=120) as response:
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


def is_prerelease(tag):
    return "-" in tag.split("+", 1)[0]


def selected_release(records, tag):
    matches = [record for record in records if record["tag_name"] == tag]
    if len(matches) > 1:
        raise ValueError(f"Multiple releases use {tag}")
    return matches[0] if matches else None


def matching_files(files, records, digest, *, names=None):
    """Return missing artifacts and reject duplicate names or conflicting contents."""
    pending = []
    for file, expected in files.items():
        name = names[file] if names else file.name
        matches = [record for record in records if record["name"] == name]
        if not matches:
            pending.append(file)
        elif len(matches) != 1 or digest(matches[0]) != expected:
            raise ValueError(f"Conflicting release asset: {name}")
    return pending


def require_complete(missing):
    if missing:
        raise ValueError("Missing release assets: " + ", ".join(file.name for file in missing))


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
    owner, name = repository.split("/")
    if not owner or not name:
        raise ValueError("The CI repository must identify owner/name")
    return f"/repos/{component(owner)}/{component(name)}"


def release_api(host):
    github = host == "github"
    repository = os.environ["GITHUB_REPOSITORY" if github else "GITVERSE_REPOSITORY"]
    token = os.environ["GH_TOKEN" if github else "GITVERSE_API_TOKEN"].strip()
    if not token:
        raise ValueError("The release credential is empty")
    base = "https://api.github.com" if github else GITVERSE_API_BASE
    accept = (
        "application/vnd.github+json"
        if github
        else "application/vnd.gitverse.object+json;version=1"
    )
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


def check_gitverse_access(tag):
    """Test access to GitVerse's repository and exact release for a verified tag."""
    api, repository = release_api("gitverse")
    api.json("GET", repository)
    print(f"GitVerse repository is accessible: {repository}", flush=True)
    release = gitverse_release_by_tag(api, f"{repository}/releases", tag)
    if release is None:
        print(f"GitVerse has no release for the verified tag {tag}", flush=True)
    else:
        print(f"GitVerse release for {tag} is accessible", flush=True)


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


def publish_draft_host(host, tag, commit, files, verify_tag):
    github = host == "github"
    api, repository = release_api(host)
    releases = f"{repository}/releases"
    if github:
        release = selected_release(listed_releases(api, releases), tag)
    else:
        release = gitverse_release_by_tag(api, releases, tag)
    if release is None:
        verify_tag()
        draft = {
            "tag_name": tag,
            "target_commitish": commit,
            "name": tag,
            "draft": True,
            "prerelease": is_prerelease(tag),
        }
        if github:
            draft["generate_release_notes"] = True
        else:
            draft["body"] = f"Catalog release {tag} ({commit})."
        try:
            release = api.json("POST", releases, draft)
        except ApiError as error:
            if github or error.status != 409:
                raise
            release = gitverse_release_by_tag(api, releases, tag)
            if release is None:
                raise
        else:
            if release["tag_name"] != tag or not release["draft"]:
                raise ValueError(f"Unexpected draft returned for {tag}")

    release_id = release["id"]
    path = f"{releases}/{component(release_id)}"

    def digest(asset):
        checksum = asset.get("digest") or ""
        if checksum.startswith("sha256:"):
            return checksum.removeprefix("sha256:")
        download = (
            f"{releases}/assets/{component(asset['id'])}"
            if github
            else gitverse_asset_path(asset, path)
        )
        accept = "application/octet-stream" if github else None
        return hashlib.sha256(api.request("GET", download, accept=accept)).hexdigest()

    # GitVerse requires an extension on every attachment name.
    names = {file: file.name if github or file.suffix else f"{file.name}.txt" for file in files}
    missing = matching_files(files, release.get("assets", []), digest, names=names)
    if not release["draft"]:
        require_complete(missing)
        return
    upload_path = github_upload_path(release, path) if github and missing else f"{path}/assets"
    for file in missing:
        verify_tag()
        name = names[file]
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
    release = api.json("GET", path)
    if release["id"] != release_id or release["tag_name"] != tag:
        raise ValueError(f"Unexpected release for {tag}")
    require_complete(matching_files(files, release["assets"], digest, names=names))
    if release["draft"]:
        verify_tag()
        published = api.json("PATCH", path, {"draft": False})
        if published["id"] != release_id or published["tag_name"] != tag or published["draft"]:
            raise ValueError(f"Release {tag} was not confirmed as published")


def publish(host, tag, commit, files, verify_tag):
    if host not in RELEASE_HOSTS:
        raise ValueError(f"Unsupported release host: {host}")
    verify_tag()
    publish_draft_host(host, tag, commit, files, verify_tag)
    print(f"Verified published release {tag} on {host}")

"""Publish verified catalog assets on GitHub and GitVerse."""

import hashlib
import json
import os
import subprocess
from itertools import count
from urllib.error import HTTPError
from urllib.parse import quote, urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from uuid import uuid4

RELEASE_HOSTS = ("github", "gitverse")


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

    def request(self, method, path, *, data=None, content_type=None, accept=None):
        request = Request(f"{self.base}{path}", data=data, method=method)
        request.add_unredirected_header("Authorization", self.credential)
        request.add_header("Accept", accept or self.accept)
        if content_type:
            request.add_header("Content-Type", content_type)
        try:
            with self.opener.open(request, timeout=120) as response:
                return response.read()
        except HTTPError as error:
            raise ValueError(f"{method} {self.base}{path} failed (HTTP {error.code})") from None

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


def selected_release(records, key, tag):
    matches = [record for record in records if record[key] == tag]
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


def listed_releases(api, path):
    for page in count(1):
        batch = api.json("GET", f"{path}?per_page=30&page={page}")
        yield from batch
        if len(batch) < 30:
            return


def repo_path(repository):
    owner, name = repository.split("/")
    if not owner or not name:
        raise ValueError("The CI repository must identify owner/name")
    return f"/repos/{component(owner)}/{component(name)}"


def create_github_draft(repository, tag):
    command = [
        "gh",
        "release",
        "create",
        tag,
        "--repo",
        repository,
        "--verify-tag",
        "--draft",
        "--generate-notes",
        "--title",
        tag,
    ]
    if is_prerelease(tag):
        command.append("--prerelease")
    subprocess.run(command, check=True)


def gitverse_asset_path(asset, path):
    address = urlsplit(asset.get("url") or asset.get("browser_download_url") or "")
    if address.scheme == "https" and address.netloc == "api.gitverse.ru":
        return address.path + (f"?{address.query}" if address.query else "")
    return f"{path}/assets/{component(asset['id'])}/download"


def publish_draft_host(host, tag, commit, files, verify_tag):
    github = host == "github"
    repository = os.environ["GITHUB_REPOSITORY" if github else "GITVERSE_REPOSITORY"]
    token = os.environ["GH_TOKEN" if github else "GITVERSE_API_TOKEN"]
    if not token.strip():
        raise ValueError("The release credential is empty")
    base = "https://api.github.com" if github else "https://api.gitverse.ru"
    accept = (
        "application/vnd.github+json"
        if github
        else "application/vnd.gitverse.object+json;version=1"
    )
    api = Api(base, f"Bearer {token}", accept=accept)
    releases = f"{repo_path(repository)}/releases"
    release = selected_release(listed_releases(api, releases), "tag_name", tag)
    if release is None:
        verify_tag()
        if github:
            create_github_draft(repository, tag)
            release = selected_release(listed_releases(api, releases), "tag_name", tag)
        else:
            release = api.json(
                "POST",
                releases,
                {
                    "tag_name": tag,
                    "target_commitish": commit,
                    "name": tag,
                    "body": f"Catalog release {tag} ({commit}).",
                    "draft": True,
                    "prerelease": is_prerelease(tag),
                },
            )
        if not release or release["tag_name"] != tag:
            raise ValueError(f"Cannot find the newly created release {tag}")

    path = f"{releases}/{component(release['id'])}"

    def digest(asset):
        checksum = asset.get("digest") or ""
        if checksum.startswith("sha256:"):
            return checksum.removeprefix("sha256:")
        download = (
            f"{releases}/assets/{component(asset['id'])}"
            if github
            else gitverse_asset_path(asset, path)
        )
        return hashlib.sha256(
            api.request("GET", download, accept="application/octet-stream")
        ).hexdigest()

    # GitVerse requires an extension on every attachment name.
    names = {file: file.name if github or file.suffix else f"{file.name}.txt" for file in files}
    missing = matching_files(files, release.get("assets", []), digest, names=names)
    if not release["draft"]:
        require_complete(missing)
        return
    for file in missing:
        verify_tag()
        if github:
            subprocess.run(
                ["gh", "release", "upload", tag, str(file), "--repo", repository], check=True
            )
        else:
            name = names[file]
            api.upload(f"{path}/assets?{urlencode({'name': name})}", "attachment", file, name=name)
    release = api.json("GET", path)
    if release["tag_name"] != tag:
        raise ValueError(f"Unexpected release for {tag}")
    require_complete(matching_files(files, release["assets"], digest, names=names))
    if release["draft"]:
        verify_tag()
        api.json("PATCH", path, {"draft": False})


def publish(host, tag, commit, files, verify_tag):
    if host not in RELEASE_HOSTS:
        raise ValueError(f"Unsupported release host: {host}")
    verify_tag()
    publish_draft_host(host, tag, commit, files, verify_tag)
    print(f"Verified published release {tag} on {host}")

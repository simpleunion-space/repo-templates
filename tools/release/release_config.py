"""Resolve publication destinations and read local API credentials."""

import os
import re
import subprocess
from pathlib import Path
from urllib.parse import urlsplit

from tools.generators.release import git
from tools.scripts.template_paths import git_command

HOSTS = {
    "github": ("github.com", "GITHUB_API_TOKEN", "GITHUB_REPOSITORY"),
    "gitverse": ("gitverse.ru", "GITVERSE_API_TOKEN", "GITVERSE_REPOSITORY"),
}
MAKE_ENV = ("MAKEFLAGS", "MAKEOVERRIDES", "MFLAGS", "GNUMAKEFLAGS")
ENV_FILE = "PUBLISH_ENV_FILE"
GIT_TIMEOUT = 120


def repository_name(url, host):
    """Accept only the expected platform and an unambiguous owner/repository path."""
    domain = HOSTS[host][0]
    if scp := re.fullmatch(r"git@([^:]+):(.+)", url):
        hostname, path = scp.groups()
    else:
        parsed = urlsplit(url)
        if (
            parsed.scheme not in {"https", "ssh"}
            or parsed.password is not None
            or parsed.username not in ({None} if parsed.scheme == "https" else {"git"})
            or parsed.query
            or parsed.fragment
        ):
            raise ValueError(f"Invalid or credential-bearing {host} remote URL")
        hostname, path = parsed.hostname, parsed.path.removeprefix("/")
    path = path.removesuffix(".git")
    if hostname != domain or not re.fullmatch(r"[A-Za-z0-9._-]+/[A-Za-z0-9._-]+", path):
        raise ValueError(f"The {host} remote must address an owner/repository on {domain}")
    if any(segment in {".", ".."} for segment in path.split("/")):
        raise ValueError(f"Invalid repository path for {host}")
    return path


def remote_url(root, host, *, push=False):
    arguments = ["remote", "get-url", "--all"]
    if push:
        arguments.append("--push")
    urls = git(root, *arguments, host).decode("utf-8").splitlines()
    if len(urls) != 1:
        raise ValueError(f"Configure exactly one {'push' if push else 'fetch'} URL for {host}")
    repository_name(urls[0], host)
    return urls[0]


def repository_for_remote(root, host):
    fetch = repository_name(remote_url(root, host), host)
    push = repository_name(remote_url(root, host, push=True), host)
    if fetch != push:
        raise ValueError(f"The fetch and push repositories differ for {host}")
    return fetch


def https_remote(host, repository):
    """Use the verified repository name to address the public HTTPS Git endpoint."""
    address = f"https://{HOSTS[host][0]}/{repository}.git"
    if repository_name(address, host) != repository:
        raise ValueError(f"Invalid repository name for {host}")
    return address


def public_git(root, *arguments):
    """Read public Git refs without credentials or transport rewrites."""
    env = {
        key: value
        for key, value in without_publication_credentials(os.environ).items()
        if not key.upper().startswith("GIT_")
    }
    env.update(
        GIT_CONFIG_GLOBAL=os.devnull,
        GIT_CONFIG_NOSYSTEM="1",
        GIT_ALLOW_PROTOCOL="https",
        GIT_TERMINAL_PROMPT="0",
        GIT_NO_REPLACE_OBJECTS="1",
        GIT_NO_LAZY_FETCH="1",
        GIT_OPTIONAL_LOCKS="0",
    )
    command = git_command(
        root,
        "-c",
        "credential.helper=",
        "-c",
        "http.followRedirects=false",
        "-c",
        "http.sslVerify=true",
        *arguments,
    )
    for attempt in range(2):
        try:
            return subprocess.run(
                command, env=env, capture_output=True, check=False, timeout=GIT_TIMEOUT
            )
        except subprocess.TimeoutExpired:
            if attempt == 1:
                raise ValueError(f"Git HTTPS {arguments[0]} timed out") from None


def unity_env_file(root, environment):
    """Resolve the shared Unity credentials file before entering a temporary checkout."""
    return (root / Path(environment.get("UNITY_ENV_FILE") or ".env")).resolve()


def credentials(root, environment, *, hosts=HOSTS):
    token_keys = tuple(HOSTS[host][1] for host in hosts)
    explicit = environment.get(ENV_FILE)
    path = root / Path(explicit or ".env")
    values = {}
    if explicit or path.is_file():
        try:
            contents = path.read_text(encoding="utf-8-sig")
        except (OSError, UnicodeError) as error:
            raise ValueError(f"Cannot read publication credentials from {path}") from error
        for line in contents.splitlines():
            key, equals, value = line.partition("=")
            key = key.strip()
            if equals and key in token_keys:
                if key in values:
                    raise ValueError(f"Duplicate publication credential {key} in {path}")
                value = value.strip()
                if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
                    value = value[1:-1]
                values[key] = value
    values.update((key, environment[key]) for key in token_keys if key in environment)
    missing = [key for key in token_keys if not values.get(key, "").strip()]
    if missing:
        raise ValueError(f"Set {', '.join(missing)} in {path} or the process environment")
    return values


def without_publication_credentials(environment):
    excluded = (
        *MAKE_ENV,
        ENV_FILE,
        "GITHUB_TOKEN",
        "REPO_RELEASE_TOKEN",
        "UNITY_SERVICE_ACCOUNT_ID",
        "UNITY_SERVICE_ACCOUNT_SECRET",
    )
    return {
        key: value
        for key, value in environment.items()
        if key.upper() not in excluded and not key.upper().endswith("_API_TOKEN")
    }

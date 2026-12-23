"""Read the Unity service account keys from a local UTF-8 dotenv file."""

ENV_FILE = "UNITY_ENV_FILE"
SERVICE_KEYS = ("UNITY_SERVICE_ACCOUNT_ID", "UNITY_SERVICE_ACCOUNT_SECRET")
MAKE_ENV = ("MAKEFLAGS", "MAKEOVERRIDES", "MFLAGS", "GNUMAKEFLAGS")


def read_credentials(path):
    if not path.is_file():
        raise ValueError(f"Unity credentials file is missing or is not a regular file: {path}")
    try:
        contents = path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError) as error:
        raise ValueError(
            f"Cannot read Unity credentials from {path}. Expected a UTF-8 .env file."
        ) from error
    credentials = {}
    for line in contents.splitlines():
        key, equals, value = line.partition("=")
        key = key.strip()
        if not equals or key not in SERVICE_KEYS:
            continue
        if key in credentials:
            raise ValueError(f"Duplicate Unity credential {key} in {path}.")
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        credentials[key] = value
    return credentials


def require_credentials(values, *, source="the Unity credentials file or process environment"):
    missing = [key for key in SERVICE_KEYS if not values.get(key, "").strip()]
    if missing:
        raise ValueError(f"Set {', '.join(missing)} in {source}.")
    invalid = [key for key in SERVICE_KEYS if any(c in values[key] for c in "\r\n\0")]
    if invalid:
        raise ValueError(f"Invalid multiline Unity credential: {', '.join(invalid)}.")


def without_credentials(env):
    """Keep Make's forwarded command-line variables out of subprocess environments too."""
    excluded = (*SERVICE_KEYS, ENV_FILE, *MAKE_ENV)
    return {key: value for key, value in env.items() if key.upper() not in excluded}

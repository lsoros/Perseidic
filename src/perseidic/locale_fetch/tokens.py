"""Load the Mapillary client token without logging it."""

from __future__ import annotations

import os
from pathlib import Path

from perseidic.locale_fetch.constants import TOKEN_ENV_NAME
from perseidic.locale_fetch.errors import FetchError


def repo_root() -> Path:
    """Locate the repository root from this package path.

    Purpose:
        Find pyproject.toml so `.env` is read from the repo root, not the process cwd alone.

    Usage:
        Call when resolving `.env` or default locale paths.

    Args:
        none

    Returns:
        Directory that contains pyproject.toml.

    Raises:
        FetchError: If no repo root can be found.

    Side effects:
        Reads parent directory names on disk. Raises FetchError if pyproject.toml is not found.
    """
    here = Path(__file__).resolve()
    for candidate in (here.parent, *here.parents):
        if (candidate / "pyproject.toml").is_file():
            return candidate
    raise FetchError("Could not find the repository root (missing pyproject.toml).")


def parse_env_file(path: Path) -> dict[str, str]:
    """Read KEY=VALUE pairs from a dotenv-style file.

    Purpose:
        Provide a tiny `.env` parser so fetch does not add python-dotenv.

    Usage:
        Call only when the process environment lacks MAPILLARY_ACCESS_TOKEN. Do not print the result.

    Args:
        path: Path to a dotenv file. Missing files yield an empty mapping.

    Returns:
        Mapping of keys to raw values with surrounding quotes stripped. Comments and blank lines are skipped.

    Raises:
        OSError: If an existing file cannot be read.

    Side effects:
        Reads `path` when it exists. Does not log values. Raises OSError when an existing file cannot be read.
    """
    values: dict[str, str] = {}
    if not path.is_file():
        return values
    for line in path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, raw_value = stripped.split("=", 1)
        key = key.strip()
        value = raw_value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {'"', "'"}:
            value = value[1:-1]
        if key:
            values[key] = value
    return values


def load_mapillary_token() -> str:
    """Load MAPILLARY_ACCESS_TOKEN from the environment, then repo-root `.env`.

    Purpose:
        Supply the Mapillary SDK with a client token for stills download.

    Usage:
        Call only on a stills run, before any Mapillary SDK import or call. A graph-only run must not call this.

    Args:
        none

    Returns:
        Non-empty token string.

    Raises:
        FetchError: If the token is missing or empty, or if repo_root cannot find pyproject.toml. The missing-token message names the variable and `.env.example`.

    Side effects:
        May read repo-root `.env`. Prints `token loaded` or `token missing`. Never logs the value, prefix, or length. Raises FetchError when the token is missing or the repository root cannot be found.
    """
    token = (os.environ.get(TOKEN_ENV_NAME) or "").strip()
    if not token:
        env_path = repo_root() / ".env"
        token = (parse_env_file(env_path).get(TOKEN_ENV_NAME) or "").strip()
    if not token:
        print("token missing")
        raise FetchError(
            f"{TOKEN_ENV_NAME} is missing or empty. Set it in the environment or repo-root .env "
            "(see .env.example). The token is never accepted as a CLI flag."
        )
    print("token loaded")
    return token

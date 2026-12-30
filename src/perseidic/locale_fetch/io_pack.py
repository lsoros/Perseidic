"""Read and write locale pack JSON files."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from perseidic.locale_fetch.errors import FetchError


def write_json(path: Path, payload: dict[str, Any]) -> None:
    """Write pretty JSON with a trailing newline.

    Purpose:
        Persist graph.json or authoring.json in a stable, readable form.

    Usage:
        Call after a fetch stage has assembled the object.

    Args:
        path: Destination file. Parent directories are created.
        payload: JSON-serializable mapping.

    Returns:
        none

    Raises:
        OSError: If directories cannot be created or `path` cannot be written.
        TypeError: If `payload` is not JSON-serializable.

    Side effects:
        Creates parent directories and writes `path`. Raises OSError or TypeError when the write or serialization fails.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, sort_keys=False) + "\n", encoding="utf-8")


def read_json(path: Path) -> dict[str, Any]:
    """Read a JSON object from disk.

    Purpose:
        Load graph.json or authoring.json for later stages and validation.

    Usage:
        Call when a stage depends on an earlier pack file.

    Args:
        path: JSON file path.

    Returns:
        Parsed object.

    Raises:
        FetchError: If the file is missing or is not a JSON object.
        json.JSONDecodeError: If the file is not valid JSON.

    Side effects:
        Reads `path`. Raises FetchError if the file is missing or not a JSON object. json.loads can raise JSONDecodeError.
    """
    if not path.is_file():
        raise FetchError(f"Missing {path}.")
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise FetchError(f"{path} must contain a JSON object.")
    return payload

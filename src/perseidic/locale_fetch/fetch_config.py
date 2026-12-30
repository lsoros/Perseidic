"""Read the optional fetch config for graph mode, still search, and still size. Command-line values win when both are set."""

from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from perseidic.locale_fetch.constants import (
    DEFAULT_GRAPH_MODE,
    DEFAULT_STILL_MAX_DISTANCE_M,
    DEFAULT_STILL_MAX_SIZE_PX,
    DEFAULT_STILL_RING_WIDTH_M,
    GRAPH_MODES,
)
from perseidic.locale_fetch.errors import FetchError


@dataclass(frozen=True)
class StillSearch:
    """Distance limits for choosing a still near a pose. Build with resolve_still_search to validate them."""

    ring_width_m: float = DEFAULT_STILL_RING_WIDTH_M  # positive; nearer rings are searched first
    max_distance_m: float = DEFAULT_STILL_MAX_DISTANCE_M  # positive, inclusive outer limit


def load_fetch_config(path: Path) -> dict[str, Any]:
    """Load a fetch config mapping from YAML.

    Purpose:
        Read optional authoring settings without adding a new config dependency.

    Usage:
        Call when `--config` is passed. The file must document that the command line wins if both set the mode.

    Args:
        path: Config file path.

    Returns:
        Parsed mapping. An empty file becomes an empty mapping.

    Raises:
        FetchError: If the file is missing, unreadable, or not a mapping.

    Side effects:
        Reads the config file. Raises FetchError when the file cannot be used.
    """
    if not path.is_file():
        raise FetchError(f"Fetch config is missing: {path}")
    try:
        loaded = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise FetchError(f"Fetch config could not be parsed: {path}") from exc
    if loaded is None:
        return {}
    if not isinstance(loaded, dict):
        raise FetchError("Fetch config must be a mapping.")
    return loaded


def resolve_graph_mode(*, cli_mode: str | None, config_path: Path | None) -> str:
    """Choose the graph mode from the command line, then config, then the mst default.

    Purpose:
        Make `mst` the default while letting `--graph-mode` override `--config`.

    Usage:
        Call before lattice-flag checks. Unknown mode names fail.

    Args:
        cli_mode: Explicit `--graph-mode` value, or None when the flag was omitted.
        config_path: Optional `--config` path.

    Returns:
        One of mst, s2, or s3.

    Raises:
        FetchError: If the chosen mode is unknown, or the config cannot be read.

    Side effects:
        May read the config file. Raises FetchError for an unknown mode or a bad config.
    """
    mode = DEFAULT_GRAPH_MODE
    if config_path is not None:
        config = load_fetch_config(config_path)
        if "graph_mode" in config and config["graph_mode"] is not None:
            mode = str(config["graph_mode"])
    if cli_mode is not None:
        mode = cli_mode
    if mode not in GRAPH_MODES:
        raise FetchError(f"Unknown graph mode {mode!r}. Use mst, s2, or s3.")
    return mode


def _positive_meters(name: str, value: Any) -> float:
    """Return a distance setting as a float after checking that it is usable.

    Purpose:
        Reject settings that would make the ring search meaningless.

    Usage:
        Call from resolve_still_search on each chosen setting.

    Args:
        name: Setting name shown in the error message.
        value: Candidate distance in meters from the command line, config, or default.

    Returns:
        The distance in meters as a finite float greater than 0.

    Raises:
        FetchError: If value is not an int or float, is a bool, or is not finite and greater than 0.

    Side effects:
        Raises FetchError for an unusable value.
    """
    # bool is a subclass of int, so YAML `true` would otherwise pass as 1 meter.
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
        raise FetchError(f"{name} must be a positive number of meters, got {value!r}.")
    return float(value)


def resolve_still_search(
    *,
    cli_ring_width_m: float | None = None,
    cli_max_distance_m: float | None = None,
    config_path: Path | None = None,
) -> StillSearch:
    """Choose still search distances from the command line, then config, then defaults.

    Purpose:
        Let each still search flag override its own config key, as `--graph-mode` does for the mode.

    Usage:
        Call before any download so a bad setting fails early. A config key that is absent or null keeps the default.

    Args:
        cli_ring_width_m: Explicit `--still-ring-width` in meters, or None when omitted.
        cli_max_distance_m: Explicit `--still-max-distance` in meters, or None when omitted.
        config_path: Optional `--config` path. Reads `still_ring_width_m` and `still_max_distance_m`.

    Returns:
        Validated StillSearch. The ring width may exceed the maximum distance, which gives a single ring.

    Raises:
        FetchError: If the config cannot be read or a chosen setting is not a positive finite number.

    Side effects:
        May read the config file. Raises FetchError for a bad config or setting.
    """
    config = load_fetch_config(config_path) if config_path is not None else {}
    chosen = {}
    for name, cli_value, default in (
        ("still_ring_width_m", cli_ring_width_m, DEFAULT_STILL_RING_WIDTH_M),
        ("still_max_distance_m", cli_max_distance_m, DEFAULT_STILL_MAX_DISTANCE_M),
    ):
        value = cli_value if cli_value is not None else config.get(name)
        chosen[name] = _positive_meters(name, default if value is None else value)
    return StillSearch(
        ring_width_m=chosen["still_ring_width_m"],
        max_distance_m=chosen["still_max_distance_m"],
    )


def resolve_still_max_size(
    *,
    cli_max_size_px: int | None = None,
    config_path: Path | None = None,
) -> int:
    """Choose the still size cap from the command line, then config, then the default.

    Purpose:
        Let `--still-max-size` override the `still_max_size_px` config key.

    Usage:
        Call before any download so a bad cap fails early. A config key that is absent or null keeps the default.

    Args:
        cli_max_size_px: Explicit `--still-max-size` in pixels, or None when omitted.
        config_path: Optional `--config` path.

    Returns:
        Cap on the longer side of each saved still, in pixels, as an integer greater than 0.

    Raises:
        FetchError: If the config cannot be read or the chosen cap is not an integer greater than 0.

    Side effects:
        May read the config file. Raises FetchError for a bad config or cap.
    """
    value = cli_max_size_px
    if value is None and config_path is not None:
        value = load_fetch_config(config_path).get("still_max_size_px")
    if value is None:
        return DEFAULT_STILL_MAX_SIZE_PX
    # bool is a subclass of int, so YAML `true` would otherwise pass as 1 pixel.
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise FetchError(f"still_max_size_px must be a positive whole number of pixels, got {value!r}.")
    return value

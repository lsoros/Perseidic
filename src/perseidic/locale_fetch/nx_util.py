"""Lazy NetworkX import for fetch-time graph repair."""

from __future__ import annotations

from typing import Any

from perseidic.locale_fetch.errors import FetchError


def require_networkx() -> Any:
    """Import NetworkX, which ships with the osmnx fetch extra.

    Purpose:
        Keep graph repair available only when the fetch extra is installed.

    Usage:
        Call inside S2 and S3 functions before using NetworkX APIs.

    Args:
        none

    Returns:
        The imported networkx module.

    Raises:
        FetchError: If NetworkX is missing.

    Side effects:
        Imports networkx. Raises FetchError if NetworkX is missing.
    """
    try:
        import networkx as nx
    except ImportError as exc:
        raise FetchError(
            'NetworkX is not installed. Install the fetch extra: pip install -e ".[fetch]"'
        ) from exc
    return nx

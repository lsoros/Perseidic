"""Fetch-stage failures that the CLI turns into a non-zero exit."""

from __future__ import annotations


class FetchError(Exception):
    """A locale fetch stage failed before a playable pack was finished.

    Purpose:
        Carry a caller-visible fetch failure without leaking secrets.

    Usage:
        Raise from a fetch stage. The CLI prints the message and exits.
    """

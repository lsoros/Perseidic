"""Pluggable viewers for exported episode albums.

To add a format, subclass AlbumViewer in a new module and register it below.
"""

from perseidic.viewers.base import (
    AlbumView,
    AlbumViewer,
    ResolvedPhoto,
    load_view,
    register_viewer,
    render_album,
    viewer_names,
)
from perseidic.viewers.html_viewer import HtmlViewer

register_viewer(HtmlViewer())

__all__ = [
    "AlbumView",
    "AlbumViewer",
    "ResolvedPhoto",
    "load_view",
    "register_viewer",
    "render_album",
    "viewer_names",
]

"""HTML album viewer that links to the original locale-pack images.

Registered as `html`. The page holds no copied or embedded photo data, so it
must stay in the same place relative to the locale pack to keep showing photos.
Credits and source logos are written into the page itself.
"""

from __future__ import annotations

import base64
import os
from html import escape
from pathlib import Path
from typing import Any
from urllib.parse import quote

from perseidic.credits import SOURCE_LOGOS, ResolvedCredit
from perseidic.viewers.base import AlbumView, AlbumViewer, ResolvedPhoto

_STYLE = """
body { font-family: system-ui, sans-serif; margin: 2rem auto; max-width: 70rem; padding: 0 1rem; color: #222; }
.photo { display: flex; flex-wrap: wrap; gap: 1.5rem; margin: 1.5rem 0; padding-bottom: 1.5rem; border-bottom: 1px solid #ddd; }
.frame { flex: 1 1 28rem; }
.frame img { width: 100%; height: auto; display: block; }
.details { flex: 1 1 16rem; overflow-wrap: anywhere; }
.caption { font-size: 1.25rem; white-space: pre-wrap; margin-top: 0; }
.warning { background: #fdecea; color: #8a1c13; border-left: 4px solid #c62828; padding: 0.5rem 0.75rem; }
.placeholder { background: #eee; color: #555; padding: 4rem 1rem; text-align: center; }
dt { font-weight: 600; }
dd { margin: 0 0 0.5rem; }
.credit, footer { font-size: 0.875rem; color: #555; }
.credit { margin: 0.5rem 0 0; }
footer { margin-top: 2rem; }
footer .logo { height: 2.5rem; width: auto; display: block; }
"""

_WARNINGS = {
    "changed": "Image changed: the file no longer matches the checksum recorded during play. The current file is shown.",
    "missing": "Image missing: the original file could not be found.",
    "unverified": "Image unverified: the album has no checksum for this file.",
}


def _text(value: Any) -> str:
    """Escape a value for HTML text or a quoted attribute.

    Purpose:
        Keep captions and other recorded values from being read as markup.

    Usage:
        Call on every recorded value placed in the page.

    Args:
        value: Value to show. None is shown as "unknown".

    Returns:
        Escaped text.

    Side effects:
        none
    """
    return escape("unknown" if value is None else str(value), quote=True)


def _image_url(image: Path, page: Path) -> str:
    """Build a link from the page to an image file.

    Purpose:
        Reference the original image so the link works from both WSL and Windows browsers.

    Usage:
        Call for each image that exists.

    Args:
        image: Absolute image path.
        page: Path of the HTML page.

    Returns:
        Percent-encoded relative URL, or an absolute file URL when the two paths are on different drives.

    Side effects:
        none
    """
    try:
        rel = os.path.relpath(image, page.absolute().parent)
    except ValueError:
        return image.as_uri()
    return quote(Path(rel).as_posix())


def _link(text: str, url: str) -> str:
    """Render escaped text as a link when a URL is known.

    Purpose:
        Let optional credit links fall back to plain text.

    Usage:
        Call for names and licenses taken from credits, whose URLs are already limited to http(s).

    Args:
        text: Plain link text.
        url: Link target, or empty.

    Returns:
        HTML anchor, or escaped text when url is empty.

    Side effects:
        none
    """
    if not url:
        return _text(text)
    return f'<a href="{_text(url)}">{_text(text)}</a>'


def _credit_html(credit: ResolvedCredit) -> str:
    """Render the credit line shown under one photo.

    Purpose:
        Name the creator, original, license, and changes beside the image.

    Usage:
        Called by _photo_html for each photo that has a credit.

    Args:
        credit: Resolved credit for the image shown.

    Returns:
        HTML paragraph.

    Side effects:
        none
    """
    parts = [
        f"{_link('Photo', credit.image_url)} by {_link(credit.creator, credit.creator_url)}",
        _link(credit.license.name, credit.license.url),
    ]
    if credit.changes:
        parts.append(_text(credit.changes))
    return f'<p class="credit">{", ".join(parts)}</p>'


def _footer_html(view: AlbumView) -> str:
    """Render the page footer crediting image sources and map data.

    Purpose:
        Show each source's logo and terms once, along with the map data credit.

    Usage:
        Called once by HtmlViewer.render. Only sources of photos on the page are listed.

    Args:
        view: Checked album with credits.

    Returns:
        HTML footer, or an empty string when there is nothing to credit.

    Raises:
        OSError: If a bundled logo cannot be read.

    Side effects:
        Reads bundled logo files. Raises OSError when one cannot be read.
    """
    credits = view.credits
    if credits is None:
        return ""
    used = {item.credit.source for item in view.photos if item.credit}
    blocks = []
    for key, source in credits.sources.items():
        if key not in used:
            continue
        logo = ""
        if source.logo:
            # Embedded so the logo survives when the page is shared on its own.
            data = base64.b64encode(SOURCE_LOGOS[source.logo].read_bytes()).decode("ascii")
            logo = f'<img class="logo" src="data:image/png;base64,{data}" alt="{_text(source.name)} logo">'
            if source.url:
                logo = f'<a href="{_text(source.url)}">{logo}</a>'
        terms = _link(source.license.name, source.license.url)
        text = f"Images: {_link(source.name, source.url)}, licensed under {terms}."
        if source.notice:
            text += f" {_text(source.notice)}"
        blocks.append(f"{logo}<p>{text}</p>")
    if credits.map_data is not None:
        map_data = credits.map_data
        blocks.append(
            f"<p>Map data {_link(map_data.attribution, map_data.url)}, "
            f"available under {_link(map_data.license.name, map_data.license.url)}.</p>"
        )
    return f"<footer>{''.join(blocks)}</footer>" if blocks else ""


def _photo_html(item: ResolvedPhoto, page: Path) -> str:
    """Render one photo with its credit below and its caption and details beside it.

    Purpose:
        Show what the agent captured, credit the image, and flag a problem with it.

    Usage:
        Called by HtmlViewer.render for each photo.

    Args:
        item: Checked photo.
        page: Path of the HTML page, used for the image link.

    Returns:
        HTML section for the photo.

    Side effects:
        none
    """
    photo = item.photo
    if item.image_path is None:
        frame = '<div class="placeholder">No image</div>'
    else:
        url = escape(_image_url(item.image_path, page), quote=True)
        frame = f'<a href="{url}"><img src="{url}" alt="Photo in slot {_text(photo.slot)}"></a>'
        if item.credit is not None:
            frame += _credit_html(item.credit)
    warning = _WARNINGS.get(item.status)
    warning_html = f'<p class="warning">{escape(warning)}</p>' if warning else ""
    caption = _text(photo.caption) if photo.caption.strip() else "<em>(no caption)</em>"
    facing = None if photo.facing is None else f"{photo.facing}°"
    details = [
        ("Slot", photo.slot),
        ("Node", photo.node_id),
        ("Facing", facing),
        ("Step taken", photo.step_taken),
        ("Image", photo.image.path if photo.image else None),
        ("SHA-256", photo.image.sha256 if photo.image else None),
    ]
    rows = "".join(f"<dt>{label}</dt><dd>{_text(value)}</dd>" for label, value in details)
    return (
        f'<section class="photo status-{_text(item.status)}">'
        f'<div class="frame">{frame}</div>'
        f'<div class="details">{warning_html}<p class="caption">{caption}</p><dl>{rows}</dl></div>'
        "</section>"
    )


class HtmlViewer(AlbumViewer):
    """Writes a single HTML page with each original image beside its caption."""

    name = "html"
    suffix = ".html"

    def render(self, view: AlbumView, output: Path) -> Path:
        """Write the album as an HTML page.

        Purpose:
            Let a person review an episode's photos in a browser, with their credits.

        Usage:
            Reached through render_album with the name `html`.

        Args:
            view: Checked album.
            output: HTML file to write. Its parent directory must exist.

        Returns:
            The output path.

        Raises:
            OSError: If a bundled logo cannot be read or the file cannot be written.

        Side effects:
            Reads bundled logo files and writes or overwrites output. Raises OSError on a read or write failure.
        """
        record = view.record
        flagged = sum(1 for item in view.photos if item.status != "ok")
        summary = (
            f"<p>Locale: {_text(record.locale_id)} ({_text(record.locale_path)})<br>"
            f"End reason: {_text(record.end_reason)}<br>"
            f"Steps: {_text(record.steps)}<br>"
            f"Reward: {_text(record.reward)}</p>"
        )
        if flagged:
            summary += f'<p class="warning">{flagged} of {len(view.photos)} images need attention.</p>'
        summary += "".join(f'<p class="warning">{_text(w)}</p>' for w in view.credit_warnings)
        body = "\n".join(_photo_html(item, output) for item in view.photos) or "<p>No photos were submitted.</p>"
        title = f"Album {_text(record.episode_id)}"
        page = (
            '<!DOCTYPE html>\n<html lang="en">\n<head>\n<meta charset="utf-8">\n'
            '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
            f"<title>{title}</title>\n<style>{_STYLE}</style>\n</head>\n<body>\n"
            f"<h1>{title}</h1>\n{summary}\n{body}\n{_footer_html(view)}\n</body>\n</html>\n"
        )
        output.write_text(page, encoding="utf-8", errors="replace")
        return output

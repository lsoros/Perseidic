"""Build a locale pack's credits.json and DATA_ATTRIBUTION.md after a successful fetch."""

from __future__ import annotations

import re
import shutil
from html import escape
from pathlib import Path
from typing import Any

from perseidic.credits import (
    ATTRIBUTION_FILE,
    CREDITS_FILE,
    SOURCE_LOGOS,
    ImageCredit,
    ImageSource,
    License,
    MapCredit,
    PackCredits,
    write_credits,
)
from perseidic.locale_fetch.errors import FetchError
from perseidic.locale_fetch.io_pack import read_json
from perseidic.protocol import frame_format_for

ODBL = License(name="ODbL 1.0", url="https://opendatacommons.org/licenses/odbl/1-0/")
# Mapillary's current terms name no version. 4.0 is the version Mapillary announced in 2014.
CC_BY_SA = License(name="CC BY-SA 4.0", url="https://creativecommons.org/licenses/by-sa/4.0/")
OSM_COPYRIGHT_URL = "https://www.openstreetmap.org/copyright"

MAPILLARY = ImageSource(
    name="Mapillary",
    url="https://www.mapillary.com/",
    license=CC_BY_SA,
    image_url_template="https://www.mapillary.com/app/?pKey={id}",
    creator_url_template="https://www.mapillary.com/app/user/{creator}",
    logo="mapillary",
    notice=(
        "The Mapillary logo is a trademark of Mapillary. Neither Mapillary nor the photographers endorse this project. "
        "Do not re-identify or unblur imagery."
    ),
)

# Underscores inside a word, as in n00_0.jpg, are literal in Markdown already.
_MARKDOWN_SPECIAL = re.compile(r"([\\`*\[\]<>|~&]|(?<![A-Za-z0-9])_|_(?![A-Za-z0-9]))")


def creator_username(creator: Any) -> str:
    """Read the photographer username from a Mapillary graph creator object.

    Purpose:
        Turn the documented image `creator` field into the credit name used by stills and attribution.

    Usage:
        Call after a graph image response, and again while writing per-image credits. Do not substitute a user id or `unknown`.

    Args:
        creator: Graph `creator` value, documented as `{username, id}`.

    Returns:
        Non-empty photographer username.

    Raises:
        FetchError: If `creator` is missing or has no username.

    Side effects:
        Raises FetchError when the username is missing. The message does not include an image id, URL, or token.
    """
    if isinstance(creator, dict):
        username = creator.get("username")
        if isinstance(username, str) and username.strip():
            return username.strip()
    raise FetchError("Mapillary image metadata did not include creator.username.")


def _field(mapping: dict[str, Any], key: str) -> str:
    """Read an optional text field from authoring data.

    Purpose:
        Treat missing, null, and non-text values alike.

    Usage:
        Call on authoring data, a still slot, or a slot's credit object.

    Args:
        mapping: Object to read from.
        key: Field name.

    Returns:
        Stripped text, or an empty string when the field is absent or not text.

    Side effects:
        none
    """
    value = mapping.get(key)
    return value.strip() if isinstance(value, str) else ""


def _mapillary_changes(paths: list[str]) -> str:
    """Describe how fetched stills differ from their originals.

    Purpose:
        State the modification that CC BY-SA asks redistributors to indicate.

    Usage:
        Call with the paths of the Mapillary stills in one pack.

    Args:
        paths: Pack-relative still paths.

    Returns:
        Short phrase that fits after a comma in a credit line.

    Side effects:
        none
    """
    # Packs fetched before the size cap existed hold full-size PNG conversions.
    if paths and all(frame_format_for(path) == "png" for path in paths):
        return "converted to PNG"
    return "resized and re-encoded as JPEG"


def _add_curated(credits: PackCredits, slot_key: str, path: str, slot: dict[str, Any]) -> None:
    """Add the credit that an author supplied for a curated still.

    Purpose:
        Credit hand-picked images from the `credit` object on their authoring slot.

    Usage:
        Call for each slot marked curated. Any Mapillary metadata left on the slot describes the replaced image and is ignored.

    Args:
        credits: Credits being built.
        slot_key: Authoring slot key, used in error messages.
        path: Pack-relative still path.
        slot: Authoring slot. `credit.creator` and `credit.license` are required. `credit.license_url`, `credit.url`, and `credit.changes` are optional.

    Returns:
        none

    Raises:
        FetchError: If a required credit field is missing or a link is not an http(s) URL.

    Side effects:
        Adds the image to credits, reusing a curated source with the same license and changes. Raises FetchError for an incomplete credit.
    """
    given = slot.get("credit")
    given = given if isinstance(given, dict) else {}
    creator, license_name = _field(given, "creator"), _field(given, "license")
    if not creator or not license_name:
        raise FetchError(f"Curated still {slot_key} needs credit.creator and credit.license in authoring.json.")
    try:
        source = ImageSource(
            name="Curated images",
            license=License(name=license_name, url=_field(given, "license_url")),
            changes=_field(given, "changes"),
        )
        key = next((k for k, s in credits.sources.items() if s == source), f"curated-{len(credits.sources) + 1}")
        credits.images[path] = ImageCredit(source=key, creator=creator, url=_field(given, "url"))
    except ValueError as exc:
        raise FetchError(f"Curated still {slot_key} has an invalid credit: {exc}") from exc
    credits.sources[key] = source


def build_credits(authoring: dict[str, Any]) -> PackCredits:
    """Derive a pack's public credits from its authoring data.

    Purpose:
        Select the facts attribution needs and leave coordinates, distances, and user ids behind.

    Usage:
        Call when writing attribution and when validating it. The result depends only on `authoring`.

    Args:
        authoring: Parsed authoring.json.

    Returns:
        PackCredits with the OpenStreetMap credit and one entry per still path.

    Raises:
        FetchError: If `stills` is not an object, or a slot is malformed, lacks a still path, image id, or creator, or has an incomplete curated credit.

    Side effects:
        Raises FetchError when `stills` is malformed or a slot cannot be credited.
    """
    credits = PackCredits(
        map_data=MapCredit(
            attribution="© OpenStreetMap contributors",
            url=OSM_COPYRIGHT_URL,
            license=ODBL,
            extract_date=_field(authoring, "osm_extract_date"),
            graph_mode=_field(authoring, "graph_mode"),
        )
    )
    slots = authoring.get("stills") or {}
    if not isinstance(slots, dict):
        raise FetchError("authoring.json stills must be an object.")
    fetched: dict[str, ImageCredit] = {}
    for slot_key in sorted(slots):
        slot = slots[slot_key]
        path = _field(slot, "still_path") if isinstance(slot, dict) else ""
        if not path:
            raise FetchError(f"Still slot {slot_key} has no still_path in authoring.json.")
        if slot.get("curated"):
            _add_curated(credits, slot_key, path, slot)
            continue
        image_id = str(slot.get("image_id") or "").strip()
        if not image_id:
            raise FetchError(f"Still slot {slot_key} has no image_id in authoring.json.")
        metadata = slot.get("metadata")
        creator = creator_username(metadata.get("creator") if isinstance(metadata, dict) else None)
        fetched[path] = ImageCredit(source="mapillary", creator=creator, id=image_id)
    if fetched:
        source = MAPILLARY.model_copy(update={"changes": _mapillary_changes(list(fetched))})
        credits.sources = {"mapillary": source, **credits.sources}
        credits.images.update(fetched)
    credits.images = dict(sorted(credits.images.items()))
    return credits


def _md(text: str) -> str:
    """Escape text for use in Markdown.

    Purpose:
        Keep usernames and author-supplied credits from being read as markup.

    Usage:
        Call on every recorded value placed in the Markdown text of DATA_ATTRIBUTION.md.

    Args:
        text: Plain text.

    Returns:
        Single-line text with Markdown punctuation escaped.

    Side effects:
        none
    """
    return _MARKDOWN_SPECIAL.sub(r"\\\1", " ".join(text.split()))


def _target(url: str) -> str:
    """Encode characters that would end a Markdown link target early.

    Purpose:
        Keep author-supplied URLs inside their link.

    Usage:
        Called by _link for each URL.

    Args:
        url: http(s) URL without whitespace.

    Returns:
        URL with parentheses and angle brackets percent-encoded.

    Side effects:
        none
    """
    return url.replace("(", "%28").replace(")", "%29").replace("<", "%3C").replace(">", "%3E")


def _link(text: str, url: str) -> str:
    """Render Markdown text as a link when a URL is known.

    Purpose:
        Let optional links fall back to plain text.

    Usage:
        Call for names, files, and licenses in DATA_ATTRIBUTION.md.

    Args:
        text: Plain link text.
        url: Link target, or empty.

    Returns:
        Markdown link, or escaped text when url is empty.

    Side effects:
        none
    """
    if not url:
        return _md(text)
    return f"[{_md(text)}]({_target(url)})"


def _source_lines(credits: PackCredits, key: str) -> list[str]:
    """Render the Markdown section for one image source.

    Purpose:
        State shared terms once and list each creator's files beneath them.

    Usage:
        Called by render_attribution for each source.

    Args:
        credits: Credits of the pack.
        key: Key of the source in credits.sources.

    Returns:
        Markdown lines. Each file name links to its original when that link is known.

    Side effects:
        none
    """
    source = credits.sources[key]
    terms = _link(source.license.name, source.license.url)
    lines = [f"## {_md(source.name)}", ""]
    if source.logo:
        # HTML, because Markdown images cannot be given a display size.
        logo = f'<img src="{SOURCE_LOGOS[source.logo].name}" alt="{escape(source.name)} logo" height="48">'
        lines += [f'<a href="{escape(source.url)}">{logo}</a>' if source.url else logo, ""]
    origin = f" from {_link(source.name, source.url)}" if source.url else ""
    statement = f"These images{origin} are by the creators listed below and are licensed under {terms}."
    if source.changes:
        statement += f" Changes: {_md(source.changes)}."
    lines += [statement, ""]
    if source.notice:
        lines += [_md(source.notice), ""]
    by_creator: dict[str, list[str]] = {}
    creator_urls: dict[str, str] = {}
    linked = False
    for path, credit in credits.images.items():
        resolved = credits.resolve(path)
        if credit.source != key or resolved is None:
            continue
        linked = linked or bool(resolved.image_url)
        creator_urls[credit.creator] = resolved.creator_url
        by_creator.setdefault(credit.creator, []).append(_link(path, resolved.image_url))
    if linked:
        lines += ["Each linked file name opens the original image.", ""]
    for creator in sorted(by_creator, key=lambda name: (name.casefold(), name)):
        lines.append(f"- **{_link(creator, creator_urls[creator])}**: {', '.join(by_creator[creator])}")
    lines.append("")
    return lines


def render_attribution(credits: PackCredits) -> str:
    """Render a pack's credits as the text of DATA_ATTRIBUTION.md.

    Purpose:
        Give people a readable form of credits.json that travels with the pack.

    Usage:
        Call when writing attribution and when validating it. The result depends only on `credits`.

    Args:
        credits: Credits of the pack.

    Returns:
        Markdown text ending in a newline.

    Side effects:
        none
    """
    lines = [
        "# Locale data attribution",
        "",
        "The licenses below cover this pack's data. The MIT license in the repository's `LICENSE` file covers only the code.",
        f"Keep these credits with the data when you share it. [`{CREDITS_FILE}`]({CREDITS_FILE}) holds the same credits in machine-readable form.",
        "",
    ]
    map_data = credits.map_data
    if map_data is not None:
        lines += [
            "## Map data",
            "",
            f"`graph.json` contains information derived from {_link(map_data.attribution, map_data.url)}, "
            f"which is made available here under the {_link(map_data.license.name, map_data.license.url)} license.",
        ]
        if map_data.extract_date:
            lines.append(f"Source data extract date: {_md(map_data.extract_date)}.")
        if map_data.graph_mode:
            lines.append(f"Graph mode used while authoring this pack: {_md(map_data.graph_mode)}.")
        lines.append("")
    for key in credits.sources:
        lines += _source_lines(credits, key)
    if not credits.images:
        lines += ["## Images", "", "No images recorded yet.", ""]
    lines += [
        "## Opaque ids",
        "",
        "Node ids in `graph.json` are opaque (`n00`, …) so agents are not handed street names via pose ids.",
    ]
    return "\n".join(lines) + "\n"


def write_attribution(locale_dir: Path) -> Path:
    """Rewrite a pack's credits files from its authoring data.

    Purpose:
        Record the OpenStreetMap and image credits that must accompany a shared pack.

    Usage:
        Call after stills exist. It needs no network, so it can be rerun on an existing pack that kept authoring.json.

    Args:
        locale_dir: Pack directory with authoring.json.

    Returns:
        Path of the written DATA_ATTRIBUTION.md.

    Raises:
        FetchError: If authoring.json is missing, is not a JSON object, or has a slot that cannot be credited.
        json.JSONDecodeError: If authoring.json is not valid JSON.
        OSError: If a file cannot be read or written.

    Side effects:
        Reads authoring.json. Writes credits.json, DATA_ATTRIBUTION.md, and a copy of each source logo into locale_dir. Raises FetchError, JSONDecodeError, or OSError on failure.
    """
    credits = build_credits(read_json(locale_dir / "authoring.json"))
    text = render_attribution(credits)
    write_credits(credits, locale_dir)
    for source in credits.sources.values():
        if source.logo:
            logo = SOURCE_LOGOS[source.logo]
            shutil.copyfile(logo, locale_dir / logo.name)
    path = locale_dir / ATTRIBUTION_FILE
    path.write_text(text, encoding="utf-8")
    return path

"""Attribution records for the map data and images in a locale pack.

The fetch attribution stage writes `credits.json` into each pack and generates
DATA_ATTRIBUTION.md from it. Viewers read the same file. Terms shared by many
images are stored once per source. Play never reads this file, so credits stay
out of agent observations.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Annotated, Optional
from urllib.parse import quote, urlsplit

from pydantic import AfterValidator, BaseModel, Field, field_validator, model_validator

CREDITS_SCHEMA_VERSION = 1  # bump when a change would break readers of older credits files
CREDITS_FILE = "credits.json"
ATTRIBUTION_FILE = "DATA_ATTRIBUTION.md"

# Logos that a source may name. Files are bundled so a credits file cannot point at arbitrary paths.
SOURCE_LOGOS = {"mapillary": Path(__file__).resolve().parent / "assets" / "mapillary_logo.png"}


def _web_url(value: str) -> str:
    """Accept an empty string or an absolute http(s) URL.

    Purpose:
        Keep script and file links in a credits file from reaching rendered pages.

    Usage:
        Pydantic calls this for every WebUrl field.

    Args:
        value: URL to check. Empty means no link.

    Returns:
        The same value.

    Raises:
        ValueError: If value is set and is not an absolute http or https URL, or contains whitespace.

    Side effects:
        Raises ValueError for a rejected URL.
    """
    if not value:
        return value
    parts = urlsplit(value)
    if parts.scheme not in ("http", "https") or not parts.netloc or any(c.isspace() for c in value):
        raise ValueError(f"Credit links must be http or https URLs, got {value!r}")
    return value


WebUrl = Annotated[str, AfterValidator(_web_url)]


def _fill(template: str, key: str, value: str) -> str:
    """Insert one percent-encoded value into a URL template.

    Purpose:
        Build per-image links from a pattern stored once per source.

    Usage:
        Call with the placeholder name the template uses.

    Args:
        template: URL containing `{key}`, or empty.
        key: Placeholder name without braces.
        value: Text to insert.

    Returns:
        Completed URL, or an empty string when template or value is empty.

    Side effects:
        none
    """
    if not template or not value:
        return ""
    return template.replace("{" + key + "}", quote(value, safe=""))


class License(BaseModel):
    """License that covers a pack's map data or a group of images."""

    name: str = Field(min_length=1)  # short display name, such as "CC BY-SA 4.0"
    url: WebUrl = ""


class MapCredit(BaseModel):
    """Credit for the data a pack's graph.json was derived from."""

    attribution: str = Field(min_length=1)  # notice to display, such as "© OpenStreetMap contributors"
    url: WebUrl = ""
    license: License
    extract_date: str = ""  # ISO date the source data was downloaded
    graph_mode: str = ""  # graph builder that produced graph.json


class ImageSource(BaseModel):
    """Terms shared by every image from one provider under one license."""

    name: str = Field(min_length=1)
    url: WebUrl = ""  # provider home page
    license: License
    image_url_template: WebUrl = ""  # `{id}` is replaced by ImageCredit.id
    creator_url_template: WebUrl = ""  # `{creator}` is replaced by ImageCredit.creator
    changes: str = ""  # how the stored files differ from the originals
    logo: str = ""  # key in SOURCE_LOGOS
    notice: str = ""  # extra terms or requests shown once per source

    @field_validator("logo")
    @classmethod
    def known_logo(cls, value: str) -> str:
        """Reject a logo key that has no bundled file.

        Purpose:
            Surface a misspelled or unsupported logo when the file is loaded.

        Usage:
            Pydantic calls this while validating an ImageSource.

        Args:
            value: Logo key, or empty for no logo.

        Returns:
            The same value.

        Raises:
            ValueError: If value is set and not in SOURCE_LOGOS.

        Side effects:
            Raises ValueError for an unknown key.
        """
        if value and value not in SOURCE_LOGOS:
            raise ValueError(f"Unknown logo {value!r}")
        return value


class ImageCredit(BaseModel):
    """Credit for one image file in a pack."""

    source: str  # key in PackCredits.sources
    creator: str = Field(min_length=1)
    id: str = ""  # the provider's identifier for the original image
    url: WebUrl = ""  # link to the original; overrides the source's image_url_template


class ResolvedCredit(BaseModel):
    """Everything needed to credit one image, with links filled in."""

    creator: str
    creator_url: str
    source: str  # key in PackCredits.sources
    image_url: str
    license: License
    changes: str


class PackCredits(BaseModel):
    """Contents of a pack's credits.json."""

    schema_version: int = CREDITS_SCHEMA_VERSION
    map_data: Optional[MapCredit] = None
    sources: dict[str, ImageSource] = Field(default_factory=dict)
    images: dict[str, ImageCredit] = Field(default_factory=dict)  # keyed by pack-relative path with forward slashes

    @model_validator(mode="after")
    def known_sources(self) -> PackCredits:
        """Reject an image that names an undefined source.

        Purpose:
            Guarantee that every image credit has terms to resolve.

        Usage:
            Pydantic calls this after validating the fields.

        Args:
            none

        Returns:
            The same PackCredits.

        Raises:
            ValueError: If an image's source is not in sources.

        Side effects:
            Raises ValueError for an undefined source.
        """
        for path, credit in self.images.items():
            if credit.source not in self.sources:
                raise ValueError(f"Image {path} names unknown source {credit.source!r}")
        return self

    def resolve(self, path: str) -> Optional[ResolvedCredit]:
        """Combine one image's credit with its source's terms.

        Purpose:
            Give viewers and writers a complete credit without repeating the lookup rules.

        Usage:
            Call with a path relative to the pack directory.

        Args:
            path: Pack-relative image path with forward slashes.

        Returns:
            ResolvedCredit, or None when the image has no credit. Links that are unknown are empty strings.

        Side effects:
            none
        """
        credit = self.images.get(path)
        if credit is None:
            return None
        source = self.sources[credit.source]
        return ResolvedCredit(
            creator=credit.creator,
            creator_url=_fill(source.creator_url_template, "creator", credit.creator),
            source=credit.source,
            image_url=credit.url or _fill(source.image_url_template, "id", credit.id),
            license=source.license,
            changes=source.changes,
        )


def write_credits(credits: PackCredits, locale_dir: Path) -> Path:
    """Write a pack's credits.json with one image per line.

    Purpose:
        Store credits compactly while keeping them readable and easy to diff.

    Usage:
        Call from the attribution stage.

    Args:
        credits: Credits to save.
        locale_dir: Existing pack directory.

    Returns:
        Path of the written file.

    Raises:
        OSError: If the file cannot be written.

    Side effects:
        Writes or overwrites credits.json in locale_dir. Raises OSError on a write failure.
    """
    data = credits.model_dump(exclude_defaults=True)
    images = data.pop("images", {})
    data.pop("schema_version", None)
    head = json.dumps({"schema_version": credits.schema_version, **data}, indent=2, ensure_ascii=False)
    rows = ",\n".join(
        f"    {json.dumps(path, ensure_ascii=False)}: {json.dumps(row, ensure_ascii=False)}"
        for path, row in images.items()
    )
    body = f"{{\n{rows}\n  }}" if rows else "{}"
    # Reopen the outer object so the image rows can follow on single lines.
    text = head[:-2] + f',\n  "images": {body}\n}}\n'
    path = locale_dir / CREDITS_FILE
    path.write_text(text, encoding="utf-8")
    return path


def read_credits(locale_dir: Path) -> Optional[PackCredits]:
    """Load a pack's credits.json when it has one.

    Purpose:
        Give every reader the same parsed credits.

    Usage:
        Call before presenting a pack's images to people.

    Args:
        locale_dir: Pack directory.

    Returns:
        PackCredits, or None when the pack has no credits.json.

    Raises:
        OSError: If the file exists and cannot be read.
        ValueError: If the file is not valid JSON, does not match the schema, or has an unsupported schema_version.

    Side effects:
        Reads credits.json. Raises OSError or ValueError when it cannot be loaded.
    """
    path = locale_dir / CREDITS_FILE
    if not path.is_file():
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    # Checked before parsing so that a newer layout reports its version.
    if isinstance(data, dict) and data.get("schema_version", CREDITS_SCHEMA_VERSION) != CREDITS_SCHEMA_VERSION:
        raise ValueError(f"Unsupported credits schema_version {data['schema_version']} in {path}")
    return PackCredits.model_validate(data)

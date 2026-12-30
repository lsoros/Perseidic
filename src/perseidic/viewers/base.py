"""Viewer interface, viewer registry, image checks, and credit lookup shared by every album viewer.

A new viewer subclasses AlbumViewer and registers itself. Image resolution,
checksum checks, and credit lookup happen here, so each viewer only decides how
to present them.
"""

from __future__ import annotations

import hashlib
import os
from abc import ABC, abstractmethod
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import ClassVar, Literal, Optional

from perseidic.album import ALBUM_SUFFIX, AlbumPhoto, AlbumRecord, ImagePointer, read_album
from perseidic.credits import ATTRIBUTION_FILE, CREDITS_FILE, PackCredits, ResolvedCredit, read_credits

ImageStatus = Literal["ok", "changed", "missing", "unverified"]


@dataclass(frozen=True)
class ResolvedPhoto:
    """An album photo together with the current state of its image on disk and that image's credit."""

    photo: AlbumPhoto
    image_path: Optional[Path]  # absolute path of the original image; None when it is missing
    status: ImageStatus  # unverified means the file exists but the album has no checksum
    credit: Optional[ResolvedCredit] = None  # None when the image is missing or has no recorded credit


@dataclass(frozen=True)
class AlbumView:
    """Everything a viewer needs to present one album."""

    record: AlbumRecord
    photos: list[ResolvedPhoto]
    source: Path  # album JSON file this view was loaded from
    credits: Optional[PackCredits] = None  # credits of the album's locale pack, when it has them
    credit_warnings: list[str] = field(default_factory=list)  # reasons shown images lack credits


class AlbumViewer(ABC):
    """Interface for presenting an album in one output format."""

    name: ClassVar[str]  # value accepted by --viewer
    suffix: ClassVar[str]  # extension for the default output path, including the dot

    @abstractmethod
    def render(self, view: AlbumView, output: Path) -> Path:
        """Present the album in this viewer's format.

        Purpose:
            Turn a checked album into something a person can read.

        Usage:
            Called by render_album after images are checked. Implementations should flag every photo whose status is not ok and show the credits in view.

        Args:
            view: Album and resolved photos.
            output: Destination path. Its parent directory exists.

        Returns:
            Path of the main file written.

        Side effects:
            Implementation-specific writes at or around output.
        """


_VIEWERS: dict[str, AlbumViewer] = {}


def register_viewer(viewer: AlbumViewer) -> None:
    """Make a viewer available by name.

    Purpose:
        Add an output format without changing the command line or the environment.

    Usage:
        Call at import time from perseidic.viewers or from plugin code.

    Args:
        viewer: Viewer instance with a unique name.

    Returns:
        none

    Raises:
        ValueError: If the name is already registered.

    Side effects:
        Adds the viewer to the shared registry. Raises ValueError on a duplicate name.
    """
    if viewer.name in _VIEWERS:
        raise ValueError(f"Album viewer {viewer.name!r} is already registered")
    _VIEWERS[viewer.name] = viewer


def viewer_names() -> list[str]:
    """List registered viewer names.

    Purpose:
        Offer the available formats on the command line.

    Usage:
        Call after importing perseidic.viewers, which registers the built-in viewers.

    Args:
        none

    Returns:
        Sorted viewer names.

    Side effects:
        none
    """
    return sorted(_VIEWERS)


def resolve_photo(photo: AlbumPhoto, repo_root: Path) -> ResolvedPhoto:
    """Find a photo's original image and compare its checksum.

    Purpose:
        Detect images that were removed, became unreadable, or were replaced after the episode.

    Usage:
        Called by load_view for each photo.

    Args:
        photo: Photo from an album record.
        repo_root: Root that relative image paths start from.

    Returns:
        ResolvedPhoto with status ok, changed, missing, or unverified.

    Side effects:
        Reads the image file when it exists.
    """
    pointer: Optional[ImagePointer] = photo.image
    if pointer is None or not pointer.path:
        return ResolvedPhoto(photo, None, "missing")
    path = (repo_root / pointer.path).absolute()
    try:
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return ResolvedPhoto(photo, None, "missing")
    if not pointer.sha256:
        return ResolvedPhoto(photo, path, "unverified")
    return ResolvedPhoto(photo, path, "ok" if digest == pointer.sha256.lower() else "changed")


def _with_credits(view: AlbumView, repo_root: Path) -> AlbumView:
    """Attach the locale pack's credits to a view.

    Purpose:
        Let every viewer credit the images it shows.

    Usage:
        Called by load_view after images are checked.

    Args:
        view: View with resolved photos and no credits.
        repo_root: Root that relative paths start from.

    Returns:
        View carrying the pack credits, a credit on each available image that has one, and warnings for available images left uncredited. Without credits.json, one warning is given only when an image is available and the pack has a DATA_ATTRIBUTION.md that does not mention placeholders. An album with no locale path is returned unchanged.

    Raises:
        OSError: If credits.json or DATA_ATTRIBUTION.md cannot be read.
        ValueError: If credits.json is invalid or has an unsupported version.

    Side effects:
        Reads credits.json, or DATA_ATTRIBUTION.md when credits.json is absent. Raises OSError or ValueError on failure.
    """
    if not view.record.locale_path:
        return view
    pack = Path(os.path.abspath(repo_root / view.record.locale_path))
    shown = [item for item in view.photos if item.image_path is not None]
    credits = read_credits(pack)
    if credits is None:
        legacy = pack / ATTRIBUTION_FILE
        # Older fetched packs describe their credits only in prose.
        if shown and legacy.is_file() and "placeholder" not in legacy.read_text(encoding="utf-8", errors="replace").lower():
            warning = f"This locale pack has no {CREDITS_FILE}. See {ATTRIBUTION_FILE} in {view.record.locale_path} for image credits."
            return replace(view, credit_warnings=[warning])
        return view
    photos, warnings = [], []
    for item in view.photos:
        if item.image_path is None:
            photos.append(item)
            continue
        image = Path(os.path.abspath(item.image_path))
        credit = credits.resolve(image.relative_to(pack).as_posix()) if image.is_relative_to(pack) else None
        if credit is None:
            warnings.append(f"No credit is recorded for the image in slot {item.photo.slot}.")
        photos.append(replace(item, credit=credit))
    return replace(view, photos=photos, credits=credits, credit_warnings=warnings)


def load_view(source: Path, repo_root: Path) -> AlbumView:
    """Read an album file, check each of its images, and attach their credits.

    Purpose:
        Prepare the shared input for any viewer.

    Usage:
        Call once per album before render_album.

    Args:
        source: Album JSON file.
        repo_root: Root that relative image and locale paths start from.

    Returns:
        AlbumView with photos in album order and the locale pack's credits when available.

    Raises:
        OSError: If the album file or the pack's credits cannot be read.
        ValueError: If the album file or credits.json is invalid or has an unsupported version.

    Side effects:
        Reads the album file, its images, and the pack's credits. Raises OSError or ValueError for an unreadable or invalid album or credits file.
    """
    record = read_album(source)
    view = AlbumView(record, [resolve_photo(p, repo_root) for p in record.photos], source)
    return _with_credits(view, repo_root)


def render_album(view: AlbumView, viewer_name: str, output: Optional[Path] = None) -> Path:
    """Render a view with the named viewer.

    Purpose:
        Give callers one entry point for every output format.

    Usage:
        Call with a name from viewer_names().

    Args:
        view: Checked album from load_view.
        viewer_name: Registered viewer name.
        output: Destination path. None writes beside the album file with the viewer's suffix.

    Returns:
        Path written by the viewer.

    Raises:
        ValueError: If viewer_name is not registered, or output is the album file itself.
        OSError: If the output cannot be written.

    Side effects:
        Creates the output directory and lets the viewer write. Raises ValueError or OSError on failure.
    """
    viewer = _VIEWERS.get(viewer_name)
    if viewer is None:
        raise ValueError(f"Unknown album viewer {viewer_name!r}. Available: {', '.join(viewer_names())}")
    if output is None:
        name = view.source.name
        stem = name[: -len(ALBUM_SUFFIX)] if name.endswith(ALBUM_SUFFIX) else view.source.stem
        output = view.source.with_name(f"{stem}{viewer.suffix}")
    if output.resolve() == view.source.resolve():
        raise ValueError("Output path must differ from the album file")
    output.parent.mkdir(parents=True, exist_ok=True)
    return viewer.render(view, output)

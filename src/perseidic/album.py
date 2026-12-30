"""Image pointers and the per-episode album record for human review.

The environment builds these from raw sim results on either backend. Viewers in
`perseidic.viewers` read the exported JSON. Nothing here reaches the agent observation.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
from pathlib import Path
from typing import Literal, Optional

from pydantic import BaseModel, Field

from perseidic.protocol import AlbumSlotRaw, RawSimResult

ALBUM_SCHEMA_VERSION = 1  # bump when a change would break readers of older album files
ALBUM_SUFFIX = ".album.json"

EndReason = Literal["submitted", "auto_submit"]


class ImagePointer(BaseModel):
    """Reference to one locale-pack image, with the checksum of the bytes served during play."""

    path: str  # relative to the repo root with forward slashes, or absolute when outside the repo
    sha256: Optional[str] = None  # lowercase hex SHA-256 of the file bytes; None when unknown


class AlbumPhoto(BaseModel):
    """One photo left in the album when the episode ended."""

    slot: int  # album index, 0 through 4
    caption: str = ""
    node_id: Optional[str] = None
    facing: Optional[int] = None  # degrees clockwise from north
    step_taken: Optional[int] = None  # 1-based step number, matching the JSONL log
    image: Optional[ImagePointer] = None


class AlbumRecord(BaseModel):
    """Summary of one finished episode and its submitted photos."""

    schema_version: int = ALBUM_SCHEMA_VERSION
    episode_id: str
    locale_id: str = ""
    locale_path: str = ""  # same path convention as ImagePointer.path
    end_reason: EndReason
    steps: int
    reward: float  # sum of step rewards over the whole episode
    photos: list[AlbumPhoto] = Field(default_factory=list)


def portable_path(repo_root: Path, path: str | Path) -> str:
    """Express a path relative to the repo root when possible.

    Purpose:
        Keep exported paths valid when the repo moves or was recorded inside Docker.

    Usage:
        Call when writing a path into an image pointer or album record.

    Args:
        repo_root: Repository root that relative paths start from.
        path: Absolute path, or a path relative to repo_root.

    Returns:
        Forward-slash path relative to repo_root, or the absolute path when it lies outside repo_root.

    Side effects:
        none
    """
    root = Path(os.path.abspath(repo_root))
    full = Path(os.path.abspath(root / path))
    try:
        return full.relative_to(root).as_posix()
    except ValueError:
        return full.as_posix()


class EpisodeRecorder:
    """Tracks image pointers, captured photos, and total reward for one episode on either backend."""

    def __init__(self, repo_root: Path, episode_id: str, locale_id: str, locale_path: str) -> None:
        """Start an empty recorder for one episode.

        Purpose:
            Hold the review-side facts that the environment gathers while an episode runs.

        Usage:
            Construct once per reset.

        Args:
            repo_root: Repository root used to resolve and shorten paths.
            episode_id: Identifier of this episode.
            locale_id: Locale id from the episode config.
            locale_path: Locale pack directory from the episode config.

        Returns:
            none

        Side effects:
            none
        """
        self.repo_root = repo_root
        self.episode_id = episode_id
        self.locale_id = locale_id
        self.locale_path = locale_path
        self.total_reward = 0.0
        self._captured: dict[int, tuple[AlbumSlotRaw, Optional[ImagePointer]]] = {}

    def image_pointer(self, ref: Optional[str], frame_base64: str = "") -> Optional[ImagePointer]:
        """Build a checksummed pointer to a still in this episode's pack.

        Purpose:
            Identify an image in logs and albums without storing its bytes.

        Usage:
            Call with the frame the sim served, so the checksum matches what the agent was shown.

        Args:
            ref: Still path relative to the locale pack, or None.
            frame_base64: Base64 bytes served for that still. Empty means read the file from disk.

        Returns:
            ImagePointer, or None when ref is empty. sha256 is None when no frame was given and the file cannot be read.

        Raises:
            binascii.Error: If frame_base64 is not valid base64.

        Side effects:
            Reads the still file when no frame was given. Raises binascii.Error on invalid base64.
        """
        if not ref:
            return None
        path = Path(self.locale_path) / ref
        digest: Optional[str] = None
        if frame_base64:
            digest = hashlib.sha256(base64.b64decode(frame_base64)).hexdigest()
        else:
            try:
                digest = hashlib.sha256((self.repo_root / path).read_bytes()).hexdigest()
            except OSError:
                digest = None
        return ImagePointer(path=portable_path(self.repo_root, path), sha256=digest)

    def record_step(self, raw: RawSimResult, reward: float, pointer: Optional[ImagePointer]) -> None:
        """Add one step's reward and remember the pointer for each newly captured photo.

        Purpose:
            Fix each photo's checksum at the moment it was taken.

        Usage:
            Call once per step until the episode ends.

        Args:
            raw: Sim result after the step.
            reward: Reward for this step.
            pointer: Pointer to the frame in raw.

        Returns:
            none

        Side effects:
            Updates total_reward and the remembered photos. May read a still file when a new photo is not the current frame.
        """
        self.total_reward += reward
        captured: dict[int, tuple[AlbumSlotRaw, Optional[ImagePointer]]] = {}
        for i, slot in enumerate(raw.album_slots):
            if slot is None:
                continue
            previous = self._captured.get(i)
            if previous is not None and previous[0] == slot:
                captured[i] = previous
            elif pointer is not None and slot.image_ref == raw.frame_ref:
                captured[i] = (slot, pointer)
            else:
                captured[i] = (slot, self.image_pointer(slot.image_ref))
        self._captured = captured

    def finish(self, action_name: str, steps: int) -> AlbumRecord:
        """Build the album record for the finished episode.

        Purpose:
            Collect the surviving photos and the episode outcome in one reviewable record.

        Usage:
            Call after recording the step that ended the episode.

        Args:
            action_name: Action on the ending step. submit means the agent submitted; anything else means the budget ran out.
            steps: Number of steps in the episode.

        Returns:
            AlbumRecord with photos in slot order.

        Side effects:
            none
        """
        photos = [
            AlbumPhoto(
                slot=i,
                caption=slot.caption,
                node_id=slot.node_id,
                facing=slot.facing,
                step_taken=slot.step_taken,
                image=pointer,
            )
            for i, (slot, pointer) in sorted(self._captured.items())
        ]
        return AlbumRecord(
            episode_id=self.episode_id,
            locale_id=self.locale_id,
            locale_path=portable_path(self.repo_root, self.locale_path),
            end_reason="submitted" if action_name == "submit" else "auto_submit",
            steps=steps,
            reward=self.total_reward,
            photos=photos,
        )


def write_album(record: AlbumRecord, out_dir: Path, stem: str) -> Path:
    """Write one album record as JSON.

    Purpose:
        Save the episode's album for later viewing. No images are copied.

    Usage:
        Call once when an episode ends and album export is on.

    Args:
        record: Album to save.
        out_dir: Output directory, created when missing.
        stem: File name without the .album.json suffix.

    Returns:
        Path of the written file.

    Raises:
        OSError: If the directory or file cannot be written.

    Side effects:
        Creates out_dir and writes or overwrites the album file. Raises OSError on a write failure.
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{stem}{ALBUM_SUFFIX}"
    path.write_text(json.dumps(record.model_dump(), indent=2) + "\n", encoding="utf-8")
    return path


def read_album(path: Path) -> AlbumRecord:
    """Load an exported album record.

    Purpose:
        Give every viewer the same parsed album.

    Usage:
        Call before rendering an album with a viewer.

    Args:
        path: Album JSON file.

    Returns:
        Parsed AlbumRecord.

    Raises:
        OSError: If the file cannot be read.
        ValueError: If the file is not valid JSON, does not match the schema, or has an unsupported schema_version.

    Side effects:
        Reads the file. Raises OSError or ValueError when it cannot be loaded.
    """
    record = AlbumRecord.model_validate_json(path.read_text(encoding="utf-8"))
    if record.schema_version != ALBUM_SCHEMA_VERSION:
        raise ValueError(f"Unsupported album schema_version {record.schema_version} in {path}")
    return record

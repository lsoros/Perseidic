"""Versioned JSON protocol between Python facade and Godot (or in-process twin).

Godot RPC and the in-process sim both speak these models.
"""

from __future__ import annotations

from pathlib import PurePosixPath
from typing import Any, Optional

from pydantic import BaseModel, Field, model_validator

PROTOCOL_VERSION = 1  # JSON RPC protocol_version sent on every request and response
FRAME_FORMATS = {".jpg": "jpeg", ".jpeg": "jpeg", ".png": "png"}  # still file suffix to frame_format value


def frame_format_for(ref: Optional[str]) -> str:
    """Name the image format of a still from its file suffix.

    Purpose:
        Let both sim backends and pack validation agree on which still formats exist.

    Usage:
        Call with a pack-relative still path. The file contents are not inspected.

    Args:
        ref: Still path, or None.

    Returns:
        "jpeg" or "png", or an empty string when ref is missing or has another suffix.

    Side effects:
        none
    """
    if not ref:
        return ""
    return FRAME_FORMATS.get(PurePosixPath(ref).suffix.lower(), "")


class SimAction(BaseModel):
    """One sim action: verb, optional photo caption, optional album slot."""

    name: str
    caption: str = ""
    slot: Optional[int] = None  # album index, 0 through 4, for delete_photo


class AlbumSlotRaw(BaseModel):
    """Album slot as the sim stores it: caption, still path or fallback label, and the pose and step of capture."""

    caption: str = ""
    image_ref: Optional[str] = None
    node_id: Optional[str] = None
    facing: Optional[int] = None  # degrees clockwise from north when the photo was taken
    step_taken: Optional[int] = None  # 1-based count of step calls in this episode


class RawSimResult(BaseModel):
    """Full-fidelity sim result. Logs keep it, minus the frame bytes by default, and the agent sees a filtered view."""

    budget_remaining: int
    album_capacity: int = 5  # album slots, indexed 0 through 4
    album_slots: list[Optional[AlbumSlotRaw]] = Field(default_factory=list)
    pose_node_id: str = ""
    pose_facing: int = 0  # degrees clockwise from north
    frame_base64: str = ""  # encoded still bytes, unchanged from the pack file
    frame_format: str = ""  # "jpeg" or "png"; filled from frame_ref when omitted
    frame_ref: Optional[str] = None  # still path relative to the locale pack, for the frame above
    done: bool = False
    action_success: bool = True
    error: Optional[str] = None
    events: list[dict[str, Any]] = Field(default_factory=list)
    photos_taken_total: int = 0

    @model_validator(mode="after")
    def fill_frame_format(self) -> "RawSimResult":
        """Fill in frame_format from frame_ref when the sim left it out.

        Purpose:
            Derive the format in one place so the in-process sim and Godot cannot disagree.

        Usage:
            Pydantic calls this after building each result. An explicit frame_format is kept.

        Args:
            none

        Returns:
            This result.

        Side effects:
            May set frame_format on this result.
        """
        if not self.frame_format:
            self.frame_format = frame_format_for(self.frame_ref)
        return self


class ResetRequest(BaseModel):
    """Godot RPC reset message."""

    type: str = "reset"
    protocol_version: int = PROTOCOL_VERSION
    id: int
    config: dict[str, Any] = Field(default_factory=dict)


class StepRequest(BaseModel):
    """Godot RPC step message."""

    type: str = "step"
    protocol_version: int = PROTOCOL_VERSION
    id: int
    action: SimAction


class CloseRequest(BaseModel):
    """Godot RPC close message."""

    type: str = "close"
    protocol_version: int = PROTOCOL_VERSION
    id: int


class SimResponse(BaseModel):
    """Godot RPC result message."""

    type: str = "result"
    protocol_version: int = PROTOCOL_VERSION
    id: int
    ok: bool = True
    error: Optional[str] = None
    payload: Optional[RawSimResult] = None

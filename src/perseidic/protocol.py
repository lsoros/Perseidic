"""Versioned JSON protocol between Python facade and Godot (or in-process twin)."""

from __future__ import annotations

from typing import Any, Optional

from pydantic import BaseModel, Field

PROTOCOL_VERSION = 1


class SimAction(BaseModel):
    name: str
    caption: str = ""
    slot: Optional[int] = None


class AlbumSlotRaw(BaseModel):
    caption: str = ""
    image_ref: Optional[str] = None


class RawSimResult(BaseModel):
    """Full-fidelity sim result (always logged; filtered for the agent)."""

    budget_remaining: int
    album_capacity: int = 5
    album_slots: list[Optional[AlbumSlotRaw]] = Field(default_factory=list)
    pose_node_id: str = ""
    pose_facing: int = 0
    frame_png_base64: str = ""
    done: bool = False
    action_success: bool = True
    error: Optional[str] = None
    events: list[dict[str, Any]] = Field(default_factory=list)
    photos_taken_total: int = 0


class ResetRequest(BaseModel):
    type: str = "reset"
    protocol_version: int = PROTOCOL_VERSION
    id: int
    config: dict[str, Any] = Field(default_factory=dict)


class StepRequest(BaseModel):
    type: str = "step"
    protocol_version: int = PROTOCOL_VERSION
    id: int
    action: SimAction


class CloseRequest(BaseModel):
    type: str = "close"
    protocol_version: int = PROTOCOL_VERSION
    id: int


class SimResponse(BaseModel):
    type: str = "result"
    protocol_version: int = PROTOCOL_VERSION
    id: int
    ok: bool = True
    error: Optional[str] = None
    payload: Optional[RawSimResult] = None

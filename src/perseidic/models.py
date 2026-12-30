"""OpenEnv action / observation / state models.

The server and environment share these schemas for HTTP, WebSocket, and in-process play.
"""

from __future__ import annotations

from typing import Any, Literal, Optional

from openenv.core.env_server.types import Action, Observation, State
from pydantic import BaseModel, Field

ActionName = Literal[
    "move_forward",
    "rotate_left",
    "rotate_right",
    "take_photo",
    "delete_photo",
    "submit",
]


class PerseidicAction(Action):
    """Agent action for one discrete step."""

    name: ActionName = Field(..., description="Action verb")
    caption: str = Field(
        default="",
        description="Caption for take_photo; ignored for other actions",
    )
    slot: Optional[int] = Field(
        default=None,
        ge=0,
        le=4,
        description="Album slot for delete_photo (0-4)",
    )


class AlbumSlotView(BaseModel):
    """Album slot as the agent sees it: index and caption, with no image ref."""

    slot: int  # album index, 0 through 4
    caption: str


class StructuredStatus(BaseModel):
    """Budget, album captions, and pose shown to the agent."""

    budget_remaining: int
    album_used: int
    album_capacity: int = 5  # album slots, indexed 0 through 4
    captions: list[AlbumSlotView] = Field(default_factory=list)
    pose_node_id: str = ""
    pose_facing: int = 0  # degrees clockwise from north


class PerseidicObservation(Observation):
    """Agent-facing observation (filtered from raw sim result)."""

    mode_preamble: str = ""
    # Author-owned task text; presence governed by episode task_brief_policy
    task_brief: str = ""
    status: StructuredStatus = Field(default_factory=lambda: StructuredStatus(
        budget_remaining=0,
        album_used=0,
    ))
    # RGB still bytes as base64. Empty in glyph and structured_only modes.
    frame_base64: str = ""
    # Encoding of frame_base64: "jpeg" or "png". Empty when there is no frame or the format is unknown.
    frame_format: str = ""
    # Optional glyph framebuffer (newline-separated rows)
    glyph_frame: str = ""
    # Semantic text stub — content owned by you later; empty in v0.5
    semantic_text: str = ""
    # Only populated when expose_step_errors is true
    step_success: Optional[bool] = None
    step_error: Optional[str] = None


class PerseidicState(State):
    """Internal episode state (not the scenic observation)."""

    config_path: Optional[str] = None  # absolute YAML path; None before reset or when built in code
    locale_id: str = "bushwick"
    backend: str = "inprocess"
    failed_action_count: int = 0
    photos_taken: int = 0
    last_events: list[dict[str, Any]] = Field(default_factory=list)

"""Build agent-facing observations from raw sim results.

The environment calls this after reset and after each step to hide engine events unless study mode is on.
"""

from __future__ import annotations

import base64
import io
from typing import Optional

from PIL import Image, ImageOps

from perseidic.config import EpisodeConfig, ObservationMode
from perseidic.models import AlbumSlotView, PerseidicObservation, StructuredStatus
from perseidic.protocol import RawSimResult

# Baked static preambles (no client override in normal play).
MODE_PREAMBLES: dict[str, dict[ObservationMode, str]] = {
    "v0.5": {
        "rgb": (
            "You are exploring a still-graph locale. The image is the current view "
            "from your pose. Structured status includes remaining action budget and "
            "album captions. Characters in any glyph view (if present) are luminance "
            "only and carry no semantic meaning as text."
        ),
        "glyph": (
            "You are exploring a still-graph locale. The glyph_frame is a low-resolution "
            "luminance map made of ASCII characters: denser characters are darker. "
            "Glyphs have no semantic meaning as words; attend to spatial structure. "
            "Structured status includes remaining action budget and album captions."
        ),
        "structured_only": (
            "You are exploring a still-graph locale without pixel imagery. "
            "Use structured status (budget, album captions, pose ids). "
            "Semantic scene prose may be empty in v0.5."
        ),
    }
}


GLYPH_RAMP = " .:-=+*#%@"  # luminance ramp from light (space) to dark (@)


def mode_preamble(config: EpisodeConfig) -> str:
    """Return the baked preamble for the episode observation mode.

    Purpose:
        Give the agent a fixed mode description without a client override.

    Usage:
        Call from build_observation. An unknown preamble version falls back to v0.5.

    Args:
        config: Episode config with mode_preamble_version and observation_mode.

    Returns:
        Preamble text for the selected mode. An unknown mode falls back to rgb.

    Side effects:
        none
    """
    table = MODE_PREAMBLES.get(config.mode_preamble_version) or MODE_PREAMBLES["v0.5"]
    return table.get(config.observation_mode, table["rgb"])


def frame_b64_to_glyph(frame_base64: str, width: int = 48, height: int = 27) -> str:
    """Convert an encoded still into a luminance glyph map.

    Purpose:
        Serve glyph observation mode from the same still the RGB mode would send.

    Usage:
        Call when observation_mode is glyph. Pass an empty string to get an empty glyph.

    Args:
        frame_base64: Base64 JPEG or PNG of the current still, or empty.
        width: Glyph columns. Default 48.
        height: Glyph rows. Default 27.

    Returns:
        Newline-separated glyph rows, or an empty string when the frame is empty.

    Raises:
        binascii.Error: If the base64 payload is invalid.
        OSError: If Pillow cannot decode the image.

    Side effects:
        Decodes the image in memory. Raises on invalid base64 or an unreadable image.
    """
    if not frame_base64:
        return ""
    raw = base64.b64decode(frame_base64)
    img = Image.open(io.BytesIO(raw)).convert("L")
    img = ImageOps.fit(img, (width, height), method=Image.Resampling.BILINEAR)
    pixels = list(
        img.get_flattened_data()
        if hasattr(img, "get_flattened_data")
        else img.getdata()
    )
    rows: list[str] = []
    n = len(GLYPH_RAMP) - 1
    for y in range(height):
        chars: list[str] = []
        for x in range(width):
            v = pixels[y * width + x]
            chars.append(GLYPH_RAMP[int(v / 255 * n)])
        rows.append("".join(chars))
    return "\n".join(rows)


def build_observation(
    config: EpisodeConfig,
    raw: RawSimResult,
    *,
    reward: float,
    task_brief: str = "",
    include_task_brief: bool = True,
) -> PerseidicObservation:
    """Filter a raw sim result into the agent observation.

    Purpose:
        Hide engine events and raw album image refs, and attach the configured visual mode.

    Usage:
        Call from the environment after reset and after each step. Reward is 0.0 at reset.

    Args:
        config: Episode settings for observation mode, preamble, and step-error exposure.
        raw: Full-fidelity sim result.
        reward: Step reward to attach. Reset uses 0.0.
        task_brief: Author-owned task text.
        include_task_brief: False when task_brief_policy is reset_only and this is not reset.

    Returns:
        Agent-facing observation. RGB, glyph, or neither visual field is filled from the mode. frame_format is set only alongside an RGB frame.

    Raises:
        binascii.Error: If glyph mode receives invalid base64.
        OSError: If glyph mode cannot decode the still.

    Side effects:
        Glyph mode decodes the still in memory. Raises when that decode fails.
    """
    captions = [
        AlbumSlotView(slot=i, caption=slot.caption)
        for i, slot in enumerate(raw.album_slots)
        if slot is not None
    ]
    status = StructuredStatus(
        budget_remaining=raw.budget_remaining,
        album_used=sum(1 for s in raw.album_slots if s is not None),
        album_capacity=raw.album_capacity,
        captions=captions,
        pose_node_id=raw.pose_node_id,
        pose_facing=raw.pose_facing,
    )

    frame = ""
    frame_format = ""
    glyph = ""
    mode = config.observation_mode
    if mode == "rgb":
        frame = raw.frame_base64
        frame_format = raw.frame_format if frame else ""
    elif mode == "glyph":
        glyph = frame_b64_to_glyph(raw.frame_base64)
    # structured_only: neither

    step_success: Optional[bool] = None
    step_error: Optional[str] = None
    if config.expose_step_errors:
        step_success = raw.action_success
        step_error = raw.error

    brief = task_brief if include_task_brief else ""

    # Do not put success/error or raw engine events on the agent observation by default;
    # full fidelity belongs in episode logs. Optional step_success/error when configured.
    return PerseidicObservation(
        done=raw.done,
        reward=reward,
        mode_preamble=mode_preamble(config),
        task_brief=brief,
        status=status,
        frame_base64=frame,
        frame_format=frame_format,
        glyph_frame=glyph,
        semantic_text="",
        step_success=step_success,
        step_error=step_error,
        metadata={},
    )

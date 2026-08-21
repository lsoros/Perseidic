"""Build agent-facing observations from raw sim results."""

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


GLYPH_RAMP = " .:-=+*#%@"


def mode_preamble(config: EpisodeConfig) -> str:
    table = MODE_PREAMBLES.get(config.mode_preamble_version) or MODE_PREAMBLES["v0.5"]
    return table.get(config.observation_mode, table["rgb"])


def png_b64_to_glyph(frame_png_base64: str, width: int = 48, height: int = 27) -> str:
    if not frame_png_base64:
        return ""
    raw = base64.b64decode(frame_png_base64)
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
) -> PerseidicObservation:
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
    glyph = ""
    mode = config.observation_mode
    if mode == "rgb":
        frame = raw.frame_png_base64
    elif mode == "glyph":
        glyph = png_b64_to_glyph(raw.frame_png_base64)
    # structured_only: neither

    step_success: Optional[bool] = None
    step_error: Optional[str] = None
    if config.expose_step_errors:
        step_success = raw.action_success
        step_error = raw.error

    # Do not put success/error or raw engine events on the agent observation by default;
    # full fidelity belongs in episode logs. Optional step_success/error when configured.
    return PerseidicObservation(
        done=raw.done,
        reward=reward,
        mode_preamble=mode_preamble(config),
        status=status,
        frame_png_base64=frame,
        glyph_frame=glyph,
        semantic_text="",
        step_success=step_success,
        step_error=step_error,
        metadata={},
    )

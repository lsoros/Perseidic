"""In-process still-graph sim (mirrors Godot RPC semantics for local/dev)."""

from __future__ import annotations

import base64
import io
import json
from pathlib import Path
from typing import Any, Optional

from PIL import Image, ImageDraw

from perseidic.protocol import AlbumSlotRaw, RawSimResult, SimAction

ALBUM_CAPACITY = 5


def _placeholder_png_b64(label: str, size: tuple[int, int] = (320, 180)) -> str:
    img = Image.new("RGB", size, (32, 48, 64))
    draw = ImageDraw.Draw(img)
    draw.rectangle([8, 8, size[0] - 8, size[1] - 8], outline=(200, 200, 180), width=2)
    draw.text((16, size[1] // 2 - 6), label[:40], fill=(220, 220, 200))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode("ascii")


def _load_frame(locale_root: Path, rel: Optional[str], label: str) -> str:
    if rel:
        path = locale_root / rel
        if path.is_file():
            return base64.b64encode(path.read_bytes()).decode("ascii")
    return _placeholder_png_b64(label)


class InProcessStillGraphSim:
    """Faithful twin of the Godot still-graph world for protocol/dev use."""

    def __init__(self, repo_root: Path) -> None:
        self.repo_root = repo_root
        self._req_id = 0
        self._graph: dict[str, Any] = {}
        self._locale_root = repo_root
        self._max_steps = 120
        self._rotation = 90
        self._fail_consumes = True
        self._budget = 120
        self._node_id = ""
        self._facing = 0
        self._album: list[Optional[AlbumSlotRaw]] = [None] * ALBUM_CAPACITY
        self._photos_taken = 0
        self._done = False

    def reset(self, config: dict) -> RawSimResult:
        self._max_steps = int(config.get("max_steps", 120))
        self._rotation = int(config.get("rotation_degrees", 90))
        self._fail_consumes = bool(config.get("fail_actions_consume_budget", True))
        locale_path = config.get("locale_path", "data/locales/bushwick")
        self._locale_root = (self.repo_root / locale_path).resolve()
        graph_path = self._locale_root / "graph.json"
        self._graph = json.loads(graph_path.read_text(encoding="utf-8"))
        start = self._graph["start"]
        self._node_id = start["node_id"]
        self._facing = int(start["facing"])
        self._budget = self._max_steps
        self._album = [None] * ALBUM_CAPACITY
        self._photos_taken = 0
        self._done = False
        return self._observe(success=True, error=None, events=[{"type": "reset"}])

    def step(self, action: SimAction) -> RawSimResult:
        if self._done:
            return self._observe(
                success=False,
                error="episode_already_done",
                events=[{"type": "rejected", "reason": "episode_already_done"}],
            )

        name = action.name
        events: list[dict[str, Any]] = []
        success = True
        error: Optional[str] = None

        if name == "move_forward":
            node = self._nodes_by_id()[self._node_id]
            edges = node.get("edges", {})
            key = str(self._facing)
            nxt = edges.get(key)
            if not nxt:
                success = False
                error = "no_edge"
                events.append({"type": "move_blocked", "facing": self._facing})
            else:
                self._node_id = nxt
                events.append({"type": "moved", "node_id": nxt})
        elif name == "rotate_left":
            self._facing = (self._facing - self._rotation) % 360
            events.append({"type": "rotated", "facing": self._facing})
        elif name == "rotate_right":
            self._facing = (self._facing + self._rotation) % 360
            events.append({"type": "rotated", "facing": self._facing})
        elif name == "take_photo":
            if all(s is not None for s in self._album):
                success = False
                error = "album_full"
                events.append({"type": "take_photo_failed", "error": "album_full"})
            else:
                slot_i = next(i for i, s in enumerate(self._album) if s is None)
                node = self._nodes_by_id()[self._node_id]
                stills = node.get("stills", {})
                rel = stills.get(str(self._facing))
                label = f"{self._node_id}@{self._facing}"
                # Store ref; frame for album AAR later — agent sees caption only in status
                self._album[slot_i] = AlbumSlotRaw(
                    caption=action.caption or "",
                    image_ref=rel or label,
                )
                self._photos_taken += 1
                events.append({"type": "photo_taken", "slot": slot_i})
        elif name == "delete_photo":
            slot = action.slot
            if slot is None or slot < 0 or slot >= ALBUM_CAPACITY:
                success = False
                error = "invalid_slot"
            elif self._album[slot] is None:
                success = False
                error = "slot_empty"
            else:
                self._album[slot] = None
                events.append({"type": "photo_deleted", "slot": slot})
        elif name == "submit":
            self._done = True
            events.append({"type": "submitted", "album": self._album_dump()})
        else:
            success = False
            error = "unknown_action"

        if success or self._fail_consumes:
            if self._budget > 0:
                self._budget -= 1

        if self._budget <= 0 and not self._done:
            self._done = True
            events.append({"type": "auto_submit", "album": self._album_dump()})

        return self._observe(success=success, error=error, events=events)

    def close(self) -> None:
        return None

    def _nodes_by_id(self) -> dict[str, Any]:
        return {n["id"]: n for n in self._graph["nodes"]}

    def _album_dump(self) -> list[Optional[dict[str, Any]]]:
        out: list[Optional[dict[str, Any]]] = []
        for s in self._album:
            out.append(s.model_dump() if s else None)
        return out

    def _observe(
        self,
        *,
        success: bool,
        error: Optional[str],
        events: list[dict[str, Any]],
    ) -> RawSimResult:
        node = self._nodes_by_id()[self._node_id]
        stills = node.get("stills", {})
        rel = stills.get(str(self._facing))
        label = f"{self._node_id} facing {self._facing}"
        frame = _load_frame(self._locale_root, rel, label)
        return RawSimResult(
            budget_remaining=self._budget,
            album_capacity=ALBUM_CAPACITY,
            album_slots=list(self._album),
            pose_node_id=self._node_id,
            pose_facing=self._facing,
            frame_png_base64=frame,
            done=self._done,
            action_success=success,
            error=error,
            events=events,
            photos_taken_total=self._photos_taken,
        )

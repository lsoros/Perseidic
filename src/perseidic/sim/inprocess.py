"""In-process still-graph sim (mirrors Godot RPC semantics for local/dev).

Play and tests use this twin when `sim.backend` is `inprocess`.
"""

from __future__ import annotations

import base64
import json
from pathlib import Path
from typing import Any, Optional

from perseidic.protocol import AlbumSlotRaw, RawSimResult, SimAction

ALBUM_CAPACITY = 5  # album slots, indexed 0 through 4


class MissingStillError(FileNotFoundError):
    """A named pack is missing the still for the current pose facing.

    Purpose:
        Fail play instead of inventing a placeholder or returning an empty frame.

    Usage:
        Raised by the in-process sim when reset or step needs a still that is not on disk.
    """


def _load_frame(locale_root: Path, rel: Optional[str]) -> str:
    """Read the still for the current facing, or fail if it is missing.

    Purpose:
        Serve the named pack still. A missing path or missing file is an error.

    Usage:
        Call from observe after reset or step. Do not generate a fallback image.

    Args:
        locale_root: Locale pack directory.
        rel: Graph still path for the current facing, or None.

    Returns:
        Base64 of the pack file's bytes.

    Raises:
        MissingStillError: If the facing has no still path or the file is absent.

    Side effects:
        Reads the still file. Raises MissingStillError when the still cannot be loaded.
    """
    if not rel:
        raise MissingStillError("Named pack is missing a still path for the current facing.")
    path = locale_root / rel
    if not path.is_file():
        raise MissingStillError(f"Named pack is missing still {rel}.")
    return base64.b64encode(path.read_bytes()).decode("ascii")


class InProcessStillGraphSim:
    """Faithful twin of the Godot still-graph world for protocol/dev use."""

    def __init__(self, repo_root: Path) -> None:
        """Create an idle in-process sim rooted at the repository.

        Purpose:
            Hold pose, album, and budget state until the first reset.

        Usage:
            Construct from PerseidicEnvironment._make_sim. Call reset before step.

        Args:
            repo_root: Repository root used to resolve a relative locale_path.

        Returns:
            none

        Side effects:
            Initializes in-memory sim state. Does not load a pack until reset.
        """
        self.repo_root = repo_root
        self._req_id = 0
        self._graph: dict[str, Any] = {}
        self._locale_root = repo_root
        self._max_steps = 120
        self._rotation = 90  # degrees per rotate action; reset may replace this
        self._fail_consumes = True
        self._budget = 120
        self._node_id = ""
        self._facing = 0  # degrees clockwise from north
        self._album: list[Optional[AlbumSlotRaw]] = [None] * ALBUM_CAPACITY
        self._photos_taken = 0
        self._step = 0
        self._done = False

    def reset(self, config: dict) -> RawSimResult:
        """Load the named pack and return the starting observation.

        Purpose:
            Place the agent at graph start with a full album and the configured budget.

        Usage:
            Call at episode start, before any step. locale_path is required.

        Args:
            config: Reset payload with max_steps, rotation_degrees, fail_actions_consume_budget, and locale_path.

        Returns:
            Raw sim result for the start pose, including the start still.

        Raises:
            ValueError: If locale_path is missing or blank, or max_steps, rotation_degrees, or start facing cannot be converted to int.
            TypeError: If those numeric config fields cannot be converted to int.
            OSError: If graph.json cannot be read.
            json.JSONDecodeError: If graph.json is not valid JSON.
            MissingStillError: If the start facing has no still file.
            KeyError: If graph.json is missing start or nodes.

        Side effects:
            Reads graph.json and the start still. Replaces pose, album, budget, step counter, and done flag. Raises ValueError, TypeError, OSError, JSONDecodeError, MissingStillError, or KeyError when the pack cannot be loaded.
        """
        self._max_steps = int(config.get("max_steps", 120))
        self._rotation = int(config.get("rotation_degrees", 90))
        self._fail_consumes = bool(config.get("fail_actions_consume_budget", True))
        locale_path = config.get("locale_path")
        if not isinstance(locale_path, str) or not locale_path.strip():
            raise ValueError("locale_path is required")
        self._locale_root = (self.repo_root / locale_path).resolve()
        graph_path = self._locale_root / "graph.json"
        self._graph = json.loads(graph_path.read_text(encoding="utf-8"))
        start = self._graph["start"]
        self._node_id = start["node_id"]
        self._facing = int(start["facing"])
        self._budget = self._max_steps
        self._album = [None] * ALBUM_CAPACITY
        self._photos_taken = 0
        self._step = 0
        self._done = False
        return self._observe(success=True, error=None, events=[{"type": "reset"}])

    def step(self, action: SimAction) -> RawSimResult:
        """Apply one discrete action and return the resulting raw sim state.

        Purpose:
            Enforce move, rotate, album, submit, and budget rules for one step.

        Usage:
            Call after reset. After done is true, further steps return episode_already_done and do not change pose.

        Args:
            action: Sim action name, optional caption, and optional album slot.

        Returns:
            Raw sim result after the action, including success, error, events, and the current still.

        Raises:
            MissingStillError: If the facing after the action has no still file.
            KeyError: If the current node is missing from the loaded graph.

        Side effects:
            Mutates pose, album, photos-taken count, step counter, budget, and done flag. take_photo stores the pose and step number with the photo. Spends budget on success, and on failure when fail_actions_consume_budget is true. Auto-submits when budget reaches 0. Reads the current still. Raises MissingStillError when that still is missing, or KeyError when the current node is missing.
        """
        if self._done:
            return self._observe(
                success=False,
                error="episode_already_done",
                events=[{"type": "rejected", "reason": "episode_already_done"}],
            )

        self._step += 1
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
                # Store ref and capture pose for album export; the agent sees caption only in status
                self._album[slot_i] = AlbumSlotRaw(
                    caption=action.caption or "",
                    image_ref=rel or label,
                    node_id=self._node_id,
                    facing=self._facing,
                    step_taken=self._step,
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
        """Release sim resources.

        Purpose:
            Match the SimBackend close contract. The in-process twin holds no socket or process.

        Usage:
            Call from environment close or before a new reset.

        Args:
            none

        Returns:
            none

        Side effects:
            none
        """
        return None

    def _nodes_by_id(self) -> dict[str, Any]:
        """Index the loaded graph nodes by opaque id.

        Purpose:
            Look up the current pose node without scanning the node list on every field read.

        Usage:
            Call after reset has loaded graph.json.

        Args:
            none

        Returns:
            Mapping from node id string to the node object.

        Raises:
            KeyError: If graph.json has no nodes list, or a node has no id.

        Side effects:
            Raises KeyError when the loaded graph is missing nodes or a node id.
        """
        return {n["id"]: n for n in self._graph["nodes"]}

    def _album_dump(self) -> list[Optional[dict[str, Any]]]:
        """Serialize album slots for submit and auto-submit events.

        Purpose:
            Put album contents into the event log without exposing frames to the agent observation.

        Usage:
            Call when building submitted or auto_submit events.

        Args:
            none

        Returns:
            List of slot dicts or None, in album order.

        Side effects:
            none
        """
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
        """Build the raw sim result for the current pose, including the still.

        Purpose:
            Report budget, album, pose, and the current facing still after reset or step.

        Usage:
            Call at the end of reset and step. Do not substitute an empty frame for a missing still.

        Args:
            success: Whether the action succeeded.
            error: Failure code, or None.
            events: Engine events for this result.

        Returns:
            RawSimResult with the current still in frame_base64, its pack-relative path in frame_ref, and its format in frame_format.

        Raises:
            MissingStillError: If the current facing has no still file.
            KeyError: If the current node is missing from the loaded graph.

        Side effects:
            Reads the current still. Raises MissingStillError when that still is missing, or KeyError when the current node is missing.
        """
        node = self._nodes_by_id()[self._node_id]
        stills = node.get("stills", {})
        rel = stills.get(str(self._facing))
        frame = _load_frame(self._locale_root, rel)
        return RawSimResult(
            budget_remaining=self._budget,
            album_capacity=ALBUM_CAPACITY,
            album_slots=list(self._album),
            pose_node_id=self._node_id,
            pose_facing=self._facing,
            frame_base64=frame,
            frame_ref=rel,
            done=self._done,
            action_success=success,
            error=error,
            events=events,
            photos_taken_total=self._photos_taken,
        )

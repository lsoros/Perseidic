"""Greedy explorer baseline, registered as `greedy`.

It photographs each new node once and walks toward unexplored ground, using only
the pose, budget, and album fields of the observation.
"""

from __future__ import annotations

import random
from collections import deque
from typing import Optional

from perseidic.agents.base import Policy
from perseidic.models import PerseidicAction, PerseidicObservation


class GreedyExplorerPolicy(Policy):
    """Fills the album with photos from distinct nodes, then submits.

    It maps the graph as it walks. When the budget runs low or no unexplored
    facing is reachable, it fills the remaining slots where it stands.
    """

    def __init__(self, rotation_degrees: int = 90) -> None:
        """Create an explorer with empty memory.

        Purpose:
            Fix the set of facings the explorer will try.

        Usage:
            Construct directly or through create_policy("greedy"). The observation does not report the rotation step.

        Args:
            rotation_degrees: Degrees per rotate action. Must divide 360. Default 90 matches the locale packs.

        Returns:
            none

        Raises:
            ValueError: If rotation_degrees is not a positive divisor of 360.

        Side effects:
            Initializes per-episode memory through reset. Raises ValueError for an invalid rotation step.
        """
        if rotation_degrees <= 0 or 360 % rotation_degrees:
            raise ValueError("rotation_degrees must be a positive divisor of 360")
        self._rotation = rotation_degrees
        self.reset()

    def reset(self, seed: Optional[int] = None) -> None:
        """Forget the map and photos from any earlier episode.

        Purpose:
            Start each episode from scratch.

        Usage:
            Called by run_episode before the first act.

        Args:
            seed: Seed used to break ties between equally near facings. None seeds from the operating system.

        Returns:
            none

        Side effects:
            Replaces all per-episode memory.
        """
        self._rng = random.Random(seed)
        # node -> facing -> neighbor node, or None when blocked. Absent facings are untried.
        self._edges: dict[str, dict[int, Optional[str]]] = {}
        self._photographed: set[str] = set()
        self._pending_move: Optional[tuple[str, int]] = None

    def act(self, obs: PerseidicObservation) -> PerseidicAction:
        """Learn from the last move and choose the next action.

        Purpose:
            Collect photos from as many distinct nodes as the budget allows.

        Usage:
            Call once per step, in order, because it infers edges from consecutive observations.

        Args:
            obs: Current observation.

        Returns:
            submit when the album is full, take_photo at a new node or when exploring should stop, otherwise a turn or move.

        Side effects:
            Updates the map, the set of photographed nodes, and the generator.
        """
        status = obs.status
        node, facing = status.pose_node_id, status.pose_facing
        self._edges.setdefault(node, {})
        if self._pending_move is not None:
            prev, heading = self._pending_move
            if node == prev:
                self._edges[prev][heading] = None
            else:
                self._edges[prev][heading] = node
                # Packs use two-way edges, so the way back is assumed known.
                self._edges[node].setdefault((heading + 180) % 360, prev)
            self._pending_move = None

        free = status.album_capacity - status.album_used
        if free <= 0:
            return PerseidicAction(name="submit")

        # Reserve one step per empty slot plus one for submit.
        target: Optional[int] = None
        if node in self._photographed and status.budget_remaining > free + 1:
            target = self._next_heading(node, facing)
        if target is None:
            self._photographed.add(node)
            return PerseidicAction(name="take_photo", caption=f"view from {node} facing {facing}")

        if target == facing:
            self._pending_move = (node, facing)
            return PerseidicAction(name="move_forward")
        clockwise = (target - facing) % 360
        return PerseidicAction(name="rotate_right" if clockwise <= 180 else "rotate_left")

    def _untried(self, node: str) -> list[int]:
        """List facings not yet tried at a node.

        Purpose:
            Identify where exploration can continue.

        Usage:
            Call for a node already in the map.

        Args:
            node: Node id.

        Returns:
            Facings in degrees, possibly empty.

        Raises:
            KeyError: If node is not in the map.

        Side effects:
            Raises KeyError for an unknown node.
        """
        return [f for f in range(0, 360, self._rotation) if f not in self._edges[node]]

    def _next_heading(self, node: str, facing: int) -> Optional[int]:
        """Choose the direction to walk from the current node.

        Purpose:
            Try the nearest untried facing here, or else head for the closest node that has one.

        Usage:
            Call after the current node has been photographed.

        Args:
            node: Current node id.
            facing: Current facing in degrees.

        Returns:
            Facing in degrees to walk along, or None when every reachable facing is known.

        Side effects:
            Advances the generator when choosing among untried facings.
        """
        untried = self._untried(node)
        if untried:
            self._rng.shuffle(untried)
            return min(untried, key=lambda f: min((f - facing) % 360, (facing - f) % 360))

        # Breadth-first search over known edges, carrying the first hop of each path.
        queue: deque[tuple[str, int]] = deque()
        seen = {node}
        for heading, neighbor in sorted(self._edges[node].items()):
            if neighbor is not None and neighbor not in seen:
                seen.add(neighbor)
                queue.append((neighbor, heading))
        while queue:
            current, first_hop = queue.popleft()
            if self._untried(current):
                return first_hop
            for _, neighbor in sorted(self._edges[current].items()):
                if neighbor is not None and neighbor not in seen:
                    seen.add(neighbor)
                    queue.append((neighbor, first_hop))
        return None

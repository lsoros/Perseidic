"""Facing-aware Kruskal tree over street links between surviving poses."""

from __future__ import annotations

from typing import Any

from perseidic.locale_fetch.constants import FACINGS
from perseidic.locale_fetch.errors import FetchError
from perseidic.locale_fetch.geo import facing_for_heading, great_circle_m, initial_bearing_deg
from perseidic.locale_fetch.pose import PoseNode

REVERSE_FACING = {0: 180, 90: 270, 180: 0, 270: 90}


def _hop_heading(node: PoseNode, dest: PoseNode) -> float | None:
    """Return the heading used to place one directed hop on a cardinal facing.

    Purpose:
        Prefer the local walk departure heading stored on the pose, and fall back to the pose-to-pose bearing.

    Usage:
        Call for each direction of a candidate street link before the facing check.

    Args:
        node: Origin pose.
        dest: Destination pose.

    Returns:
        Heading in degrees clockwise from north, or None when the poses coincide and no local heading exists.

    Side effects:
        none
    """
    local = node.neighbor_heading_deg.get(dest.key)
    if local is not None:
        return local
    if node.lat == dest.lat and node.lon == dest.lon:
        return None
    return initial_bearing_deg(node.lat, node.lon, dest.lat, dest.lon)


def _hop_length_m(nodes: dict[str, PoseNode], src: str, dst: str) -> float:
    """Return the candidate hop length used to sort Kruskal edges.

    Purpose:
        Rank street links shortest first, using the stored walk length when the fit recorded one.

    Usage:
        Call once per undirected candidate pair.

    Args:
        nodes: Surviving poses with optional walk lengths.
        src: First pose key.
        dst: Second pose key.

    Returns:
        Length in meters.

    Raises:
        KeyError: If `src` or `dst` is missing from `nodes`.

    Side effects:
        Raises KeyError when a pose key is missing.
    """
    left = nodes[src].neighbor_walk_m.get(dst)
    right = nodes[dst].neighbor_walk_m.get(src)
    if left is not None and right is not None:
        return min(left, right)
    if left is not None:
        return left
    if right is not None:
        return right
    return great_circle_m(nodes[src].lat, nodes[src].lon, nodes[dst].lat, nodes[dst].lon)


class _UnionFind:
    """Disjoint-set forest for Kruskal component checks."""

    def __init__(self, keys: list[str]) -> None:
        """Create one component per pose key.

        Purpose:
            Track whether a candidate hop would join two trees or close a cycle.

        Usage:
            Construct once before scanning sorted street links.

        Args:
            keys: Surviving pose keys.

        Returns:
            none

        Side effects:
            none
        """
        self.parent = {key: key for key in keys}
        self.components = len(keys)

    def find(self, key: str) -> str:
        """Return the component root for one pose.

        Purpose:
            Identify the tree that currently contains a pose.

        Usage:
            Call before deciding whether a hop joins two components.

        Args:
            key: Pose key.

        Returns:
            Root key of that pose's component.

        Side effects:
            Compresses the parent path for the visited keys.
        """
        parent = self.parent[key]
        if parent != key:
            self.parent[key] = self.find(parent)
        return self.parent[key]

    def union(self, left: str, right: str) -> bool:
        """Join two components when they are still separate.

        Purpose:
            Record that a kept hop merged two trees.

        Usage:
            Call only after a hop has passed the facing checks.

        Args:
            left: First pose key.
            right: Second pose key.

        Returns:
            True when the hop joined two components, else False.

        Side effects:
            Updates parent links and the remaining component count when a merge happens.
        """
        root_left = self.find(left)
        root_right = self.find(right)
        if root_left == root_right:
            return False
        self.parent[root_right] = root_left
        self.components -= 1
        return True


def facing_aware_kruskal(
    nodes: dict[str, PoseNode],
) -> tuple[dict[str, dict[int, str | None]], list[dict[str, Any]], dict[str, Any]]:
    """Build a reciprocal cardinal tree from shortest street links.

    Purpose:
        Join the surviving poses with undirected hops that keep one neighbor per facing and opposite reverse facings.

    Usage:
        Call after the junction-first fit has stored candidate street links and local headings. Do not relax collision or reciprocity.

    Args:
        nodes: Surviving poses with neighbor keys, local headings, and walk lengths.

    Returns:
        (edges keyed by pose then facing, omission records, Kruskal notes).

    Raises:
        FetchError: If the poses cannot be joined into one tree under the facing rules.

    Side effects:
        Raises FetchError when no facing-feasible spanning tree exists.
    """
    candidates: list[tuple[float, str, str]] = []
    seen_pairs: set[tuple[str, str]] = set()
    for src, node in nodes.items():
        for dst in node.neighbors:
            if dst not in nodes or dst == src:
                continue
            pair = (src, dst) if src < dst else (dst, src)
            if pair in seen_pairs:
                continue
            seen_pairs.add(pair)
            candidates.append((_hop_length_m(nodes, pair[0], pair[1]), pair[0], pair[1]))
    candidates.sort()

    edges: dict[str, dict[int, str | None]] = {key: {facing: None for facing in FACINGS} for key in nodes}
    omissions: list[dict[str, Any]] = []
    forest = _UnionFind(sorted(nodes))
    kept = 0

    for length_m, left, right in candidates:
        left_heading = _hop_heading(nodes[left], nodes[right])
        right_heading = _hop_heading(nodes[right], nodes[left])
        if left_heading is None or right_heading is None:
            omissions.append({"reason": "coincident_nodes", "src": left, "dst": right})
            continue
        left_facing = facing_for_heading(left_heading)
        right_facing = facing_for_heading(right_heading)
        if left_facing is None or right_facing is None:
            omissions.append(
                {
                    "reason": "outside_cardinal_sector",
                    "src": left,
                    "dst": right,
                    "left_facing": left_facing,
                    "right_facing": right_facing,
                }
            )
            continue
        if right_facing != REVERSE_FACING[left_facing]:
            omissions.append(
                {
                    "reason": "reverse_facing_mismatch",
                    "src": left,
                    "dst": right,
                    "left_facing": left_facing,
                    "right_facing": right_facing,
                }
            )
            continue
        if edges[left][left_facing] is not None or edges[right][right_facing] is not None:
            omissions.append(
                {
                    "reason": "facing_occupied",
                    "src": left,
                    "dst": right,
                    "left_facing": left_facing,
                    "right_facing": right_facing,
                }
            )
            continue
        if forest.find(left) == forest.find(right):
            omissions.append({"reason": "cycle", "src": left, "dst": right, "length_m": length_m})
            continue
        edges[left][left_facing] = right
        edges[right][right_facing] = left
        forest.union(left, right)
        kept += 1
        if forest.components == 1:
            break

    if forest.components != 1:
        raise FetchError(
            "Facing-aware Kruskal could not join every pose into one tree under the cardinal facing rules."
        )
    notes = {
        "candidate_hops": len(candidates),
        "kept_hops": kept,
        "components": forest.components,
    }
    return edges, omissions, notes

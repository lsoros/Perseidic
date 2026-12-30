"""Project walk neighbors onto cardinal pose edges and emit graph.json."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from perseidic.locale_fetch.constants import (
    FACING_KEYS,
    FACINGS,
    ROTATION_DEGREES,
    START_FACING,
    START_NODE_ID,
)
from perseidic.locale_fetch.errors import FetchError
from perseidic.locale_fetch.geo import facing_for_heading, great_circle_m, heading_error_deg, initial_bearing_deg


@dataclass
class PoseNode:
    """One surviving pose before opaque ids are assigned."""

    key: str
    osm_id: int | None
    lat: float  # WGS84 latitude in degrees
    lon: float  # WGS84 longitude in degrees
    neighbors: set[str] = field(default_factory=set)
    neighbor_heading_deg: dict[str, float] = field(default_factory=dict)  # local walk departure heading toward that neighbor; empty means crow-flies
    neighbor_walk_m: dict[str, float] = field(default_factory=dict)  # walk-path length in meters to that neighbor; empty means crow-flies


@dataclass
class CardinalLink:
    """A directed pose hop after cardinal projection."""

    src: str
    dst: str
    facing: int  # degrees clockwise from north: 0, 90, 180, or 270
    bearing: float  # initial bearing in degrees clockwise from north
    heading_error: float  # absolute difference from the facing, in degrees
    distance_m: float  # hop length in meters


def assign_opaque_ids(nodes: dict[str, PoseNode]) -> dict[str, str]:
    """Assign n00, n01, ... after a deterministic lat, lon, OSM-id sort.

    Purpose:
        Give play opaque ids that rebuild the same way for the same surviving set.

    Usage:
        Call after mst, S2, or S3 has fixed the surviving pose nodes.

    Args:
        nodes: Surviving pose nodes keyed by internal walk or lattice keys.

    Returns:
        Mapping from internal key to opaque id.

    Side effects:
        none
    """
    ordered = sorted(
        nodes.values(),
        key=lambda node: (node.lat, node.lon, node.osm_id if node.osm_id is not None else 0, node.key),
    )
    width = max(2, len(str(max(len(ordered) - 1, 0))))
    return {node.key: f"n{index:0{width}d}" for index, node in enumerate(ordered)}


def project_cardinal_edges(nodes: dict[str, PoseNode]) -> tuple[dict[str, dict[int, str | None]], list[dict[str, Any]]]:
    """Fill at most one neighbor per cardinal facing, then drop non-reciprocal pairs.

    Purpose:
        Turn walk adjacency into the play pose graph: facings 0/90/180/270, one neighbor or none.

    Usage:
        Call after the surviving pose set is fixed. Losing collisions do not jump to another facing. When a node stores a local walk heading for a neighbor, that heading is used instead of the pose-to-pose bearing.

    Args:
        nodes: Surviving pose nodes with neighbor keys.

    Returns:
        (edges keyed by internal node key then facing, omission records for authoring.json).

    Side effects:
        none
    """
    omissions: list[dict[str, Any]] = []
    chosen: dict[str, dict[int, CardinalLink]] = {key: {} for key in nodes}

    for key, node in nodes.items():
        candidates: list[CardinalLink] = []
        for neighbor_key in node.neighbors:
            neighbor = nodes.get(neighbor_key)
            if neighbor is None or neighbor_key == key:
                continue
            local_heading = node.neighbor_heading_deg.get(neighbor_key)
            if local_heading is None and node.lat == neighbor.lat and node.lon == neighbor.lon:
                omissions.append({"reason": "coincident_nodes", "src": key, "dst": neighbor_key})
                continue
            # S2 stores the first-hop walk heading. S3 leaves this empty and uses pose-to-pose bearing.
            bearing = (
                local_heading
                if local_heading is not None
                else initial_bearing_deg(node.lat, node.lon, neighbor.lat, neighbor.lon)
            )
            facing = facing_for_heading(bearing)
            if facing is None:
                omissions.append(
                    {
                        "reason": "outside_cardinal_sector",
                        "src": key,
                        "dst": neighbor_key,
                        "bearing": bearing,
                    }
                )
                continue
            walk_m = node.neighbor_walk_m.get(neighbor_key)
            candidates.append(
                CardinalLink(
                    src=key,
                    dst=neighbor_key,
                    facing=facing,
                    bearing=bearing,
                    heading_error=heading_error_deg(bearing, facing),
                    distance_m=(
                        walk_m
                        if walk_m is not None
                        else great_circle_m(node.lat, node.lon, neighbor.lat, neighbor.lon)
                    ),
                )
            )
        candidates.sort(key=lambda link: (link.heading_error, link.distance_m, link.dst))
        used_neighbors: set[str] = set()
        for link in candidates:
            slot = chosen[key]
            if link.facing in slot or link.dst in used_neighbors:
                omissions.append(
                    {
                        "reason": "cardinal_collision",
                        "src": key,
                        "dst": link.dst,
                        "facing": link.facing,
                        "bearing": link.bearing,
                    }
                )
                continue
            slot[link.facing] = link
            used_neighbors.add(link.dst)

    reverse = {0: 180, 90: 270, 180: 0, 270: 90}
    reciprocal: dict[str, dict[int, str | None]] = {
        key: {facing: None for facing in FACINGS} for key in nodes
    }
    dropped_pairs: set[tuple[str, str, int]] = set()
    for key, slots in chosen.items():
        for facing, link in slots.items():
            pair = (key, link.dst, facing)
            if pair in dropped_pairs:
                continue
            back = chosen.get(link.dst, {}).get(reverse[facing])
            if back is None or back.dst != key:
                omissions.append(
                    {
                        "reason": "reciprocity_failed",
                        "src": key,
                        "dst": link.dst,
                        "facing": facing,
                    }
                )
                dropped_pairs.add(pair)
                dropped_pairs.add((link.dst, key, reverse[facing]))
                continue
            reciprocal[key][facing] = link.dst
    return reciprocal, omissions


def still_relpath(opaque_id: str, facing: int) -> str:
    """Build the play still path for one pose facing.

    Purpose:
        Follow the stub pack naming pattern with a JPEG suffix: `stills/<id>_<facing>.jpg`.

    Usage:
        Call for every facing, including blocked facings. Older packs keep their `.png` paths until their stills are fetched again.

    Args:
        opaque_id: Opaque node id such as n00.
        facing: 0, 90, 180, or 270.

    Returns:
        Relative JPEG path under the locale directory.

    Side effects:
        none
    """
    return f"stills/{opaque_id}_{facing}.jpg"


def build_graph_json(
    locale_id: str,
    nodes: dict[str, PoseNode],
    id_map: dict[str, str],
    edges: dict[str, dict[int, str | None]],
) -> dict[str, Any]:
    """Emit the current pose-graph schema with opaque ids and still paths.

    Purpose:
        Write a pack the existing still-graph loader can play with the six unchanged actions.

    Usage:
        Call after cardinal projection. Do not put street names, OSM ids, lat/lon, or graph mode in this object.

    Args:
        locale_id: Locale identifier written to graph.json.
        nodes: Surviving pose nodes.
        id_map: Internal key to opaque id.
        edges: Reciprocal cardinal edges keyed by internal node key.

    Returns:
        graph.json object.

    Raises:
        FetchError: If the start node n00 is missing.

    Side effects:
        Raises FetchError if start node n00 is missing.
    """
    opaque_nodes = []
    for key, opaque_id in sorted(id_map.items(), key=lambda item: item[1]):
        neighbor_edges = {}
        stills = {}
        for facing in FACINGS:
            dest_key = edges[key][facing]
            neighbor_edges[str(facing)] = id_map[dest_key] if dest_key else None
            stills[str(facing)] = still_relpath(opaque_id, facing)
        opaque_nodes.append(
            {
                "id": opaque_id,
                "label": opaque_id,
                "edges": neighbor_edges,
                "stills": stills,
            }
        )
    start_ids = {node["id"] for node in opaque_nodes}
    if START_NODE_ID not in start_ids:
        raise FetchError("Pose graph is missing start node n00.")
    return {
        "locale_id": locale_id,
        "description": "Budget-sized still-graph. Opaque node ids; topology only.",
        "rotation_degrees": ROTATION_DEGREES,
        "start": {"node_id": START_NODE_ID, "facing": START_FACING},
        "nodes": opaque_nodes,
    }


def require_facing_keys(edges: dict[str, Any]) -> None:
    """Check that an edges object uses exactly the four cardinal string keys.

    Purpose:
        Keep emitted graphs compatible with move_forward lookups.

    Usage:
        Call from validation.

    Args:
        edges: Node edges mapping.

    Returns:
        none

    Raises:
        FetchError: If keys are missing or extra.

    Side effects:
        Raises FetchError if the facing keys are wrong.
    """
    if set(edges) != set(FACING_KEYS):
        raise FetchError("Each node must have edges keyed 0, 90, 180, and 270.")


def require_playable_pose_graph(graph: dict[str, Any]) -> None:
    """Fail when the projected pose graph cannot be walked from start.

    Purpose:
        Reject a pack whose cardinal projection left the play graph disconnected, left any node with no edges, or left start with no hop.

    Usage:
        Call after graph.json is built, and again from validate. Collision and reciprocity rules stay unchanged; this only checks the result.

    Args:
        graph: Pose-graph object with `nodes` and `start`.

    Returns:
        none

    Raises:
        FetchError: If any node is isolated, start has no edge, or the undirected play graph is disconnected.

    Side effects:
        Raises FetchError when the play graph is not walkable.
    """
    nodes = graph.get("nodes")
    if not isinstance(nodes, list) or not nodes:
        raise FetchError("Pose graph has no nodes to check for play connectivity.")
    start = graph.get("start") or {}
    start_id = start.get("node_id")
    adjacency: dict[str, set[str]] = {}
    isolated: list[str] = []
    for node in nodes:
        node_id = node.get("id")
        if not isinstance(node_id, str):
            raise FetchError("Pose graph node is missing an opaque id.")
        edges = node.get("edges") or {}
        neighbors = {dest for dest in edges.values() if dest}
        adjacency[node_id] = set()
        if not neighbors:
            isolated.append(node_id)
        for dest in neighbors:
            adjacency[node_id].add(dest)
            adjacency.setdefault(dest, set()).add(node_id)
    if isolated:
        raise FetchError(
            "Projected pose graph has isolated nodes with no edges: " + ", ".join(sorted(isolated)) + "."
        )
    if start_id not in adjacency or not adjacency[start_id]:
        raise FetchError("Start node has no pose edge.")
    seen = {start_id}
    stack = [start_id]
    while stack:
        current = stack.pop()
        for neighbor in adjacency.get(current, ()):
            if neighbor not in seen:
                seen.add(neighbor)
                stack.append(neighbor)
    if seen != set(adjacency):
        raise FetchError("Projected pose graph is not connected from start.")

"""S3: regular pose lattice snapped onto the OSM walk network."""

from __future__ import annotations

import math
from typing import Any

from perseidic.locale_fetch.bbox import AuthoringBBox
from perseidic.locale_fetch.errors import FetchError
from perseidic.locale_fetch.geo import great_circle_m, meters_per_degree
from perseidic.locale_fetch.osm_walk import undirected_walk
from perseidic.locale_fetch.pose import PoseNode
from perseidic.locale_fetch.nx_util import require_networkx
from perseidic.locale_fetch.s2 import _as_simple_undirected, _largest_component


def resolve_lattice_spacing_m(
    bbox: AuthoringBBox,
    lattice_spacing: float | None,
    lattice_nodes: int | None,
) -> tuple[float, dict[str, Any]]:
    """Turn the one supplied S3 size flag into a lattice spacing in meters.

    Purpose:
        Size the lattice from exactly one of `--lattice-spacing` or `--lattice-nodes`. No default spacing or count is invented.

    Usage:
        Call only for `--graph-mode s3` after CLI mutual-exclusion checks.

    Args:
        bbox: Authoring box used to measure width and height in meters.
        lattice_spacing: Authoring distance between lattice lines, in meters, or None.
        lattice_nodes: Target pose-node count, or None. Spacing is chosen so the lattice aims at that count before snapping.

    Returns:
        (spacing_m, notes) where notes record which flag was supplied.

    Raises:
        FetchError: If neither or both flags are set, or a value is not positive.

    Side effects:
        Raises FetchError when the size flags are missing, both present, or not positive.
    """
    if lattice_spacing is None and lattice_nodes is None:
        raise FetchError("--graph-mode s3 requires exactly one of --lattice-spacing or --lattice-nodes.")
    if lattice_spacing is not None and lattice_nodes is not None:
        raise FetchError("--lattice-spacing and --lattice-nodes are mutually exclusive.")
    mid_lat = (bbox.south + bbox.north) / 2.0
    lat_m, lon_m = meters_per_degree(mid_lat)
    height_m = (bbox.north - bbox.south) * lat_m
    width_m = (bbox.east - bbox.west) * lon_m
    if lattice_spacing is not None:
        if lattice_spacing <= 0:
            raise FetchError("--lattice-spacing must be a positive number of meters.")
        return float(lattice_spacing), {
            "size_flag": "lattice_spacing",
            "lattice_spacing_m": float(lattice_spacing),
            "bbox_height_m": height_m,
            "bbox_width_m": width_m,
        }
    if lattice_nodes is None or lattice_nodes <= 0:
        raise FetchError("--lattice-nodes must be a positive integer.")
    area_m2 = max(height_m * width_m, 1.0)
    spacing = math.sqrt(area_m2 / float(lattice_nodes))
    return spacing, {
        "size_flag": "lattice_nodes",
        "lattice_nodes": int(lattice_nodes),
        "derived_spacing_m": spacing,
        "bbox_height_m": height_m,
        "bbox_width_m": width_m,
    }


def _lattice_points(bbox: AuthoringBBox, spacing_m: float) -> list[tuple[int, int, float, float]]:
    """Lay a regular lattice over the authoring bbox.

    Purpose:
        Create candidate S3 poses in row/column order before snapping.

    Usage:
        Call with a positive spacing resolved by resolve_lattice_spacing_m from the supplied size flag.

    Args:
        bbox: Authoring box. The lattice does not grow this box.
        spacing_m: Distance between lattice lines in meters.

    Returns:
        List of (row, col, lat, lon) covering the box, including the south and west edges.

    Side effects:
        none
    """
    mid_lat = (bbox.south + bbox.north) / 2.0
    lat_m, lon_m = meters_per_degree(mid_lat)
    d_lat = spacing_m / lat_m
    d_lon = spacing_m / lon_m if lon_m else spacing_m / lat_m
    rows = max(1, int(math.floor((bbox.north - bbox.south) / d_lat)) + 1)
    cols = max(1, int(math.floor((bbox.east - bbox.west) / d_lon)) + 1)
    points = []
    for row in range(rows):
        lat = min(bbox.north, bbox.south + row * d_lat)
        for col in range(cols):
            lon = min(bbox.east, bbox.west + col * d_lon)
            points.append((row, col, lat, lon))
    return points


def _nearest_walk_node(walk: Any, lat: float, lon: float) -> str:
    """Snap a lattice point to the nearest walk node by great-circle distance.

    Purpose:
        Keep S3 poses on the OSM walk network.

    Usage:
        Call for each lattice point. Ties break by node key.

    Args:
        walk: Simple undirected walk graph with lat/lon.
        lat: Lattice latitude in degrees.
        lon: Lattice longitude in degrees.

    Returns:
        Walk node key.

    Raises:
        FetchError: If the walk graph is empty.
        KeyError: If a walk node is missing lat or lon.
        ValueError: If lat or lon cannot be converted to float.

    Side effects:
        Raises FetchError if the walk graph is empty. Raises KeyError or ValueError when a walk node is missing usable coordinates.
    """
    if walk.number_of_nodes() == 0:
        raise FetchError("Cannot snap an S3 lattice onto an empty walk network.")
    best_key = None
    best = None
    for key, data in walk.nodes(data=True):
        dist = great_circle_m(lat, lon, float(data["lat"]), float(data["lon"]))
        candidate = (dist, key)
        if best is None or candidate < best:
            best = candidate
            best_key = key
    assert best_key is not None
    return best_key


def simplify_s3(
    unsimplified_multi: Any,
    bbox: AuthoringBBox,
    lattice_spacing: float | None,
    lattice_nodes: int | None,
) -> tuple[dict[str, PoseNode], dict[str, Any]]:
    """Snap a lattice onto the walk network and connect lattice neighbors that have a walk path.

    Purpose:
        Build the optional S3 pose set. A hop is still one move_forward, even if the OSM path is longer than one block.

    Usage:
        Call from the graph stage when `--graph-mode s3`. Requires exactly one size flag.

    Args:
        unsimplified_multi: OSMnx unsimplified walk MultiDiGraph.
        bbox: Authoring box.
        lattice_spacing: Meters between lattice lines, or None.
        lattice_nodes: Target node count, or None.

    Returns:
        (pose nodes keyed by snapped OSM string id, S3 authoring notes).

    Raises:
        FetchError: If size flags are invalid or snapping cannot produce any pose.

    Side effects:
        Reads the in-memory graph. Imports osmnx and NetworkX through helpers. Raises FetchError when size flags or snapping fail.
    """
    spacing_m, notes = resolve_lattice_spacing_m(bbox, lattice_spacing, lattice_nodes)
    walk = _largest_component(_as_simple_undirected(undirected_walk(unsimplified_multi)))
    points = _lattice_points(bbox, spacing_m)
    notes["lattice_point_count"] = len(points)
    snap_map: dict[str, str] = {}
    collisions: list[dict[str, Any]] = []
    occupied: dict[str, tuple[int, int]] = {}
    lattice_index_of_node: dict[str, tuple[int, int]] = {}
    for row, col, lat, lon in points:
        snapped = _nearest_walk_node(walk, lat, lon)
        snap_map[f"{row},{col}"] = snapped
        if snapped in occupied:
            collisions.append(
                {
                    "lattice": [row, col],
                    "kept_lattice": list(occupied[snapped]),
                    "osm_node": snapped,
                }
            )
            continue
        occupied[snapped] = (row, col)
        lattice_index_of_node[snapped] = (row, col)
    if not occupied:
        raise FetchError("S3 lattice snap produced no walkable poses.")
    index_to_node = {index: node for node, index in lattice_index_of_node.items()}
    neighbor_delta = ((1, 0), (-1, 0), (0, 1), (0, -1))
    adjacency: dict[str, set[str]] = {key: set() for key in occupied}
    omitted_links: list[dict[str, Any]] = []
    for node, (row, col) in lattice_index_of_node.items():
        for d_row, d_col in neighbor_delta:
            other_index = (row + d_row, col + d_col)
            other = index_to_node.get(other_index)
            if other is None or other == node:
                continue
            nx = require_networkx()
            if nx.has_path(walk, node, other):
                adjacency[node].add(other)
            else:
                omitted_links.append({"reason": "no_walk_path", "src": node, "dst": other})
    nodes = {
        key: PoseNode(
            key=key,
            osm_id=walk.nodes[key].get("osm_id"),
            lat=float(walk.nodes[key]["lat"]),
            lon=float(walk.nodes[key]["lon"]),
            neighbors=adjacency[key],
        )
        for key in occupied
    }
    notes.update(
        {
            "node_count": len(nodes),
            "snap_map": snap_map,
            "snap_collisions": collisions,
            "omitted_links": omitted_links,
        }
    )
    return nodes, notes

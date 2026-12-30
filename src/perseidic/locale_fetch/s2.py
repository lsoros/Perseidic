"""S2: junction skeleton fitted into the inclusive 12–25 node range."""

from __future__ import annotations

import heapq
from typing import Any

from perseidic.locale_fetch.constants import S2_MAX_NODES, S2_MIN_NODES
from perseidic.locale_fetch.errors import FetchError
from perseidic.locale_fetch.geo import great_circle_m, initial_bearing_deg
from perseidic.locale_fetch.osm_walk import edge_length_m, undirected_walk
from perseidic.locale_fetch.nx_util import require_networkx
from perseidic.locale_fetch.pose import PoseNode


def _simple_length_m(graph: Any, u: str, v: str) -> float:
    """Return stored edge length, or great-circle length from node coordinates.

    Purpose:
        Keep S2 sample edges measured in meters after the graph has been converted to lat/lon attributes.

    Usage:
        Call on the simple string-key graphs used during S2 repair.

    Args:
        graph: Simple graph with optional `length` on the edge and `lat`/`lon` on nodes.
        u: First node key.
        v: Second node key.

    Returns:
        Length in meters.

    Raises:
        KeyError: If a node is missing, or lat/lon is missing when length is absent.
        ValueError: If length, lat, or lon cannot be converted to float.

    Side effects:
        Raises KeyError or ValueError when the graph is missing a needed node or coordinate.
    """
    if graph.has_edge(u, v) and "length" in graph[u][v]:
        return float(graph[u][v]["length"])
    return great_circle_m(
        float(graph.nodes[u]["lat"]),
        float(graph.nodes[u]["lon"]),
        float(graph.nodes[v]["lat"]),
        float(graph.nodes[v]["lon"]),
    )


def _largest_component(graph: Any) -> Any:
    """Keep the largest connected component of an undirected walk graph.

    Purpose:
        Drop islands that a walker cannot reach from the main street skeleton.

    Usage:
        Call after converting the osmnx extract to undirected.

    Args:
        graph: Undirected walk graph.

    Returns:
        Copy of the largest connected component.

    Raises:
        FetchError: If the graph has no nodes.

    Side effects:
        Imports NetworkX. Raises FetchError if the graph has no nodes or NetworkX is missing.
    """
    nx = require_networkx()
    if graph.number_of_nodes() == 0:
        raise FetchError("Walk graph has no nodes after extract.")
    if nx.is_connected(graph):
        return graph.copy()
    largest = max(nx.connected_components(graph), key=len)
    return graph.subgraph(largest).copy()


def _as_simple_undirected(graph: Any) -> Any:
    """Collapse a MultiGraph to a simple undirected graph, keeping the shortest parallel length.

    Purpose:
        Give S2 a simple adjacency structure for merge, sample, and connectivity checks.

    Usage:
        Call on the undirected osmnx extract.

    Args:
        graph: Undirected walk MultiGraph or Graph.

    Returns:
        networkx.Graph with lat, lon, osm_id, and edge length.

    Side effects:
        Imports NetworkX. Raises FetchError if NetworkX is missing.
    """
    nx = require_networkx()
    simple = nx.Graph()
    for node_id, data in graph.nodes(data=True):
        simple.add_node(
            str(node_id),
            lat=float(data["y"]),
            lon=float(data["x"]),
            osm_id=int(node_id) if str(node_id).isdigit() or isinstance(node_id, int) else None,
        )
    for u, v in graph.edges():
        if u == v:
            continue
        length = edge_length_m(graph, u, v)
        su, sv = str(u), str(v)
        if simple.has_edge(su, sv):
            simple[su][sv]["length"] = min(simple[su][sv]["length"], length)
        else:
            simple.add_edge(su, sv, length=length)
    return simple


def _degree(graph: Any, node: str) -> int:
    """Return undirected degree.

    Purpose:
        Distinguish junctions, corridor samples, and termini during S2 repair.

    Usage:
        Call on the simple pose graph.

    Args:
        graph: Simple undirected graph.
        node: Node key.

    Returns:
        Neighbor count.

    Raises:
        Exception: NetworkX raises if `node` is missing.

    Side effects:
        Raises if NetworkX cannot compute degree for `node`.
    """
    return int(graph.degree(node))


def _contract_keep(graph: Any, keep: str, drop: str) -> None:
    """Merge `drop` into `keep` and reconnect `drop`'s neighbors to `keep`.

    Purpose:
        Reduce node count while keeping the walk connected.

    Usage:
        Call only when `keep` and `drop` are adjacent. `keep` retains its coordinates.

    Args:
        graph: Simple undirected pose graph, mutated in place.
        keep: Surviving node key.
        drop: Node key removed after the merge.

    Returns:
        none

    Side effects:
        Mutates `graph` by adding edges and removing `drop`.
    """
    for neighbor in list(graph.neighbors(drop)):
        if neighbor == keep:
            continue
        length = graph[drop][neighbor]["length"]
        if graph.has_edge(keep, neighbor):
            graph[keep][neighbor]["length"] = min(graph[keep][neighbor]["length"], length)
        else:
            graph.add_edge(keep, neighbor, length=length)
    graph.remove_node(drop)


def _stub_nodes(graph: Any) -> list[str]:
    """Return degree-1 walk stubs, shortest stub first.

    Purpose:
        Find dead-end poses that do not block a corridor, so S2 can absorb them before merging junctions.

    Usage:
        Call during S2 fit. Ranking is stub length, then node key.

    Args:
        graph: Simple undirected pose graph.

    Returns:
        Degree-1 node keys in absorb order.

    Raises:
        KeyError: If a stub edge is missing `length`.
        Exception: If NetworkX cannot compute degree or neighbors.

    Side effects:
        Raises KeyError or a NetworkX error when the graph is missing a stub edge length.
    """
    stubs = [node for node in graph.nodes if _degree(graph, node) == 1]
    stubs.sort(
        key=lambda node: (
            graph[node][next(iter(graph.neighbors(node)))]["length"],
            node,
        )
    )
    return stubs


def _absorb_stub(graph: Any, drop: str) -> dict[str, Any]:
    """Absorb one degree-1 stub into its only neighbor.

    Purpose:
        Remove a dead-end pose while keeping the neighboring junction as the corridor blocker.

    Usage:
        Call only when `drop` has degree 1.

    Args:
        graph: Simple undirected pose graph, mutated in place.
        drop: Degree-1 node key to absorb.

    Returns:
        Authoring note with action `absorb_stub`.

    Raises:
        FetchError: If `drop` is not a stub or the absorb disconnects the walk skeleton.

    Side effects:
        Mutates `graph` through `_contract_keep`. Raises FetchError when the node is not a stub or connectivity is lost.
    """
    neighbors = list(graph.neighbors(drop))
    if len(neighbors) != 1:
        raise FetchError("S2 stub absorb requires a degree-1 node.")
    keep = neighbors[0]
    note = {
        "action": "absorb_stub",
        "kept": keep,
        "dropped": drop,
        "length_m": graph[drop][keep]["length"],
    }
    _contract_keep(graph, keep, drop)
    nx = require_networkx()
    if graph.number_of_nodes() and not nx.is_connected(graph):
        raise FetchError("S2 stub absorb disconnected the walk skeleton.")
    return note


def _absorb_stubs_above_min(graph: Any) -> list[dict[str, Any]]:
    """Absorb degree-1 stubs while the pose count stays above the S2 minimum.

    Purpose:
        Prefer junction survivors that block corridors, without dropping the graph below 12 nodes.

    Usage:
        Call before and after the above-max fit. Stop when no stub remains or the next absorb would leave fewer than 12 nodes.

    Args:
        graph: Simple undirected pose graph, mutated in place.

    Returns:
        Absorb notes for authoring.json.

    Raises:
        FetchError: If an absorb disconnects the walk skeleton.

    Side effects:
        Mutates `graph`. Raises FetchError if connectivity is lost.
    """
    notes: list[dict[str, Any]] = []
    while graph.number_of_nodes() > S2_MIN_NODES:
        stubs = _stub_nodes(graph)
        if not stubs:
            break
        notes.append(_absorb_stub(graph, stubs[0]))
    return notes


def _repair_above_max(graph: Any) -> list[dict[str, Any]]:
    """Absorb stubs, drop corridor samples, then merge junctions until the count is at most 25.

    Purpose:
        Fit an oversized street skeleton into the approved S2 maximum while keeping junctions that block corridors.

    Usage:
        Call when the simplified walk graph has more than S2_MAX_NODES nodes. Junction merges run only after stubs and corridor samples are gone.

    Args:
        graph: Simple undirected pose graph, mutated in place.

    Returns:
        Repair notes for authoring.json.

    Raises:
        FetchError: If a stub absorb or merge disconnects the walk skeleton.

    Side effects:
        Mutates `graph`. Raises FetchError if connectivity is lost.
    """
    notes: list[dict[str, Any]] = []
    while graph.number_of_nodes() > S2_MAX_NODES:
        stubs = _stub_nodes(graph)
        if stubs:
            notes.append(_absorb_stub(graph, stubs[0]))
            continue
        corridor = [node for node in graph.nodes if _degree(graph, node) == 2]
        if corridor:
            # Lowest-value corridor sample: shortest incident length sum, then key.
            corridor.sort(
                key=lambda node: (
                    sum(graph[node][nbr]["length"] for nbr in graph.neighbors(node)),
                    node,
                )
            )
            drop = corridor[0]
            keep = sorted(graph.neighbors(drop), key=lambda nbr: (graph.nodes[nbr]["osm_id"] or 0, nbr))[0]
            notes.append({"action": "drop_corridor", "kept": keep, "dropped": drop})
            _contract_keep(graph, keep, drop)
            continue
        closest = None
        for u, v, data in graph.edges(data=True):
            candidate = (data["length"], min(u, v), max(u, v), u, v)
            if closest is None or candidate < closest:
                closest = candidate
        if closest is None:
            break
        _, _, _, u, v = closest
        keep, drop = (u, v) if (_degree(graph, u), u) >= (_degree(graph, v), v) else (v, u)
        notes.append({"action": "merge_closest", "kept": keep, "dropped": drop, "length_m": closest[0]})
        _contract_keep(graph, keep, drop)
        nx = require_networkx()
        if not nx.is_connected(graph):
            raise FetchError("S2 merge disconnected the walk skeleton.")
    return notes


def _interstitial_candidates(unsimplified: Any, pose: Any, u: str, v: str) -> list[str]:
    """Find unsimplified walk nodes that sit on a path between two pose nodes and are not yet poses.

    Purpose:
        Supply real OSM geometry points for S2 corridor sampling.

    Usage:
        Call when the pose count is below 12. Do not invent off-network coordinates.

    Args:
        unsimplified: Undirected unsimplified walk graph with string node keys.
        pose: Current simple pose graph.
        u: Pose node key.
        v: Neighbor pose node key.

    Returns:
        Candidate unsimplified node keys, excluding current pose nodes.

    Side effects:
        Imports NetworkX. Raises FetchError if NetworkX is missing.
    """
    nx = require_networkx()
    if u not in unsimplified or v not in unsimplified:
        return []
    try:
        path = nx.shortest_path(unsimplified, u, v, weight="length")
    except (nx.NetworkXNoPath, nx.NodeNotFound):
        return []
    pose_keys = set(pose.nodes)
    return [node for node in path[1:-1] if node not in pose_keys]


def _repair_below_min(pose: Any, unsimplified: Any) -> list[dict[str, Any]]:
    """Insert OSM geometry samples on the longest remaining links until the count reaches 12.

    Purpose:
        Grow an undersized intersection skeleton without leaving the walk network.

    Usage:
        Call when the pose graph has fewer than S2_MIN_NODES nodes.

    Args:
        pose: Simple undirected pose graph, mutated in place.
        unsimplified: Undirected unsimplified walk graph with matching node keys and coordinates.

    Returns:
        Sample notes for authoring.json.

    Side effects:
        Mutates `pose`.
    """
    notes: list[dict[str, Any]] = []
    while pose.number_of_nodes() < S2_MIN_NODES:
        ranked_edges = sorted(
            pose.edges(data=True),
            key=lambda item: (-item[2]["length"], item[0], item[1]),
        )
        inserted = False
        for u, v, data in ranked_edges:
            candidates = _interstitial_candidates(unsimplified, pose, u, v)
            if not candidates:
                continue
            # Prefer the interstitial node nearest the link midpoint by path index.
            mid = candidates[len(candidates) // 2]
            lat, lon, osm_id = (
                unsimplified.nodes[mid]["lat"],
                unsimplified.nodes[mid]["lon"],
                unsimplified.nodes[mid]["osm_id"],
            )
            pose.add_node(mid, lat=lat, lon=lon, osm_id=osm_id)
            pose.remove_edge(u, v)
            pose.add_edge(u, mid, length=_simple_length_m(unsimplified, u, mid) if mid in unsimplified else data["length"] / 2.0)
            pose.add_edge(mid, v, length=_simple_length_m(unsimplified, mid, v) if mid in unsimplified else data["length"] / 2.0)
            notes.append({"action": "insert_corridor_sample", "node": mid, "from": u, "to": v})
            inserted = True
            break
        if not inserted:
            break
    return notes


def _path_from_prev(prev: dict[str, str | None], start: str, end: str) -> list[str]:
    """Rebuild a walk path from a predecessor map.

    Purpose:
        Recover the node sequence used for a consecutive-survivor hop after shortest-path search.

    Usage:
        Call only when `end` was reached from `start` in that search.

    Args:
        prev: Predecessor of each visited walk node. The start maps to None.
        start: Survivor key where the search began.
        end: Survivor key reached by the search.

    Returns:
        Walk node keys from `start` through `end`.

    Raises:
        KeyError: If a visited node is missing from `prev`.

    Side effects:
        Raises KeyError when `prev` is missing a node on the path.
    """
    path = [end]
    current: str | None = end
    while current != start:
        current = prev[current]
        if current is None:
            break
        path.append(current)
    path.reverse()
    return path


def _departure_heading_deg(walk: Any, path: list[str]) -> float | None:
    """Return the compass heading of the first non-coincident hop on a walk path.

    Purpose:
        Give cardinal projection a local street heading instead of a crow-flies shortcut between surviving poses.

    Usage:
        Call with the unsimplified walk path from one survivor to the next. Skip hops whose coordinates match the origin.

    Args:
        walk: Unsimplified undirected walk graph with lat/lon on nodes.
        path: Node keys from the origin survivor toward the neighbor survivor.

    Returns:
        Departure heading in degrees clockwise from north, or None when every hop is coincident with the origin.

    Raises:
        IndexError: If `path` is empty.
        KeyError: If a path node or its lat/lon is missing.
        ValueError: If lat or lon cannot be converted to float.

    Side effects:
        Raises IndexError, KeyError, or ValueError when the path or walk coordinates cannot be read.
    """
    origin = walk.nodes[path[0]]
    origin_lat = float(origin["lat"])
    origin_lon = float(origin["lon"])
    for key in path[1:]:
        hop = walk.nodes[key]
        hop_lat = float(hop["lat"])
        hop_lon = float(hop["lon"])
        if hop_lat == origin_lat and hop_lon == origin_lon:
            continue
        return initial_bearing_deg(origin_lat, origin_lon, hop_lat, hop_lon)
    return None


def _rebuild_consecutive_adjacency(walk: Any, survivors: dict[str, PoseNode]) -> None:
    """Replace contracted neighbors with consecutive survivors on the unsimplified walk graph.

    Purpose:
        Keep two surviving poses adjacent only when a walk path joins them with no other surviving pose in between, and store the local departure heading of that path.

    Usage:
        Call after S2 has fitted the node count. Do not use the contracted merge graph for play neighbors.

    Args:
        walk: Unsimplified undirected walk graph whose keys include every survivor.
        survivors: Surviving pose nodes, mutated in place.

    Returns:
        none

    Raises:
        FetchError: If a survivor is missing from the walk graph, or the rebuilt graph is disconnected.

    Side effects:
        Mutates each survivor's neighbors, neighbor_heading_deg, and neighbor_walk_m. Imports NetworkX. Raises FetchError when rebuild cannot keep a connected local walk graph.
    """
    survivor_keys = set(survivors)
    for key in survivor_keys:
        if key not in walk:
            raise FetchError("An S2 survivor is missing from the unsimplified walk graph.")
        survivors[key].neighbors = set()
        survivors[key].neighbor_heading_deg = {}
        survivors[key].neighbor_walk_m = {}

    for start in sorted(survivor_keys):
        dist = {start: 0.0}
        prev: dict[str, str | None] = {start: None}
        heap: list[tuple[float, str]] = [(0.0, start)]
        found: dict[str, tuple[float, list[str]]] = {}
        while heap:
            current_dist, node = heapq.heappop(heap)
            if current_dist > dist.get(node, current_dist):
                continue
            if node != start and node in survivor_keys:
                found[node] = (current_dist, _path_from_prev(prev, start, node))
                # Other survivors are path barriers, so this search does not walk through them.
                continue
            for neighbor in walk.neighbors(node):
                neighbor_key = str(neighbor)
                step = _simple_length_m(walk, node, neighbor_key)
                candidate = current_dist + step
                if candidate < dist.get(neighbor_key, float("inf")):
                    dist[neighbor_key] = candidate
                    prev[neighbor_key] = node
                    heapq.heappush(heap, (candidate, neighbor_key))
        for dest, (walk_m, path) in found.items():
            heading = _departure_heading_deg(walk, path)
            if heading is None:
                continue
            survivors[start].neighbors.add(dest)
            survivors[start].neighbor_heading_deg[dest] = heading
            survivors[start].neighbor_walk_m[dest] = walk_m

    nx = require_networkx()
    graph = nx.Graph()
    graph.add_nodes_from(survivor_keys)
    for key, node in survivors.items():
        for dest in node.neighbors:
            graph.add_edge(key, dest)
    if graph.number_of_nodes() and not nx.is_connected(graph):
        raise FetchError("S2 consecutive-survivor walk graph is not connected.")


def _string_unsimplified(graph: Any) -> Any:
    """Copy an unsimplified undirected extract with string node keys.

    Purpose:
        Align unsimplified OSM ids with the simple pose graph keys.

    Usage:
        Call before S2 sampling.

    Args:
        graph: Undirected unsimplified walk graph.

    Returns:
        Simple undirected graph with lat, lon, osm_id, and length.

    Side effects:
        Delegates to `_as_simple_undirected`, which imports NetworkX.
    """
    return _as_simple_undirected(graph)


def simplify_s2(unsimplified_multi: Any, simplified_multi: Any) -> tuple[dict[str, PoseNode], dict[str, Any]]:
    """Build the S2 pose-node set from the walk extracts.

    Purpose:
        Keep a connected street skeleton, fit it into 12–25 mostly junction nodes, then rebuild neighbors as consecutive survivors on the unsimplified walk graph.

    Usage:
        Call from the graph stage when `--graph-mode` is s2, or when mst needs the same junction-first survivors.

    Args:
        unsimplified_multi: OSMnx unsimplified walk MultiDiGraph.
        simplified_multi: OSMnx simplified walk MultiDiGraph.

    Returns:
        (pose nodes keyed by OSM string id with local walk neighbors and headings, S2 authoring notes).

    Raises:
        FetchError: If repair cannot land in 12–25 nodes, or the rebuilt walk graph is disconnected. The count message includes the actual count.

    Side effects:
        Reads the in-memory graphs. Imports osmnx and NetworkX through helpers. Raises FetchError when the node count stays outside 12–25, a survivor is missing from the walk graph, or either the fitted skeleton or the rebuilt consecutive-survivor graph is disconnected.
    """
    unsimplified = _largest_component(_string_unsimplified(undirected_walk(unsimplified_multi)))
    skeleton = _largest_component(_as_simple_undirected(undirected_walk(simplified_multi)))
    notes: dict[str, Any] = {
        "range": [S2_MIN_NODES, S2_MAX_NODES],
        "skeleton_count": skeleton.number_of_nodes(),
        "repairs": [],
    }
    notes["repairs"].extend(_absorb_stubs_above_min(skeleton))
    if skeleton.number_of_nodes() > S2_MAX_NODES:
        notes["repairs"].extend(_repair_above_max(skeleton))
    notes["repairs"].extend(_absorb_stubs_above_min(skeleton))
    if skeleton.number_of_nodes() < S2_MIN_NODES:
        notes["repairs"].extend(_repair_below_min(skeleton, unsimplified))
    count = skeleton.number_of_nodes()
    notes["node_count"] = count
    if count < S2_MIN_NODES or count > S2_MAX_NODES:
        raise FetchError(
            f"S2 node count {count} is outside the inclusive range {S2_MIN_NODES}–{S2_MAX_NODES}. "
            "Change the --bbox you pass; fetch does not grow the box."
        )
    nx = require_networkx()
    if not nx.is_connected(skeleton):
        raise FetchError("S2 pose graph is not connected.")
    nodes: dict[str, PoseNode] = {}
    for key, data in skeleton.nodes(data=True):
        nodes[key] = PoseNode(
            key=key,
            osm_id=data.get("osm_id"),
            lat=float(data["lat"]),
            lon=float(data["lon"]),
            neighbors=set(),
        )
    _rebuild_consecutive_adjacency(unsimplified, nodes)
    notes["adjacency"] = "consecutive_unsimplified_survivors"
    return nodes, notes

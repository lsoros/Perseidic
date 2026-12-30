"""Offline checks that a locale pack matches the still-graph loader contract."""

from __future__ import annotations

import json
import re
from pathlib import Path

from PIL import Image

from perseidic.credits import ATTRIBUTION_FILE, CREDITS_FILE, SOURCE_LOGOS, read_credits
from perseidic.locale_fetch.attribution import build_credits, render_attribution
from perseidic.locale_fetch.constants import FACING_KEYS, ROTATION_DEGREES, S2_MAX_NODES, S2_MIN_NODES
from perseidic.locale_fetch.errors import FetchError
from perseidic.locale_fetch.io_pack import read_json
from perseidic.locale_fetch.pose import require_playable_pose_graph
from perseidic.protocol import frame_format_for


def json_without_secrets(graph: dict) -> str:
    """Serialize graph.json for leak checks.

    Purpose:
        Give validate a stable string view of the play graph.

    Usage:
        Call when checking that authoring-only fields stayed out of graph.json.

    Args:
        graph: Parsed graph.json object.

    Returns:
        Compact JSON text.

    Raises:
        TypeError: If `graph` is not JSON-serializable.

    Side effects:
        Raises TypeError when json.dumps cannot serialize `graph`.
    """
    return json.dumps(graph, sort_keys=True)

OPAQUE_ID = re.compile(r"^n\d+$")


def _require(condition: bool, message: str) -> None:
    """Raise FetchError when a validation predicate is false.

    Purpose:
        Keep validate failures uniform.

    Usage:
        Call for each pack rule.

    Args:
        condition: True when the rule holds.
        message: Failure text. Must not include secrets.

    Returns:
        none

    Raises:
        FetchError: If `condition` is false.

    Side effects:
        Raises FetchError when `condition` is false.
    """
    if not condition:
        raise FetchError(message)


def _validate_credits(locale_dir: Path, paths: list[str], authoring: dict, attribution: str) -> None:
    """Fail unless every still is credited and the credits files are current.

    Purpose:
        Catch packs whose credits are missing, incomplete, or left over from an earlier fetch.

    Usage:
        Called by validate_pack after the graph and authoring data agree.

    Args:
        locale_dir: Pack directory.
        paths: Pack-relative still paths named by graph.json.
        authoring: Parsed authoring.json.
        attribution: Text of DATA_ATTRIBUTION.md.

    Returns:
        none

    Raises:
        FetchError: If credits.json is missing or invalid, a still has no credit, authoring.json cannot produce credits, either credits file is out of date, or a source logo is missing.

    Side effects:
        Reads credits.json and checks that logo files exist. Raises FetchError when a check fails.
    """
    rerun = "Run the attribution stage again."
    try:
        credits = read_credits(locale_dir)
    except (OSError, ValueError) as exc:
        raise FetchError(f"{CREDITS_FILE} could not be read: {exc}. {rerun}") from exc
    if credits is None:
        raise FetchError(f"{CREDITS_FILE} is missing. {rerun}")
    for path in paths:
        _require(path in credits.images, f"{CREDITS_FILE} has no credit for {path}. {rerun}")
    _require(credits == build_credits(authoring), f"{CREDITS_FILE} disagrees with authoring.json. {rerun}")
    _require(attribution == render_attribution(credits), f"{ATTRIBUTION_FILE} disagrees with {CREDITS_FILE}. {rerun}")
    for source in credits.sources.values():
        if source.logo:
            logo = SOURCE_LOGOS[source.logo].name
            _require((locale_dir / logo).is_file(), f"{logo} is missing. {rerun}")


def validate_pack(locale_dir: Path) -> None:
    """Fail unless the pack is playable offline by the current still-graph loader.

    Purpose:
        Check pose schema, opaque ids, JPEG or PNG stills whose contents match their suffix, current credits for every still, authoring agreement, the inclusive 12–25 node-count range for mst and s2, and that the pose graph is walkable from start.

    Usage:
        Call after graph, stills, and attribution. A missing still fails this check; play also fails when a named pack still is missing.

    Args:
        locale_dir: Pack directory.

    Returns:
        none

    Raises:
        FetchError: If any contract check fails, including a missing pack file.
        json.JSONDecodeError: If graph.json or authoring.json is not valid JSON.

    Side effects:
        Reads graph.json, authoring.json, DATA_ATTRIBUTION.md, credits.json, and still files. Raises FetchError when a contract check fails, including a disconnected play graph, an isolated node, a start with no edge, or a missing JSON file. json.loads can raise JSONDecodeError.
    """
    graph = read_json(locale_dir / "graph.json")
    authoring = read_json(locale_dir / "authoring.json")
    attribution_path = locale_dir / ATTRIBUTION_FILE
    _require(attribution_path.is_file(), "DATA_ATTRIBUTION.md is missing.")
    attribution = attribution_path.read_text(encoding="utf-8")
    # Generated credits may legitimately contain the word, for example in a username.
    if not (locale_dir / CREDITS_FILE).is_file():
        _require("placeholder" not in attribution.lower(), "DATA_ATTRIBUTION.md still describes placeholder assets.")
    _require(graph.get("rotation_degrees") == ROTATION_DEGREES, "rotation_degrees must be 90.")
    nodes = graph.get("nodes")
    _require(isinstance(nodes, list) and nodes, "graph.json must contain a non-empty nodes list.")
    ids = []
    for node in nodes:
        node_id = node.get("id")
        _require(isinstance(node_id, str) and OPAQUE_ID.match(node_id) is not None, f"Node id {node_id!r} is not opaque.")
        _require(node.get("label") == node_id, f"Node {node_id} label must equal its opaque id.")
        edges = node.get("edges") or {}
        stills = node.get("stills") or {}
        _require(set(edges) == set(FACING_KEYS), f"Node {node_id} edges must use keys 0, 90, 180, 270.")
        _require(set(stills) == set(FACING_KEYS), f"Node {node_id} stills must use keys 0, 90, 180, 270.")
        ids.append(node_id)
        for facing in FACING_KEYS:
            neighbor = edges[facing]
            _require(
                neighbor is None or neighbor in {n.get("id") for n in nodes},
                f"Node {node_id} facing {facing} points at a missing neighbor.",
            )
            rel = stills[facing]
            expected = frame_format_for(rel) if isinstance(rel, str) else ""
            _require(bool(expected), f"Node {node_id} facing {facing} still path must be a JPEG or PNG.")
            still_path = locale_dir / rel
            _require(still_path.is_file(), f"Missing still {rel}.")
            try:
                with Image.open(still_path) as image:
                    actual = (image.format or "").lower()
                    # Pillow reports some camera JPEGs with extra embedded frames as MPO.
                    if actual == "mpo":
                        actual = "jpeg"
                    _require(actual == expected, f"Still {rel} is not a {expected.upper()}.")
            except FetchError:
                raise
            except Exception as exc:
                raise FetchError(f"Still {rel} could not be read as an image.") from exc
    start = graph.get("start") or {}
    _require(start.get("node_id") in ids, "start.node_id must name a graph node.")
    _require(start.get("facing") in (0, 90, 180, 270), "start.facing must be a cardinal facing.")
    require_playable_pose_graph(graph)
    authoring_nodes = {node.get("id"): node for node in authoring.get("nodes", [])}
    _require(set(authoring_nodes) == set(ids), "authoring.json node ids disagree with graph.json.")
    for node in nodes:
        authored = authoring_nodes[node["id"]]
        _require("lat" in authored and "lon" in authored, f"authoring.json is missing lat/lon for {node['id']}.")
        for facing in FACING_KEYS:
            slot = (authoring.get("stills") or {}).get(f"{node['id']}_{facing}")
            _require(isinstance(slot, dict), f"authoring.json is missing still slot {node['id']}_{facing}.")
            _require(slot.get("still_path") == node["stills"][facing], f"authoring.json still path disagrees for {node['id']}_{facing}.")
    mode = authoring.get("graph_mode")
    _require(mode in ("mst", "s2", "s3"), "authoring.json graph_mode must be mst, s2, or s3.")
    if mode in ("mst", "s2"):
        count = len(nodes)
        _require(
            S2_MIN_NODES <= count <= S2_MAX_NODES,
            f"{mode} node count {count} is outside {S2_MIN_NODES}–{S2_MAX_NODES}.",
        )
    graph_text = json_without_secrets(graph)
    _require("osm_id" not in graph_text, "graph.json must not contain OSM ids.")
    _require('"lat"' not in graph_text and '"lon"' not in graph_text, "graph.json must not contain lat/lon.")
    _validate_credits(
        locale_dir, [node["stills"][facing] for node in nodes for facing in FACING_KEYS], authoring, attribution
    )

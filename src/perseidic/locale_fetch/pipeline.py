"""Stage orchestration for locale pack authoring."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

from perseidic.locale_fetch.attribution import write_attribution
from perseidic.locale_fetch.bbox import AuthoringBBox, parse_bbox
from perseidic.locale_fetch.constants import GRAPH_MODES, STAGES
from perseidic.locale_fetch.errors import FetchError
from perseidic.locale_fetch.io_pack import write_json
from perseidic.locale_fetch.geo import initial_bearing_deg
from perseidic.locale_fetch.pose import (
    assign_opaque_ids,
    build_graph_json,
    project_cardinal_edges,
    require_playable_pose_graph,
)


def validate_cli_flags(
    *,
    stage: str,
    graph_mode: str,
    lattice_spacing: float | None,
    lattice_nodes: int | None,
    bbox_text: str,
) -> AuthoringBBox | None:
    """Check stage, mode, lattice flags, and bbox before any download.

    Purpose:
        Enforce a known graph mode, S3 size-flag rules, and a required bbox for graph and stills.

    Usage:
        Call from the CLI before running a stage.

    Args:
        stage: One of graph, stills, attribution, validate, all.
        graph_mode: mst, s2, or s3.
        lattice_spacing: Optional S3 spacing in meters.
        lattice_nodes: Optional S3 target count.
        bbox_text: Raw `--bbox` string.

    Returns:
        Parsed bbox when the stage needs it, else None for attribution/validate if bbox was omitted.

    Raises:
        FetchError: If a flag combination is illegal.

    Side effects:
        Raises FetchError when a flag combination is illegal. parse_bbox may also raise FetchError.
    """
    if stage not in STAGES:
        raise FetchError(f"Unknown --stage {stage!r}.")
    if graph_mode not in GRAPH_MODES:
        raise FetchError("graph mode must be mst, s2, or s3.")
    if graph_mode in {"mst", "s2"} and (lattice_spacing is not None or lattice_nodes is not None):
        raise FetchError(f"{graph_mode} rejects --lattice-spacing and --lattice-nodes.")
    if graph_mode == "s3" and stage in {"graph", "all"}:
        if lattice_spacing is None and lattice_nodes is None:
            raise FetchError("--graph-mode s3 requires exactly one of --lattice-spacing or --lattice-nodes.")
        if lattice_spacing is not None and lattice_nodes is not None:
            raise FetchError("--lattice-spacing and --lattice-nodes are mutually exclusive.")
    needs_bbox = stage in {"graph", "stills", "all"}
    if needs_bbox:
        return parse_bbox(bbox_text)
    if bbox_text.strip():
        return parse_bbox(bbox_text)
    return None


def run_graph_stage(
    *,
    locale_id: str,
    locale_dir: Path,
    bbox: AuthoringBBox,
    graph_mode: str,
    lattice_spacing: float | None,
    lattice_nodes: int | None,
) -> dict[str, Any]:
    """Extract the walk network, build mst, S2, or S3 poses, and write graph.json plus authoring.json.

    Purpose:
        Build the pose graph for one pack. Street names stay out of graph.json.

    Usage:
        Call when `--stage` is graph or all. Does not need a Mapillary token.

    Args:
        locale_id: Locale identifier written into graph.json.
        locale_dir: Output pack directory.
        bbox: Required authoring box.
        graph_mode: mst, s2, or s3.
        lattice_spacing: S3 spacing in meters, or None.
        lattice_nodes: S3 target count, or None.

    Returns:
        The authoring.json object that was written.

    Raises:
        FetchError: If extract or simplification fails, or the projected pose graph is not playable.

    Side effects:
        Network I/O through osmnx. Writes raw GraphML, cache, graph.json, and authoring.json. Prints the node count. Raises FetchError if extract or simplification fails, or if the projected graph is disconnected, has an isolated node, or leaves start with no edge. A failed playability check writes neither graph.json nor authoring.json.
    """
    from perseidic.locale_fetch.mst import facing_aware_kruskal
    from perseidic.locale_fetch.osm_walk import download_walk_graphs
    from perseidic.locale_fetch.s2 import simplify_s2
    from perseidic.locale_fetch.s3 import simplify_s3

    locale_dir.mkdir(parents=True, exist_ok=True)
    raw_dir = locale_dir / "raw"
    cache_dir = locale_dir / "cache"
    unsimplified, simplified, osmnx_version = download_walk_graphs(bbox, raw_dir, cache_dir)
    mst_notes = None
    if graph_mode == "s3":
        nodes, mode_notes = simplify_s3(unsimplified, bbox, lattice_spacing, lattice_nodes)
        size_record = {
            "lattice_spacing": lattice_spacing,
            "lattice_nodes": lattice_nodes,
        }
    else:
        nodes, mode_notes = simplify_s2(unsimplified, simplified)
        size_record = None
    id_map = assign_opaque_ids(nodes)
    if graph_mode == "mst":
        edges, omissions, mst_notes = facing_aware_kruskal(nodes)
    else:
        edges, omissions = project_cardinal_edges(nodes)
    graph = build_graph_json(locale_id, nodes, id_map, edges)
    require_playable_pose_graph(graph)
    write_json(locale_dir / "graph.json", graph)
    authoring_nodes = []
    bearings = []
    for key, opaque_id in id_map.items():
        node = nodes[key]
        authoring_nodes.append(
            {
                "id": opaque_id,
                "lat": node.lat,
                "lon": node.lon,
                "osm_id": node.osm_id,
                "source_key": key,
            }
        )
        for facing, dest_key in edges[key].items():
            if dest_key is None:
                continue
            dest = nodes[dest_key]
            local_heading = node.neighbor_heading_deg.get(dest_key)
            bearings.append(
                {
                    "src": opaque_id,
                    "dst": id_map[dest_key],
                    "facing": facing,
                    "bearing_deg": (
                        local_heading
                        if local_heading is not None
                        else initial_bearing_deg(node.lat, node.lon, dest.lat, dest.lon)
                    ),
                    "src_lat": node.lat,
                    "src_lon": node.lon,
                    "dst_lat": dest.lat,
                    "dst_lon": dest.lon,
                }
            )
    authoring = {
        "bbox": {
            "cli": list(bbox.cli_tuple()),
            "osmnx": list(bbox.osmnx_tuple()),
            "mapillary": bbox.mapillary_dict(),
        },
        "graph_mode": graph_mode,
        "osmnx_version": osmnx_version,
        "network_filter": "walk",
        "osm_extract_date": date.today().isoformat(),
        "s2": mode_notes if graph_mode in {"s2", "mst"} else None,
        "mst": mst_notes if graph_mode == "mst" else None,
        "s3": {**mode_notes, "supplied_size": size_record} if graph_mode == "s3" else None,
        "node_count": len(nodes),
        "nodes": sorted(authoring_nodes, key=lambda item: item["id"]),
        "bearings": bearings,
        "omitted_links": omissions,
        "stills": {},
    }
    write_json(locale_dir / "authoring.json", authoring)
    print(f"wrote graph with {len(nodes)} nodes")
    return authoring


def run_stage(
    *,
    stage: str,
    locale_id: str,
    locale_dir: Path,
    bbox_text: str,
    graph_mode: str | None,
    lattice_spacing: float | None,
    lattice_nodes: int | None,
    config_path: Path | None = None,
    still_ring_width_m: float | None = None,
    still_max_distance_m: float | None = None,
    still_max_size_px: int | None = None,
) -> None:
    """Run one fetch stage or the full graph → stills → attribution → validate sequence.

    Purpose:
        Provide the staged authoring CLI the design selected around osmnx and the Mapillary SDK.

    Usage:
        Call from `scripts/fetch_locale.py` after argparse. Play never calls this.

    Args:
        stage: graph, stills, attribution, validate, or all.
        locale_id: Locale identifier.
        locale_dir: Output pack directory.
        bbox_text: Raw `--bbox` value.
        graph_mode: Explicit CLI mode, or None when `--graph-mode` was omitted.
        lattice_spacing: Optional S3 spacing in meters.
        lattice_nodes: Optional S3 target count.
        config_path: Optional `--config` path. The command line wins for any setting both give.
        still_ring_width_m: Optional still search ring width in meters. Checked on every stage, used only by stills and all.
        still_max_distance_m: Optional outer limit of the still search in meters. Checked on every stage, used only by stills and all.
        still_max_size_px: Optional cap on the longer side of saved stills in pixels. Checked on every stage, used only by stills and all.

    Returns:
        none

    Raises:
        FetchError: If flag checks, config settings, or any requested stage fails.

    Side effects:
        May download OSM and Mapillary data, write pack files, and print progress. Never logs the token. Raises FetchError when a stage fails.
    """
    from perseidic.locale_fetch.fetch_config import (
        resolve_graph_mode,
        resolve_still_max_size,
        resolve_still_search,
    )

    resolved_mode = resolve_graph_mode(cli_mode=graph_mode, config_path=config_path)
    still_search = resolve_still_search(
        cli_ring_width_m=still_ring_width_m,
        cli_max_distance_m=still_max_distance_m,
        config_path=config_path,
    )
    still_max_size = resolve_still_max_size(cli_max_size_px=still_max_size_px, config_path=config_path)
    bbox = validate_cli_flags(
        stage=stage,
        graph_mode=resolved_mode,
        lattice_spacing=lattice_spacing,
        lattice_nodes=lattice_nodes,
        bbox_text=bbox_text,
    )
    if stage in {"graph", "all"}:
        if bbox is None:
            raise FetchError("--bbox is required for the graph stage.")
        run_graph_stage(
            locale_id=locale_id,
            locale_dir=locale_dir,
            bbox=bbox,
            graph_mode=resolved_mode,
            lattice_spacing=lattice_spacing,
            lattice_nodes=lattice_nodes,
        )
    if stage in {"stills", "all"}:
        if bbox is None:
            raise FetchError("--bbox is required for the stills stage.")
        from perseidic.locale_fetch.stills import fetch_stills

        fetch_stills(locale_dir, bbox, still_search, still_max_size)
    if stage in {"attribution", "all"}:
        write_attribution(locale_dir)
        print("wrote credits.json and DATA_ATTRIBUTION.md")
    if stage in {"validate", "all"}:
        from perseidic.locale_fetch.validate import validate_pack

        validate_pack(locale_dir)
        print("validation passed")

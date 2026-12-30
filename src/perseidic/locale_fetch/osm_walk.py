"""Download and cache the OSMnx walk network for an authoring bbox."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from perseidic.locale_fetch.bbox import AuthoringBBox
from perseidic.locale_fetch.constants import WALK_NETWORK_TYPE
from perseidic.locale_fetch.errors import FetchError


def require_osmnx() -> Any:
    """Import osmnx or fail with the fetch-extra install hint.

    Purpose:
        Keep osmnx out of the default play install while giving a clear authoring error.

    Usage:
        Call at the start of the graph stage only.

    Args:
        none

    Returns:
        The imported osmnx module.

    Raises:
        FetchError: If osmnx is not installed.

    Side effects:
        Imports osmnx. Raises FetchError if osmnx is missing.
    """
    try:
        import osmnx as ox
    except ImportError as exc:
        raise FetchError(
            'osmnx is not installed. Install the fetch extra: pip install -e ".[fetch]"'
        ) from exc
    return ox


def configure_osmnx_cache(ox: Any, cache_dir: Path) -> None:
    """Point OSMnx HTTP cache at the locale cache directory.

    Purpose:
        Reuse Overpass responses for a later neighborhood pack or S3 comparison pack.

    Usage:
        Call before graph_from_bbox.

    Args:
        ox: Imported osmnx module.
        cache_dir: Locale `cache/` directory. Created if missing.

    Returns:
        none

    Side effects:
        Creates `cache_dir`. Mutates osmnx settings `use_cache` and `cache_folder`.
    """
    cache_dir.mkdir(parents=True, exist_ok=True)
    ox.settings.use_cache = True
    ox.settings.cache_folder = str(cache_dir)


def download_walk_graphs(bbox: AuthoringBBox, raw_dir: Path, cache_dir: Path) -> tuple[Any, Any, str]:
    """Download the walk network and keep unsimplified and simplified GraphML under raw/.

    Purpose:
        Fetch a walkable OSM graph for the authoring box. S2 samples interstitial geometry from the unsimplified extract and uses the simplified extract as the intersection skeleton.

    Usage:
        Call from the graph stage after `--bbox` is parsed. Needs network access. Does not need a Mapillary token.

    Args:
        bbox: Authoring box in CLI order.
        raw_dir: Locale `raw/` directory for GraphML extracts.
        cache_dir: Locale `cache/` directory for OSMnx HTTP cache.

    Returns:
        (unsimplified MultiDiGraph, simplified MultiDiGraph, osmnx version string).

    Raises:
        FetchError: If osmnx is missing or the download returns an empty graph.

    Side effects:
        Network I/O through osmnx. Writes GraphML under `raw_dir`. Writes HTTP cache under `cache_dir`. Prints progress. Raises FetchError if osmnx is missing or the extract is empty.
    """
    ox = require_osmnx()
    configure_osmnx_cache(ox, cache_dir)
    raw_dir.mkdir(parents=True, exist_ok=True)
    print("downloading osmnx walk network")
    unsimplified = ox.graph_from_bbox(
        bbox.osmnx_tuple(),
        network_type=WALK_NETWORK_TYPE,
        simplify=False,
        retain_all=False,
    )
    if unsimplified.number_of_nodes() == 0:
        raise FetchError("osmnx returned an empty walk network for this --bbox.")
    simplified = ox.simplify_graph(unsimplified)
    ox.save_graphml(unsimplified, raw_dir / "walk_unsimplified.graphml")
    ox.save_graphml(simplified, raw_dir / "walk_simplified.graphml")
    version = getattr(ox, "__version__", "unknown")
    return unsimplified, simplified, str(version)


def undirected_walk(graph: Any) -> Any:
    """Convert a walk graph to an undirected graph for pose authoring.

    Purpose:
        Treat first-test walk edges as two-way, matching the pose graph's reciprocal hops.

    Usage:
        Call on the osmnx extract before S2 or S3 reduction.

    Args:
        graph: OSMnx MultiDiGraph or MultiGraph.

    Returns:
        Undirected MultiGraph.

    Raises:
        FetchError: If osmnx is missing.

    Side effects:
        Imports osmnx. Raises FetchError if osmnx is missing.
    """
    ox = require_osmnx()
    return ox.convert.to_undirected(graph)


def node_lat_lon(graph: Any, node_id: Any) -> tuple[float, float]:
    """Read latitude and longitude from an OSMnx node.

    Purpose:
        Get WGS84 coordinates for sorting, snapping, and authoring.json.

    Usage:
        Call with an unprojected OSMnx graph, where `y` is latitude and `x` is longitude.

    Args:
        graph: OSMnx graph with `x` and `y` node attributes.
        node_id: OSM node id present in `graph`.

    Returns:
        (latitude, longitude) in degrees.

    Raises:
        KeyError: If `node_id` is missing, or the node has no `y` or `x`.
        ValueError: If `y` or `x` cannot be converted to float.
        TypeError: If `y` or `x` cannot be converted to float.

    Side effects:
        Raises KeyError, ValueError, or TypeError when the node or its coordinates are missing or unusable.
    """
    data = graph.nodes[node_id]
    return float(data["y"]), float(data["x"])


def edge_length_m(graph: Any, u: Any, v: Any) -> float:
    """Read the shortest stored length among parallel edges, or fall back to coordinates.

    Purpose:
        Rank corridor links for S2 merge and sample steps.

    Usage:
        Call on a walk graph whose edges may carry `length` in meters.

    Args:
        graph: Walk graph.
        u: First node id.
        v: Second node id.

    Returns:
        Length in meters.

    Raises:
        ValueError: If a stored length cannot be converted to float.
        KeyError: If the coordinate fallback needs a missing node or coordinate.

    Side effects:
        Raises ValueError or KeyError when stored lengths or fallback coordinates cannot be read.
    """
    data = graph.get_edge_data(u, v) or {}
    lengths = []
    for attrs in data.values() if isinstance(data, dict) else []:
        if isinstance(attrs, dict) and "length" in attrs:
            lengths.append(float(attrs["length"]))
    if lengths:
        return min(lengths)
    lat1, lon1 = node_lat_lon(graph, u)
    lat2, lon2 = node_lat_lon(graph, v)
    from perseidic.locale_fetch.geo import great_circle_m

    return great_circle_m(lat1, lon1, lat2, lon2)

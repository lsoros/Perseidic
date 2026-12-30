"""Author a locale pack from an OSM walk network and Mapillary stills.

Play never calls this script. `step()` only reads a finished pack on disk.
`--out` is required and has no default pack directory.
`--bbox` is required as south,west,north,east and has no neighborhood default.
Facing-aware Kruskal (`mst`) is the default graph mode. `--graph-mode` or
`--config` may select `mst`, `s2`, or `s3`. If both set the mode, the command
line wins. S3 is `--graph-mode s3` and needs exactly one of `--lattice-spacing`
(meters) or `--lattice-nodes`.
Stills are chosen from the nearest search ring around each pose that has one,
out to `--still-max-distance`, and saved as JPEG no larger than `--still-max-size`.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

# Allow `python scripts/fetch_locale.py` from the repo root without an editable install.
_REPO_ROOT = Path(__file__).resolve().parents[1]
_SRC = _REPO_ROOT / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from perseidic.locale_fetch.constants import (
    DEFAULT_STILL_MAX_DISTANCE_M,
    DEFAULT_STILL_MAX_SIZE_PX,
    DEFAULT_STILL_RING_WIDTH_M,
)
from perseidic.locale_fetch.errors import FetchError
from perseidic.locale_fetch.pipeline import run_stage


def build_parser() -> argparse.ArgumentParser:
    """Build the fetch CLI parser.

    Purpose:
        Declare authoring flags without inventing an output directory, bbox, lattice spacing, or node count.

    Usage:
        Call from `main` before parse. User documentation of every option is in `docs/cli.md`.

    Args:
        none

    Returns:
        ArgumentParser for fetch_locale.

    Side effects:
        none
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--locale-id", default="bushwick")
    parser.add_argument(
        "--out",
        type=Path,
        required=True,
        help="Pack output directory. Required. Use a separate directory for an S3 comparison pack.",
    )
    parser.add_argument(
        "--bbox",
        default="",
        help="south,west,north,east — required for graph and stills; no default",
    )
    parser.add_argument(
        "--graph-mode",
        choices=("mst", "s2", "s3"),
        default=None,
        help="mst facing-aware tree (default), s2 street skeleton, or s3 lattice. Overrides --config.",
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=None,
        help="Optional YAML config. If both this file and a flag set the same setting, the command line wins.",
    )
    parser.add_argument(
        "--lattice-spacing",
        type=float,
        default=None,
        help="S3 lattice line spacing in meters. Mutually exclusive with --lattice-nodes.",
    )
    parser.add_argument(
        "--lattice-nodes",
        type=int,
        default=None,
        help="S3 target pose-node count. Mutually exclusive with --lattice-spacing.",
    )
    parser.add_argument(
        "--still-ring-width",
        type=float,
        default=None,
        help=f"Width in meters of each still search ring (default {DEFAULT_STILL_RING_WIDTH_M:g}). Overrides --config.",
    )
    parser.add_argument(
        "--still-max-distance",
        type=float,
        default=None,
        help=f"Farthest a still may be from its pose, in meters (default {DEFAULT_STILL_MAX_DISTANCE_M:g}). Overrides --config.",
    )
    parser.add_argument(
        "--still-max-size",
        type=int,
        default=None,
        help=f"Longest side of saved stills in pixels (default {DEFAULT_STILL_MAX_SIZE_PX}). Overrides --config.",
    )
    parser.add_argument(
        "--stage",
        choices=("graph", "stills", "attribution", "validate", "all"),
        default="all",
        help="Run one authoring stage, or all stages in order.",
    )
    return parser


def main() -> None:
    """Parse authoring flags and run the requested fetch stage.

    Purpose:
        Replace the old stub exit with the staged osmnx and Mapillary pipeline.

    Usage:
        Run as `python scripts/fetch_locale.py --out PACK --bbox south,west,north,east`. Do not pass a token flag.

    Args:
        none

    Returns:
        none

    Raises:
        SystemExit: If argv is invalid, or on fetch failure. Fetch-failure messages never include the Mapillary token.

    Side effects:
        Parses argv. May download OSM and Mapillary data and write a locale pack. Prints progress. Never logs the token. Raises SystemExit on invalid flags or fetch failure.
    """
    parser = build_parser()
    args = parser.parse_args()
    try:
        run_stage(
            stage=args.stage,
            locale_id=args.locale_id,
            locale_dir=args.out,
            bbox_text=args.bbox,
            graph_mode=args.graph_mode,
            lattice_spacing=args.lattice_spacing,
            lattice_nodes=args.lattice_nodes,
            config_path=args.config,
            still_ring_width_m=args.still_ring_width,
            still_max_distance_m=args.still_max_distance,
            still_max_size_px=args.still_max_size,
        )
    except FetchError as exc:
        raise SystemExit(str(exc)) from exc


if __name__ == "__main__":
    main()

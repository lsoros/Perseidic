"""Stub: download OSM extract + openly licensed street stills into a locale pack.

Not implemented yet — wire Mapillary (or similar) here after tokens and bbox are set.
Keeps the Godot/Python seams free of live scraping.
"""

from __future__ import annotations

import argparse
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--locale-id", default="bushwick")
    parser.add_argument(
        "--out",
        type=Path,
        default=Path("data/locales/bushwick"),
    )
    parser.add_argument(
        "--bbox",
        default="",
        help="Optional south,west,north,east — ignored until fetch is implemented",
    )
    args = parser.parse_args()
    raise SystemExit(
        "fetch_locale is a stub. Use scripts/generate_placeholder_stills.py for v0.5, "
        f"then replace assets under {args.out} with licensed OSM/Mapillary packs."
    )


if __name__ == "__main__":
    main()

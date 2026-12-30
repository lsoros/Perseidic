"""Generate placeholder stills for every node/facing in a locale graph."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from PIL import Image, ImageDraw


def main() -> None:
    """Write placeholder stills for graph paths that do not already exist.

    Purpose:
        Fill missing still files so a stub pack can load, while leaving real fetched or curated stills in place.

    Usage:
        Call on the host during local stub setup with an explicit `--locale`. Docker builds do not run it. Skip overwrite when every graph still path already exists.

    Args:
        none

    Returns:
        none

    Raises:
        SystemExit: If `--locale` is missing.
        OSError: If graph.json cannot be read or a still cannot be written.
        json.JSONDecodeError: If graph.json is not valid JSON.
        KeyError: If graph.json has no `nodes` list.

    Side effects:
        Parses argv. Reads graph.json. Creates stills/ as needed. Writes an image in the format its suffix names only when the destination file is absent. Prints each write or keep. Raises SystemExit, OSError, JSONDecodeError, or KeyError when the locale pack cannot be read or written.
    """
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--locale",
        type=Path,
        required=True,
        help="Locale directory containing graph.json. Required.",
    )
    args = parser.parse_args()
    locale = args.locale
    graph = json.loads((locale / "graph.json").read_text(encoding="utf-8"))
    stills_dir = locale / "stills"
    stills_dir.mkdir(parents=True, exist_ok=True)

    for node in graph["nodes"]:
        for facing, rel in (node.get("stills") or {}).items():
            if not rel:
                continue
            out = locale / rel
            out.parent.mkdir(parents=True, exist_ok=True)
            if out.is_file():
                print(f"keep existing {out}")
                continue
            label = f"{node['id']} @ {facing}"
            img = Image.new("RGB", (640, 360), (40, 55, 70))
            draw = ImageDraw.Draw(img)
            draw.rectangle([12, 12, 628, 348], outline=(210, 210, 190), width=3)
            draw.text((24, 168), label, fill=(230, 230, 210))
            img.save(out)
            print(f"wrote {out}")


if __name__ == "__main__":
    main()

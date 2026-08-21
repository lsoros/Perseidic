"""Generate placeholder PNG stills for every node/facing in a locale graph."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from PIL import Image, ImageDraw


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--locale",
        type=Path,
        default=Path("data/locales/bushwick"),
        help="Locale directory containing graph.json",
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
            label = f"{node['id']} @ {facing}"
            img = Image.new("RGB", (640, 360), (40, 55, 70))
            draw = ImageDraw.Draw(img)
            draw.rectangle([12, 12, 628, 348], outline=(210, 210, 190), width=3)
            draw.text((24, 168), label, fill=(230, 230, 210))
            img.save(out)
            print(f"wrote {out}")


if __name__ == "__main__":
    main()

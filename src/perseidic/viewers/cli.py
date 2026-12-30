"""Command line for rendering an exported album with any registered viewer.

`scripts/view_album.py` calls main.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Optional, Sequence

from perseidic.viewers import load_view, render_album, viewer_names


def main(argv: Optional[Sequence[str]] = None, default_repo_root: Optional[Path] = None) -> int:
    """Render one album file and report the result.

    Purpose:
        Turn an album JSON into a viewable page from the terminal.

    Usage:
        Run after an episode has exported an album.

    Args:
        argv: Command-line arguments without the program name. None reads sys.argv.
        default_repo_root: Root for relative image paths when --repo-root is omitted. None uses the working directory.

    Returns:
        Exit code 0. Flagged images and missing credits still return 0.

    Raises:
        SystemExit: If arguments are invalid, help was requested, the pack's credits.json is invalid, or the album cannot be read or rendered.

    Side effects:
        Reads the album, its images, and the pack's credits. Writes the viewer's output. Prints the output path to stdout and image and credit warnings to stderr. Raises SystemExit on bad arguments or failure.
    """
    parser = argparse.ArgumentParser(description="Render an exported Perseidic album.")
    parser.add_argument("album", type=Path, help="Album JSON file (*.album.json).")
    parser.add_argument("--viewer", choices=viewer_names(), default="html", help="Output format.")
    parser.add_argument("--out", type=Path, default=None, help="Output path. Default: beside the album file.")
    parser.add_argument(
        "--repo-root",
        type=Path,
        default=default_repo_root or Path.cwd(),
        help="Root for relative image paths in the album.",
    )
    args = parser.parse_args(argv)
    try:
        view = load_view(args.album, args.repo_root)
        written = render_album(view, args.viewer, args.out)
    except (OSError, ValueError) as exc:
        raise SystemExit(f"Could not render album: {exc}") from exc
    for item in view.photos:
        if item.status != "ok":
            where = item.photo.image.path if item.photo.image else "no image pointer"
            print(f"warning: slot {item.photo.slot} image {item.status}: {where}", file=sys.stderr)
    for warning in view.credit_warnings:
        print(f"warning: {warning}", file=sys.stderr)
    print(f"wrote {written}")
    return 0

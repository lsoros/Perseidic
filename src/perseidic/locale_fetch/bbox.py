"""Parse and convert the required authoring bbox."""

from __future__ import annotations

import math
from dataclasses import dataclass

from perseidic.locale_fetch.constants import MAPILLARY_TILE_AREA_DEG2
from perseidic.locale_fetch.errors import FetchError


@dataclass(frozen=True)
class AuthoringBBox:
    """CLI bbox in south, west, north, east order. Values are WGS84 degrees."""

    south: float  # WGS84 latitude in degrees; must be < north
    west: float  # WGS84 longitude in degrees; must be < east
    north: float  # WGS84 latitude in degrees
    east: float  # WGS84 longitude in degrees

    def cli_tuple(self) -> tuple[float, float, float, float]:
        """Return the bbox in CLI order.

        Purpose:
            Keep the coordinate order that the `--bbox` flag takes on the command line.

        Usage:
            Call when recording the box in authoring.json or comparing it with the recorded box.

        Args:
            none

        Returns:
            (south, west, north, east) in degrees.

        Side effects:
            none
        """
        return (self.south, self.west, self.north, self.east)

    def osmnx_tuple(self) -> tuple[float, float, float, float]:
        """Return the bbox in OSMnx 2 order.

        Purpose:
            Convert CLI order to OSMnx `graph_from_bbox` order.

        Usage:
            Call only for OSMnx 2.x, which documents (left, bottom, right, top).

        Args:
            none

        Returns:
            (west, south, east, north) in degrees.

        Side effects:
            none
        """
        return (self.west, self.south, self.east, self.north)

    def mapillary_dict(self) -> dict[str, float]:
        """Return the bbox in Mapillary SDK order.

        Purpose:
            Convert CLI order to the SDK `images_in_bbox` dict.

        Usage:
            Call when querying Mapillary for one legal tile.

        Args:
            none

        Returns:
            Dict with west, south, east, and north in degrees.

        Side effects:
            none
        """
        return {
            "west": self.west,
            "south": self.south,
            "east": self.east,
            "north": self.north,
        }

    def area_deg2(self) -> float:
        """Return bbox area in square degrees.

        Purpose:
            Measure whether a Mapillary `/images` query would exceed the published limit.

        Usage:
            Call before an SDK bbox search and while tiling.

        Args:
            none

        Returns:
            (north - south) * (east - west) in square degrees.

        Side effects:
            none
        """
        return (self.north - self.south) * (self.east - self.west)


def parse_bbox(text: str) -> AuthoringBBox:
    """Parse a required south,west,north,east bbox.

    Purpose:
        Turn the CLI string into four finite floats with south < north and west < east.

    Usage:
        Call for graph and stills stages. An empty string is an error. There is no neighborhood default.

    Args:
        text: CLI value. Expected form is four comma-separated finite floats in south, west, north, east order.

    Returns:
        Parsed AuthoringBBox.

    Raises:
        FetchError: If the value is missing, malformed, non-finite, or unordered.

    Side effects:
        Raises FetchError when the bbox is missing or invalid.
    """
    raw = (text or "").strip()
    if not raw:
        raise FetchError(
            "--bbox is required as south,west,north,east. There is no default neighborhood box."
        )
    parts = [part.strip() for part in raw.split(",")]
    if len(parts) != 4:
        raise FetchError("--bbox must be four comma-separated numbers: south,west,north,east.")
    try:
        south, west, north, east = (float(part) for part in parts)
    except ValueError as exc:
        raise FetchError("--bbox values must be finite numbers.") from exc
    if not all(math.isfinite(value) for value in (south, west, north, east)):
        raise FetchError("--bbox values must be finite numbers.")
    if not (south < north and west < east):
        raise FetchError("--bbox requires south < north and west < east.")
    if not (-90.0 <= south <= 90.0 and -90.0 <= north <= 90.0):
        raise FetchError("--bbox latitudes must lie between -90 and 90.")
    if not (-180.0 <= west <= 180.0 and -180.0 <= east <= 180.0):
        raise FetchError("--bbox longitudes must lie between -180 and 180.")
    return AuthoringBBox(south=south, west=west, north=north, east=east)


def tile_bbox(bbox: AuthoringBBox) -> list[AuthoringBBox]:
    """Split a bbox into Mapillary-legal tiles.

    Purpose:
        Keep each `/images` query strictly under the published 0.01 square degree limit.

    Usage:
        Call before Mapillary SDK bbox searches. Tile size comes from that published limit.

    Args:
        bbox: Authoring box in CLI order.

    Returns:
        One or more tiles that cover bbox. Each tile area is at most MAPILLARY_TILE_AREA_DEG2.

    Raises:
        FetchError: If a produced tile is not strictly under 0.01 square degrees.

    Side effects:
        Raises FetchError on an illegal tile.
    """
    if bbox.area_deg2() < MAPILLARY_TILE_AREA_DEG2:
        return [bbox]
    height = bbox.north - bbox.south
    width = bbox.east - bbox.west
    # Keep tiles square-ish while staying under the published area cap.
    tile_side = math.sqrt(MAPILLARY_TILE_AREA_DEG2)
    rows = max(1, math.ceil(height / tile_side))
    cols = max(1, math.ceil(width / tile_side))
    lat_step = height / rows
    lon_step = width / cols
    tiles: list[AuthoringBBox] = []
    for row in range(rows):
        south = bbox.south + row * lat_step
        north = bbox.north if row == rows - 1 else south + lat_step
        for col in range(cols):
            west = bbox.west + col * lon_step
            east = bbox.east if col == cols - 1 else west + lon_step
            tile = AuthoringBBox(south=south, west=west, north=north, east=east)
            if tile.area_deg2() >= 0.01:
                raise FetchError("Internal tiling produced a Mapillary bbox that is not under 0.01 square degrees.")
            tiles.append(tile)
    return tiles

"""Shared numeric and schema constants for locale-pack authoring.

Facing 0 is north. Cardinal sectors are ±45°, so the four facings tile the compass.
S2 succeeds only inside the inclusive 12–25 node range. Mapillary `/images` bbox
queries must stay strictly under 0.01 square degrees.
"""

from __future__ import annotations

FACINGS = (0, 90, 180, 270)  # degrees clockwise from north
FACING_KEYS = tuple(str(facing) for facing in FACINGS)
ROTATION_DEGREES = 90
CARDINAL_HALF_WIDTH_DEG = 45.0  # inclusive sector half-width around each facing
S2_MIN_NODES = 12
S2_MAX_NODES = 25
START_NODE_ID = "n00"
START_FACING = 0
DEFAULT_STILL_RING_WIDTH_M = 50.0  # width of each search ring around a pose
DEFAULT_STILL_MAX_DISTANCE_M = 300.0  # inclusive outer limit of the still search
DEFAULT_STILL_MAX_SIZE_PX = 1024  # cap on the longer side of a saved still
STILL_JPEG_QUALITY = 85  # Pillow JPEG quality, 1 to 95
MAPILLARY_THUMB_SIZES = (256, 1024, 2048)  # widths in pixels that the SDK and graph API both offer
MAPILLARY_MAX_BBOX_AREA_DEG2 = 0.01  # published /images limit; tiles must be strictly smaller
MAPILLARY_TILE_AREA_DEG2 = 0.009
TOKEN_ENV_NAME = "MAPILLARY_ACCESS_TOKEN"
WALK_NETWORK_TYPE = "walk"
GRAPH_MODES = ("mst", "s2", "s3")
DEFAULT_GRAPH_MODE = "mst"
STAGES = ("graph", "stills", "attribution", "validate", "all")
OPAQUE_ID_PREFIX = "n"

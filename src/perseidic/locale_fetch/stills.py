"""Select, download, and convert Mapillary stills for each pose facing."""

from __future__ import annotations

import io
import json
import re
import urllib.request
from pathlib import Path
from typing import Any

from PIL import Image, ImageOps

from perseidic.locale_fetch.attribution import CC_BY_SA, creator_username
from perseidic.locale_fetch.bbox import AuthoringBBox, tile_bbox
from perseidic.locale_fetch.constants import (
    CARDINAL_HALF_WIDTH_DEG,
    DEFAULT_STILL_MAX_SIZE_PX,
    FACINGS,
    MAPILLARY_THUMB_SIZES,
    STILL_JPEG_QUALITY,
)
from perseidic.locale_fetch.errors import FetchError
from perseidic.locale_fetch.fetch_config import StillSearch
from perseidic.locale_fetch.geo import facing_for_heading, great_circle_m, heading_error_deg
from perseidic.locale_fetch.io_pack import read_json, write_json
from perseidic.locale_fetch.mapillary_privacy import (
    configure_mapillary_privacy,
    describe_mapillary_failure,
)
from perseidic.locale_fetch.pose import still_relpath
from perseidic.locale_fetch.tokens import load_mapillary_token

_IMAGE_ID = re.compile(r"^[0-9]+$")
_FIELD_NAME = re.compile(r"^[a-z0-9_]+$")


def require_mapillary() -> Any:
    """Import the Mapillary SDK or fail with the fetch-extra install hint.

    Purpose:
        Keep the Mapillary SDK out of the default play install.

    Usage:
        Call at the start of the stills stage, after the token is loaded.

    Args:
        none

    Returns:
        The imported `mapillary.interface` module.

    Raises:
        FetchError: If the SDK is not installed.

    Side effects:
        Imports mapillary, silences SDK request logging, and installs split request authentication. Raises FetchError if the SDK is missing.
    """
    try:
        import mapillary.interface as mly
    except ImportError:
        raise FetchError(
            'The Mapillary Python SDK is not installed. Install the fetch extra: pip install -e ".[fetch]"'
        ) from None
    configure_mapillary_privacy()
    return mly


def _parse_geojson(payload: Any) -> list[dict[str, Any]]:
    """Normalize an SDK GeoJSON string or object into a feature list.

    Purpose:
        Read image candidates from `images_in_bbox` regardless of whether the SDK returned text or a dict.

    Usage:
        Call on each tile response.

    Args:
        payload: SDK return value.

    Returns:
        GeoJSON features.

    Raises:
        FetchError: If the payload is not GeoJSON with a features list.
        json.JSONDecodeError: If a string payload is not valid JSON.

    Side effects:
        json.loads can raise JSONDecodeError on a string payload. Raises FetchError when the payload is not usable GeoJSON.
    """
    if isinstance(payload, str):
        payload = json.loads(payload)
    if not isinstance(payload, dict) or "features" not in payload:
        raise FetchError("Mapillary SDK bbox search did not return GeoJSON features.")
    features = payload["features"]
    if not isinstance(features, list):
        raise FetchError("Mapillary SDK GeoJSON features must be a list.")
    return [feature for feature in features if isinstance(feature, dict)]


def _feature_record(feature: dict[str, Any]) -> dict[str, Any] | None:
    """Extract coordinates, heading, id, and capture time from one GeoJSON feature.

    Purpose:
        Keep only candidates that have coordinates, a heading, and an image id.

    Usage:
        Call while collecting tile results. Incomplete features are dropped.

    Args:
        feature: One GeoJSON feature.

    Returns:
        Candidate dict, or None when a required field is missing.

    Raises:
        ValueError: If coordinates, heading, or captured_at cannot be converted.
        TypeError: If a required numeric field has an unusable type.
        IndexError: If coordinates has fewer than two entries after the missing-field check.

    Side effects:
        Raises ValueError, TypeError, or IndexError when a present field cannot be converted.
    """
    props = feature.get("properties") or {}
    geometry = feature.get("geometry") or {}
    coords = geometry.get("coordinates") or [None, None]
    image_id = props.get("id") or feature.get("id")
    heading = props.get("computed_compass_angle", props.get("compass_angle"))
    captured_at = props.get("captured_at")
    if image_id is None or heading is None or coords[0] is None or coords[1] is None:
        return None
    return {
        "id": str(image_id),
        "lon": float(coords[0]),
        "lat": float(coords[1]),
        "heading": float(heading),
        "captured_at": int(captured_at) if captured_at is not None else 0,
        "creator": props.get("creator"),
    }


def collect_candidates(mly: Any, bbox: AuthoringBBox, raw_dir: Path) -> list[dict[str, Any]]:
    """Search Mapillary tiles covering the authoring bbox and cache the metadata.

    Purpose:
        Gather still candidates through the published SDK bbox interface, tiling when the box is at least 0.01 square degrees.

    Usage:
        Call after `set_access_token`. Do not log request URLs.

    Args:
        mly: Mapillary interface module with the token already set.
        bbox: Authoring box.
        raw_dir: Locale raw directory for metadata cache.

    Returns:
        Deduplicated candidate records.

    Raises:
        FetchError: If a tile search fails or returns unusable GeoJSON.

    Side effects:
        Calls the Mapillary SDK. Writes `raw/mapillary_bbox_features.json`. Prints tile progress. Raises FetchError if a tile search fails.
    """
    tiles = tile_bbox(bbox)
    by_id: dict[str, dict[str, Any]] = {}
    raw_features: list[dict[str, Any]] = []
    for index, tile in enumerate(tiles, start=1):
        print(f"mapillary tile {index}/{len(tiles)}")
        try:
            payload = mly.images_in_bbox(tile.mapillary_dict())
        except Exception as exc:
            raise FetchError(
                "Mapillary SDK images_in_bbox failed for tile "
                f"{index} ({describe_mapillary_failure(exc)})."
            ) from None
        for feature in _parse_geojson(payload):
            raw_features.append(feature)
            record = _feature_record(feature)
            if record is not None:
                by_id[record["id"]] = record
    raw_dir.mkdir(parents=True, exist_ok=True)
    (raw_dir / "mapillary_bbox_features.json").write_text(
        json.dumps({"features": raw_features}, indent=2) + "\n",
        encoding="utf-8",
    )
    return list(by_id.values())


def rank_slot_candidates(
    candidates: list[dict[str, Any]],
    lat: float,
    lon: float,
    facing: int,
    used_ids: set[str],
    search: StillSearch = StillSearch(),
) -> tuple[dict[str, Any] | None, bool]:
    """Pick the best unused still near a pose for one facing, allowing reuse only if needed.

    Purpose:
        Take the nearest distance ring that holds a candidate inside the ±45° cone, then rank inside that ring by heading error, distance, and newer capture.

    Usage:
        Call once per pose facing. An unused candidate in any ring within range beats reusing a nearer one. Missing candidates fail the fetch later.

    Args:
        candidates: Image records with lat, lon, heading, captured_at, and id.
        lat: Pose latitude in degrees.
        lon: Pose longitude in degrees.
        facing: Slot facing, 0/90/180/270.
        used_ids: Image ids already assigned to earlier slots.
        search: Ring width and outer distance limit in meters. Both must be positive.

    Returns:
        (winning candidate, or None when no candidate in range fits; True when the winner reuses an already assigned image).

    Raises:
        KeyError: If a candidate is missing heading, lat, lon, captured_at, or id.
        ValueError: If captured_at cannot be converted to int.
        TypeError: If captured_at cannot be converted to int.

    Side effects:
        Raises KeyError, ValueError, or TypeError when a candidate record is incomplete or captured_at is not an integer-like value.
    """
    eligible = []
    for candidate in candidates:
        if facing_for_heading(candidate["heading"]) != facing:
            continue
        error = heading_error_deg(candidate["heading"], facing)
        if error > CARDINAL_HALF_WIDTH_DEG:
            continue
        distance = great_circle_m(lat, lon, candidate["lat"], candidate["lon"])
        if distance > search.max_distance_m:
            continue
        # A distance exactly on a ring boundary belongs to the outer ring.
        ring = int(distance // search.ring_width_m)
        eligible.append((ring, error, distance, -int(candidate["captured_at"]), candidate["id"], candidate))
    eligible.sort()
    unused = [row for row in eligible if row[-1]["id"] not in used_ids]
    if unused:
        return unused[0][-1], False
    if eligible:
        return eligible[0][-1], True
    return None, False


def _download_bytes(url: str) -> bytes:
    """Download image bytes from a freshly resolved SDK URL.

    Purpose:
        Store bytes, not the expiring thumbnail URL.

    Usage:
        Call immediately after the SDK returns a URL. Do not log the URL.

    Args:
        url: Fresh download URL from the Mapillary SDK.

    Returns:
        Raw image bytes.

    Raises:
        FetchError: If the download fails or returns an empty body.

    Side effects:
        Network GET. Does not print the URL. Raises FetchError if the download fails or is empty.
    """
    try:
        with urllib.request.urlopen(url, timeout=60) as response:
            data = response.read()
    except Exception as exc:
        raise FetchError(
            f"Failed to download a Mapillary still ({describe_mapillary_failure(exc)})."
        ) from None
    if not data:
        raise FetchError("Mapillary still download returned empty bytes.")
    return data


def _load_image_fields(image_id: str, fields: list[str]) -> dict[str, Any]:
    """Load Mapillary image fields from the graph API with JSON parsing.

    Purpose:
        Read image metadata without `image_from_key`, which parses the JSON body with `ast.literal_eval` and warns on JSON slash escapes.

    Usage:
        Call after the SDK token is set and request authentication is installed. Do not log the request URL.

    Args:
        image_id: Numeric Mapillary image id.
        fields: Graph API field names to request.

    Returns:
        Parsed JSON object from the graph image endpoint.

    Raises:
        FetchError: If the id or fields are unusable, the request fails, or the body is not a JSON object.

    Side effects:
        Calls the Mapillary graph API through the patched SDK client. Graph requests keep the Authorization header. Does not print the URL or token. Raises FetchError with a non-secret status or exception class when the request fails.
    """
    image_key = str(image_id)
    if not _IMAGE_ID.match(image_key):
        raise FetchError("Mapillary image id is not numeric.")
    if not fields or any(not _FIELD_NAME.match(field) for field in fields):
        raise FetchError("Mapillary image field list is not usable.")
    try:
        from mapillary.models.client import Client
    except ImportError:
        raise FetchError(
            'The Mapillary Python SDK is not installed. Install the fetch extra: pip install -e ".[fetch]"'
        ) from None
    endpoint = f"https://graph.mapillary.com/{image_key}/?fields={','.join(fields)}"
    try:
        response = Client().get(endpoint)
        payload = json.loads(response.content.decode("utf-8"))
    except Exception as exc:
        raise FetchError(
            "Mapillary image field request failed "
            f"({describe_mapillary_failure(exc)})."
        ) from None
    if not isinstance(payload, dict):
        raise FetchError("Mapillary image field request did not return a JSON object.")
    return payload


def thumbnail_size_for(max_size_px: int) -> int | None:
    """Pick the smallest Mapillary thumbnail that covers a size cap.

    Purpose:
        Avoid downloading full-size originals that would only be shrunk.

    Usage:
        Call before looking in the cache or resolving a download URL.

    Args:
        max_size_px: Cap on the longer side of the saved still, in pixels.

    Returns:
        Thumbnail width in pixels, or None when the cap is larger than every thumbnail and the original is needed.

    Side effects:
        none
    """
    return next((size for size in MAPILLARY_THUMB_SIZES if size >= max_size_px), None)


def _fresh_download_url(mly: Any, image_id: str, thumb_size: int | None = None) -> str:
    """Resolve a current download URL from graph image fields.

    Purpose:
        Follow the published rule that thumbnail URLs are fetched at download time, using JSON parsing rather than `image_from_key`.

    Usage:
        Call immediately before downloading each selected image.

    Args:
        mly: Mapillary interface module, used only if the JSON fields omit a thumbnail URL.
        image_id: Mapillary image id.
        thumb_size: Preferred thumbnail width from MAPILLARY_THUMB_SIZES, or None to prefer the original. Missing thumbnails fall back to larger ones, then the original.

    Returns:
        Download URL string.

    Raises:
        FetchError: If no download URL can be resolved.

    Side effects:
        Calls the Mapillary graph API. Does not print the URL. Raises FetchError if no download URL can be resolved.
    """
    if thumb_size is None:
        fields = ["thumb_original_url", "thumb_2048_url"]
    else:
        fields = [f"thumb_{size}_url" for size in MAPILLARY_THUMB_SIZES if size >= thumb_size] + ["thumb_original_url"]
    payload = _load_image_fields(image_id, fields)
    props = payload.get("properties") or payload
    url = None
    if isinstance(props, dict):
        url = next((props[field] for field in fields if props.get(field)), None)
    if not url:
        try:
            url = mly.image_thumbnail(image_id=image_id, resolution=thumb_size or 2048)
        except Exception as exc:
            raise FetchError(
                f"Mapillary SDK did not return a download URL for image {image_id} "
                f"({describe_mapillary_failure(exc)})."
            ) from None
    if not url:
        raise FetchError(f"Mapillary SDK did not return a download URL for image {image_id}.")
    return str(url)


def _graph_image_object(payload: dict[str, Any]) -> dict[str, Any]:
    """Return the documented graph image object from a field response.

    Purpose:
        Read image fields from the graph JSON object Mapillary documents for `/:image_id`. Tile GeoJSON is not this shape.

    Usage:
        Call on the dict returned by `_load_image_fields`. Prefer the top-level object. Use `properties` only when the top-level object has no creator.

    Args:
        payload: Parsed graph image JSON.

    Returns:
        Mapping that should contain `creator`, `captured_at`, and `compass_angle`.

    Side effects:
        none
    """
    if isinstance(payload.get("creator"), dict) or "captured_at" in payload or "id" in payload:
        return payload
    props = payload.get("properties")
    if isinstance(props, dict):
        return props
    return payload


def _image_metadata(image_id: str) -> dict[str, Any]:
    """Fetch attribution fields for one image.

    Purpose:
        Record creator.username and capture metadata for DATA_ATTRIBUTION.md without storing the token.

    Usage:
        Call after a still is selected. A missing username fails the stills stage.

    Args:
        image_id: Mapillary image id.

    Returns:
        Metadata dict with id, creator, captured_at, and compass_angle from the graph image object, plus the license name.

    Raises:
        FetchError: If the graph request fails or creator.username is missing.

    Side effects:
        Calls the Mapillary graph API and parses JSON with json.loads. Raises FetchError with a non-secret message. Does not write `unknown`.
    """
    payload = _load_image_fields(image_id, ["creator", "captured_at", "compass_angle"])
    fields = _graph_image_object(payload)
    creator = fields.get("creator")
    creator_username(creator)
    return {
        "id": image_id,
        "license": CC_BY_SA.name,
        "creator": creator,
        "captured_at": fields.get("captured_at"),
        "compass_angle": fields.get("compass_angle"),
    }


def _load_raw_still(mly: Any, raw_dir: Path, image_id: str, max_size_px: int) -> tuple[Path, bytes]:
    """Return downloaded bytes for one image, reusing a suitable cached copy.

    Purpose:
        Save downloads on refetch without serving a cached thumbnail that is smaller than the cap needs.

    Usage:
        Call once per selected image. Thumbnails live at `raw/stills/<id>_<width>.jpg`. Originals and downloads from older fetches live at `raw/stills/<id>.jpg` and are reused for any cap.

    Args:
        mly: Mapillary interface module with the token already set.
        raw_dir: Locale raw directory.
        image_id: Mapillary image id.
        max_size_px: Cap on the longer side of the saved still, in pixels.

    Returns:
        (cache path, image bytes).

    Raises:
        FetchError: If a needed download fails.
        OSError: If the cache cannot be read or written.

    Side effects:
        Reads the cache, or downloads the image and writes it to the cache. Raises FetchError or OSError on failure.
    """
    cache = raw_dir / "stills"
    thumb_size = thumbnail_size_for(max_size_px)
    candidates = [] if thumb_size is None else [cache / f"{image_id}_{size}.jpg" for size in MAPILLARY_THUMB_SIZES if size >= thumb_size]
    candidates.append(cache / f"{image_id}.jpg")
    for path in candidates:
        if path.is_file():
            return path, path.read_bytes()
    raw_bytes = _download_bytes(_fresh_download_url(mly, image_id, thumb_size))
    cache.mkdir(parents=True, exist_ok=True)
    candidates[0].write_bytes(raw_bytes)
    return candidates[0], raw_bytes


def convert_to_jpeg(raw_bytes: bytes, dest: Path, max_size_px: int = DEFAULT_STILL_MAX_SIZE_PX) -> None:
    """Convert downloaded still bytes to an upright, size-capped play JPEG.

    Purpose:
        Write a compact still that looks the same in every viewer and carries no camera metadata.

    Usage:
        Call after the downloaded bytes are cached. Images already within the cap keep their size.

    Args:
        raw_bytes: Downloaded image bytes.
        dest: Destination JPEG path.
        max_size_px: Cap on the longer side in pixels. The aspect ratio is kept.

    Returns:
        none

    Raises:
        FetchError: If Pillow cannot decode or encode the image.
        OSError: If parent directories cannot be created.

    Side effects:
        Writes `dest`, replacing any existing file. Creates parent directories. Raises FetchError if conversion fails. mkdir can raise OSError.
    """
    dest.parent.mkdir(parents=True, exist_ok=True)
    try:
        with Image.open(io.BytesIO(raw_bytes)) as image:
            # Bake the EXIF rotation into the pixels, because saving below drops EXIF, including any GPS tags.
            upright = ImageOps.exif_transpose(image).convert("RGB")
        upright.thumbnail((max_size_px, max_size_px), Image.Resampling.LANCZOS)
        upright.info.clear()
        upright.save(dest, format="JPEG", quality=STILL_JPEG_QUALITY, optimize=True)
    except Exception as exc:
        raise FetchError(f"Could not convert still bytes to JPEG at {dest}.") from exc


def fetch_stills(
    locale_dir: Path,
    bbox: AuthoringBBox,
    search: StillSearch = StillSearch(),
    max_size_px: int = DEFAULT_STILL_MAX_SIZE_PX,
) -> dict[str, Any]:
    """Download and convert one JPEG for every pose facing in the current pack.

    Purpose:
        Fill stills/ from Mapillary imagery near the coordinates in authoring.json. Missing stills or a missing creator.username fail the fetch. Cached downloads are reused as _load_raw_still describes.

    Usage:
        Call after the graph stage. Requires a Mapillary token. Skips slots marked curated and keeps their paths. On an older PNG pack, other slots move to `.jpg` paths and the old PNG files stay on disk.

    Args:
        locale_dir: Pack output directory containing authoring.json and graph.json.
        bbox: Authoring box used to search imagery. Must match the graph-stage box.
        search: Ring width and outer distance limit used to choose each still.
        max_size_px: Cap on the longer side of each saved still, in pixels.

    Returns:
        Updated still-slot map written back into authoring.json.

    Raises:
        FetchError: If the token is missing, a slot has no candidate within the search limit, conversion fails, or creator.username is missing.

    Side effects:
        Loads the token, calls the Mapillary SDK, writes cached downloads, JPEG stills, updated still paths in graph.json, and authoring.json, which records the search settings, the size cap, and each still's distance. Prints token status and progress. Never logs the token. Raises FetchError when the token, bbox match, a still slot, or creator.username fails.
    """
    token = load_mapillary_token()
    mly = require_mapillary()
    try:
        mly.set_access_token(token)
    except Exception as exc:
        raise FetchError(
            f"Mapillary SDK rejected the access token ({describe_mapillary_failure(exc)})."
        ) from None
    graph = read_json(locale_dir / "graph.json")
    authoring = read_json(locale_dir / "authoring.json")
    stored_cli = authoring.get("bbox", {}).get("cli")
    if stored_cli != list(bbox.cli_tuple()):
        raise FetchError("--bbox does not match the bbox recorded in authoring.json. Rebuild the graph stage first.")
    raw_dir = locale_dir / "raw"
    candidates = collect_candidates(mly, bbox, raw_dir)
    previous_slots = authoring.get("stills") or {}
    slot_map: dict[str, Any] = {}
    used_ids: set[str] = set()
    nodes_by_id = {node["id"]: node for node in authoring.get("nodes", [])}
    for graph_node in graph["nodes"]:
        opaque_id = graph_node["id"]
        authoring_node = nodes_by_id.get(opaque_id)
        if authoring_node is None:
            raise FetchError(f"authoring.json is missing coordinates for {opaque_id}.")
        lat = float(authoring_node["lat"])
        lon = float(authoring_node["lon"])
        for facing in FACINGS:
            slot_key = f"{opaque_id}_{facing}"
            previous = previous_slots.get(slot_key) or {}
            graph_stills = graph_node.setdefault("stills", {})
            rel = still_relpath(opaque_id, facing)
            kept = previous.get("still_path") or graph_stills.get(str(facing)) or rel
            if previous.get("curated") and (locale_dir / kept).is_file():
                graph_stills[str(facing)] = kept
                slot_map[slot_key] = previous
                print(f"skip curated {slot_key}")
                continue
            winner, reused = rank_slot_candidates(candidates, lat, lon, facing, used_ids, search)
            if winner is None:
                raise FetchError(
                    f"No Mapillary still fits {slot_key} within {search.max_distance_m:g} m. "
                    "Missing stills fail the fetch."
                )
            used_ids.add(winner["id"])
            raw_path, raw_bytes = _load_raw_still(mly, raw_dir, winner["id"], max_size_px)
            convert_to_jpeg(raw_bytes, locale_dir / rel, max_size_px)
            graph_stills[str(facing)] = rel
            meta = _image_metadata(winner["id"])
            slot_map[slot_key] = {
                "image_id": winner["id"],
                "facing": facing,
                "heading": winner["heading"],
                "distance_m": round(great_circle_m(lat, lon, winner["lat"], winner["lon"]), 1),
                "reused": reused,
                "curated": False,
                "raw_path": str(raw_path.relative_to(locale_dir)).replace("\\", "/"),
                "still_path": rel,
                "metadata": meta,
            }
            print(f"wrote {locale_dir / rel}")
    authoring["still_search"] = {
        "ring_width_m": search.ring_width_m,
        "max_distance_m": search.max_distance_m,
    }
    authoring["still_max_size_px"] = max_size_px
    authoring["stills"] = slot_map
    write_json(locale_dir / "graph.json", graph)
    write_json(locale_dir / "authoring.json", authoring)
    return slot_map

"""Compass bearings, heading error, and great-circle distance for pose authoring."""

from __future__ import annotations

import math

from perseidic.locale_fetch.constants import CARDINAL_HALF_WIDTH_DEG, FACINGS

EARTH_RADIUS_M = 6371009.0


def wrap_degrees(angle: float) -> float:
    """Wrap an angle into [0, 360).

    Purpose:
        Normalize compass headings before sector tests.

    Usage:
        Call on bearings and image compass angles.

    Args:
        angle: Degrees, any real value.

    Returns:
        Equivalent heading in [0, 360).

    Side effects:
        none
    """
    return angle % 360.0


def heading_error_deg(heading: float, facing: float) -> float:
    """Return the smallest absolute difference between two compass headings.

    Purpose:
        Measure how far a walk bearing or camera heading sits from a cardinal facing.

    Usage:
        Call when projecting links onto facings and when ranking Mapillary stills.

    Args:
        heading: Candidate heading in degrees.
        facing: Target facing in degrees. First test uses 0, 90, 180, or 270.

    Returns:
        Absolute error in degrees, in [0, 180].

    Side effects:
        none
    """
    delta = abs(wrap_degrees(heading) - wrap_degrees(facing))
    return min(delta, 360.0 - delta)


def facing_for_heading(heading: float) -> int | None:
    """Map a heading onto a cardinal facing when it lies in that facing's ±45° sector.

    Purpose:
        Decide which pose facing a walk neighbor or camera is eligible for.

    Usage:
        Call during cardinal projection and still selection. Headings exactly on a sector boundary belong to the facing with the smaller numeric key after the min-error rule; a 45° error is eligible.

    Args:
        heading: Compass heading in degrees. 0 is north.

    Returns:
        0, 90, 180, or 270 when the heading is inside that sector, else None.

    Side effects:
        none
    """
    best_facing = None
    best_error = None
    for facing in FACINGS:
        error = heading_error_deg(heading, facing)
        if error <= CARDINAL_HALF_WIDTH_DEG and (best_error is None or error < best_error):
            best_facing = facing
            best_error = error
    return best_facing


def initial_bearing_deg(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Compute the initial compass bearing from one WGS84 point to another.

    Purpose:
        Get the true walk or lattice bearing used for cardinal projection.

    Usage:
        Call with latitudes and longitudes in degrees. Coincident points have an undefined bearing; callers must skip those.

    Args:
        lat1: Origin latitude in degrees.
        lon1: Origin longitude in degrees.
        lat2: Destination latitude in degrees.
        lon2: Destination longitude in degrees.

    Returns:
        Bearing in degrees clockwise from north, in [0, 360).

    Side effects:
        none
    """
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    d_lon = math.radians(lon2 - lon1)
    y = math.sin(d_lon) * math.cos(phi2)
    x = math.cos(phi1) * math.sin(phi2) - math.sin(phi1) * math.cos(phi2) * math.cos(d_lon)
    return wrap_degrees(math.degrees(math.atan2(y, x)))


def great_circle_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Compute haversine distance between two WGS84 points.

    Purpose:
        Rank still candidates by distance and compare lattice or merge spacing in meters.

    Usage:
        Call with latitudes and longitudes in degrees.

    Args:
        lat1: First latitude in degrees.
        lon1: First longitude in degrees.
        lat2: Second latitude in degrees.
        lon2: Second longitude in degrees.

    Returns:
        Distance in meters.

    Side effects:
        none
    """
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lon = math.radians(lon2 - lon1)
    a = math.sin(d_phi / 2.0) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(d_lon / 2.0) ** 2
    return 2.0 * EARTH_RADIUS_M * math.asin(min(1.0, math.sqrt(a)))


def meters_per_degree(lat: float) -> tuple[float, float]:
    """Approximate meters per degree of latitude and longitude at a latitude.

    Purpose:
        Convert an authoring bbox into meters so S3 can lay a lattice from a spacing or node count.

    Usage:
        Call with a latitude inside the authoring box. This is a local equirectangular approximation, not a projected CRS.

    Args:
        lat: Latitude in degrees.

    Returns:
        (meters per degree latitude, meters per degree longitude).

    Side effects:
        none
    """
    lat_m = 111_320.0
    lon_m = 111_320.0 * math.cos(math.radians(lat))
    return lat_m, lon_m

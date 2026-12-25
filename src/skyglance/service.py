"""Shared logic for the CLI and the web API."""

from __future__ import annotations

from .models import BoundingBox, bearing_deg, distance_km
from .sources import Source

MAX_RADIUS_KM = 2000


def nearby(source: Source, lat: float, lon: float, radius_km: float) -> list[dict]:
    """Aircraft within radius_km of a point, closest first."""
    box = BoundingBox.around(lat, lon, radius_km)
    results = []
    for plane in source.fetch(box):
        km = distance_km(lat, lon, plane.lat, plane.lon)
        if km <= radius_km:
            results.append(
                plane.to_dict()
                | {
                    "distance_km": round(km, 1),
                    "bearing_deg": round(bearing_deg(lat, lon, plane.lat, plane.lon)),
                }
            )
    return sorted(results, key=lambda item: item["distance_km"])

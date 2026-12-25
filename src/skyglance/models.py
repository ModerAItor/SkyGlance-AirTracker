"""Plain data types and geometry. No network code lives here."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from math import asin, atan2, cos, degrees, radians, sin, sqrt

EARTH_RADIUS_KM = 6371.0088


@dataclass(frozen=True)
class BoundingBox:
    lamin: float
    lomin: float
    lamax: float
    lomax: float
    circle: tuple[float, float, float] | None = None  # lat, lon, radius_km

    def __post_init__(self) -> None:
        if not (-90 <= self.lamin < self.lamax <= 90):
            raise ValueError("latitudes must satisfy -90 <= lamin < lamax <= 90")
        if not (-180 <= self.lomin < self.lomax <= 180):
            raise ValueError("longitudes must satisfy -180 <= lomin < lomax <= 180")

    @classmethod
    def around(cls, lat: float, lon: float, radius_km: float) -> BoundingBox:
        """A box that contains the circle of radius_km around a point.

        The box is clipped at the poles and the antimeridian, not wrapped.
        """
        if radius_km <= 0:
            raise ValueError("radius_km must be positive")
        dlat = degrees(radius_km / EARTH_RADIUS_KM)
        # Widest longitude span of the circle. Near a pole it covers them all.
        ratio = sin(radians(dlat)) / max(cos(radians(lat)), 1e-9)
        dlon = degrees(asin(ratio)) if ratio < 1 and abs(lat) + dlat < 90 else 180.0
        return cls(
            max(lat - dlat, -90.0),
            max(lon - dlon, -180.0),
            min(lat + dlat, 90.0),
            min(lon + dlon, 180.0),
            (lat, lon, radius_km),
        )


@dataclass(frozen=True)
class Aircraft:
    icao24: str
    callsign: str
    country: str
    lat: float
    lon: float
    altitude_m: float | None
    speed_ms: float | None
    heading_deg: float | None
    vertical_ms: float | None
    on_ground: bool
    registration: str = ""
    type: str = ""

    @classmethod
    def from_state_vector(cls, row: list) -> Aircraft | None:
        """Parse one OpenSky state vector. Returns None if it has no position."""
        if len(row) < 12 or row[5] is None or row[6] is None:
            return None
        return cls(
            icao24=row[0],
            callsign=(row[1] or "").strip(),
            country=row[2] or "",
            lon=row[5],
            lat=row[6],
            altitude_m=row[7],
            on_ground=bool(row[8]),
            speed_ms=row[9],
            heading_deg=row[10],
            vertical_ms=row[11],
        )

    @classmethod
    def from_readsb(cls, item: dict) -> Aircraft | None:
        """Parse one adsb.fi record, converting from feet, knots and ft/min."""
        if item.get("lat") is None or item.get("lon") is None or not item.get("hex"):
            return None
        altitude = item.get("alt_baro")
        rate = item.get("baro_rate")
        speed = item.get("gs")
        return cls(
            icao24=item["hex"],
            callsign=(item.get("flight") or "").strip(),
            country="",
            lat=item["lat"],
            lon=item["lon"],
            altitude_m=altitude * 0.3048 if isinstance(altitude, (int, float)) else None,
            speed_ms=None if speed is None else speed * 1852 / 3600,
            heading_deg=item.get("track"),
            vertical_ms=None if rate is None else rate * 0.3048 / 60,
            on_ground=altitude == "ground",
            registration=item.get("r") or "",
            type=item.get("t") or "",
        )

    def to_dict(self) -> dict:
        return asdict(self)


def distance_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle (haversine) distance."""
    p1, p2 = radians(lat1), radians(lat2)
    a = (
        sin((p2 - p1) / 2) ** 2
        + cos(p1) * cos(p2) * sin(radians(lon2 - lon1) / 2) ** 2
    )
    return 2 * EARTH_RADIUS_KM * asin(min(1.0, sqrt(a)))


def bearing_deg(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Initial compass bearing from point 1 to point 2."""
    p1, p2, dl = radians(lat1), radians(lat2), radians(lon2 - lon1)
    y = sin(dl) * cos(p2)
    x = cos(p1) * sin(p2) - sin(p1) * cos(p2) * cos(dl)
    return degrees(atan2(y, x)) % 360

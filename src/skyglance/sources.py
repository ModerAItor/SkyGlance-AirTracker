"""Where aircraft positions come from: the live OpenSky API or a simulator."""

from __future__ import annotations

import json
import os
import random
import threading
import time
from collections.abc import Callable
from math import atan2, ceil, cos, degrees, radians
from typing import Protocol

import httpx

from .models import Aircraft, BoundingBox

API_URL = "https://opensky-network.org/api/states/all"
ADSBFI_URL = "https://opendata.adsb.fi/api/v3"
TOKEN_URL = (
    "https://auth.opensky-network.org/auth/realms/opensky-network"
    "/protocol/openid-connect/token"
)


class SourceError(Exception):
    """A readable reason why positions could not be fetched."""


class Source(Protocol):
    name: str

    def fetch(self, box: BoundingBox) -> list[Aircraft]: ...


def read_credentials_file(path: str = "credentials.json") -> tuple[str | None, str | None]:
    """Read the file downloaded from the OpenSky account page, if it is there."""
    try:
        with open(path, encoding="utf-8-sig") as file:
            data = json.load(file)
        return (
            data.get("clientId") or data.get("client_id"),
            data.get("clientSecret") or data.get("client_secret"),
        )
    except FileNotFoundError:
        return None, None
    except (OSError, ValueError, AttributeError) as error:
        raise SourceError(f"Could not read {path}: {error}") from error


class OpenSkySource:
    """Live data. Credentials are optional and raise the daily quota.

    Responses are cached per box, because each request costs API credits.
    """

    name = "opensky"

    def __init__(
        self,
        client_id: str | None = None,
        client_secret: str | None = None,
        cache_seconds: float = 15,
        client: httpx.Client | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        client_id = client_id or os.getenv("OPENSKY_CLIENT_ID")
        client_secret = client_secret or os.getenv("OPENSKY_CLIENT_SECRET")
        if not (client_id and client_secret):
            client_id, client_secret = read_credentials_file()
        self.client_id, self.client_secret = client_id, client_secret
        self.cache_seconds = cache_seconds
        self.client = client or httpx.Client(timeout=15)
        self.clock = clock
        self._token: tuple[str, float] | None = None
        self._cache: dict[BoundingBox, tuple[float, list[Aircraft]]] = {}

    def _auth_headers(self) -> dict[str, str]:
        if not (self.client_id and self.client_secret):
            return {}
        if self._token is None or self.clock() >= self._token[1]:
            response = self.client.post(
                TOKEN_URL,
                data={
                    "grant_type": "client_credentials",
                    "client_id": self.client_id,
                    "client_secret": self.client_secret,
                },
            )
            if response.status_code in (400, 401):
                raise SourceError(
                    "OpenSky rejected your credentials. Check the client id and secret."
                )
            response.raise_for_status()
            body = response.json()
            # Renew a minute early so a token never expires mid-request.
            expires = self.clock() + body.get("expires_in", 1800) - 60
            self._token = (body["access_token"], expires)
        return {"Authorization": f"Bearer {self._token[0]}"}

    def fetch(self, box: BoundingBox) -> list[Aircraft]:
        now = self.clock()
        self._cache = {
            key: hit
            for key, hit in self._cache.items()
            if now - hit[0] < self.cache_seconds
        }
        if box in self._cache:
            return self._cache[box][1]

        try:
            response = self.client.get(
                API_URL,
                params={
                    "lamin": box.lamin,
                    "lomin": box.lomin,
                    "lamax": box.lamax,
                    "lomax": box.lomax,
                },
                headers=self._auth_headers(),
            )
            if response.status_code == 429:
                wait = response.headers.get("X-Rate-Limit-Retry-After-Seconds")
                hint = f" Retry in {wait} seconds." if wait else ""
                raise SourceError(f"OpenSky rate limit reached.{hint}")
            response.raise_for_status()
            rows = response.json().get("states") or []
        except (httpx.HTTPError, ValueError, KeyError) as error:
            raise SourceError(f"Could not reach OpenSky: {error}") from error

        planes = [p for row in rows if (p := Aircraft.from_state_vector(row))]
        self._cache[box] = (now, planes)
        return planes


class AdsbFiSource:
    """Live data from adsb.fi: no account, one request per second, up to 250 NM."""

    name = "adsb.fi"
    max_radius_km = 250 * 1.852

    def __init__(
        self,
        cache_seconds: float = 10,
        client: httpx.Client | None = None,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.cache_seconds = cache_seconds
        self.client = client or httpx.Client(timeout=15)
        self.clock = clock
        self.sleep = sleep
        self._lock = threading.Lock()
        self._last_request: float | None = None
        self._cache: dict[BoundingBox, tuple[float, list[Aircraft]]] = {}

    def fetch(self, box: BoundingBox) -> list[Aircraft]:
        if box.circle is None:
            raise SourceError("adsb.fi needs a centre point and radius.")
        lat, lon, radius_km = box.circle
        distance = min(ceil(radius_km / 1.852), 250)
        with self._lock:
            now = self.clock()
            self._cache = {
                key: hit
                for key, hit in self._cache.items()
                if now - hit[0] < self.cache_seconds
            }
            if box in self._cache:
                return self._cache[box][1]
            if self._last_request is not None and now - self._last_request < 1:
                self.sleep(1 - (now - self._last_request))
            self._last_request = self.clock()
            url = f"{ADSBFI_URL}/lat/{lat:.4f}/lon/{lon:.4f}/dist/{distance}"
            try:
                response = self.client.get(url)
                if response.status_code == 429:
                    raise SourceError("adsb.fi rate limit reached. Try again shortly.")
                response.raise_for_status()
                body = response.json()
                items = body["ac"] if "ac" in body else body["aircraft"]
            except (httpx.HTTPError, ValueError, KeyError, TypeError) as error:
                raise SourceError(f"Could not reach adsb.fi: {error}") from error
            planes = [p for item in items or [] if (p := Aircraft.from_readsb(item))]
            self._cache[box] = (self.clock(), planes)
            return planes


class AutoSource:
    """adsb.fi for normal searches, OpenSky for areas too wide for it."""

    name = "auto"

    def __init__(self, near: AdsbFiSource, wide: OpenSkySource) -> None:
        self.near = near
        self.wide = wide

    def pick(self, radius_km: float) -> Source:
        return self.near if radius_km <= self.near.max_radius_km else self.wide

    def fetch(self, box: BoundingBox) -> list[Aircraft]:
        radius_km = box.circle[2] if box.circle else float("inf")
        return self.pick(radius_km).fetch(box)


class DemoSource:
    """Made-up flights that drift across the box. Works offline."""

    name = "demo"

    def __init__(
        self,
        count: int = 25,
        seed: int = 7,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.count = count
        self.seed = seed
        self.clock = clock

    def fetch(self, box: BoundingBox) -> list[Aircraft]:
        rng = random.Random(self.seed)
        height = box.lamax - box.lamin
        width = box.lomax - box.lomin
        now = self.clock()
        planes = []
        for index in range(self.count):
            start_x, start_y = rng.random(), rng.random()
            # Fraction of the box crossed per second, east and north.
            vx, vy = rng.uniform(-1, 1) / 900, rng.uniform(-1, 1) / 900
            x = (start_x + vx * now) % 1
            y = (start_y + vy * now) % 1
            heading = _heading(vx * width, vy * height, box)
            planes.append(
                Aircraft(
                    icao24=f"demo{index:02x}",
                    callsign=f"DEMO{index + 1:03d}",
                    country="Simulated",
                    lat=box.lamin + y * height,
                    lon=box.lomin + x * width,
                    altitude_m=float(rng.randrange(1500, 11800, 100)),
                    speed_ms=float(rng.randrange(120, 260)),
                    heading_deg=heading,
                    vertical_ms=rng.choice([-8.0, 0.0, 0.0, 0.0, 8.0]),
                    on_ground=False,
                )
            )
        return planes


def _heading(dlon: float, dlat: float, box: BoundingBox) -> float:
    mid = radians((box.lamin + box.lamax) / 2)
    return degrees(atan2(dlon * cos(mid), dlat)) % 360

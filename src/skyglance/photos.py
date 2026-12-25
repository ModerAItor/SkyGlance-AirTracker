"""Aircraft details and livery photos from hexdb.io."""

from __future__ import annotations

import time

import httpx

from .sources import SourceError

API_URL = "https://hexdb.io/api/v2/aircraft/"
CACHE_SECONDS = 24 * 60 * 60  # the data changes at most once a day


class PhotoLookup:
    def __init__(self, client: httpx.Client | None = None) -> None:
        self.client = client or httpx.Client(timeout=10, follow_redirects=True)
        self._cache: dict[str, tuple[float, dict | None]] = {}

    def lookup(self, icao24: str) -> dict | None:
        """Details for one aircraft, or None if hexdb does not know it."""
        key = icao24.lower()
        hit = self._cache.get(key)
        if hit and time.monotonic() - hit[0] < CACHE_SECONDS:
            return hit[1]
        try:
            response = self.client.get(API_URL + key)
            if response.status_code == 404:
                details = None
            else:
                response.raise_for_status()
                details = _parse(response.json())
        except (httpx.HTTPError, ValueError) as error:
            raise SourceError(f"Could not reach hexdb.io: {error}") from error
        self._cache[key] = (time.monotonic(), details)
        return details


def _parse(body: dict) -> dict:
    images = body.get("images") or {}
    if isinstance(images, list):
        images = images[0] if images else {}
    return {
        "registration": body.get("registration") or "",
        "type": body.get("type") or "",
        "operator": body.get("registered_owner") or "",
        "thumbnail": images.get("thumbnail"),
        "photographer": images.get("photographer"),
        "link": images.get("link"),
    }

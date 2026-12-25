"""FastAPI app: one JSON endpoint and a static map page."""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI, HTTPException, Query
from fastapi import Path as PathParam
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from . import __version__
from .photos import PhotoLookup
from .service import MAX_RADIUS_KM, nearby
from .sources import AutoSource, Source, SourceError

STATIC = Path(__file__).parent / "static"


def create_app(
    source: Source,
    lat: float,
    lon: float,
    radius_km: float,
    photos: PhotoLookup | None = None,
) -> FastAPI:
    photos = photos or PhotoLookup()
    app = FastAPI(title="Skyglance", version=__version__)

    @app.get("/api/config")
    def config() -> dict:
        return {"lat": lat, "lon": lon, "radius_km": radius_km, "source": source.name}

    @app.get("/api/aircraft")
    def aircraft(
        lat: float = Query(ge=-90, le=90),
        lon: float = Query(ge=-180, le=180),
        radius_km: float = Query(150, gt=0, le=MAX_RADIUS_KM),
    ) -> dict:
        try:
            planes = nearby(source, lat, lon, radius_km)
        except SourceError as error:
            raise HTTPException(status_code=502, detail=str(error)) from error
        used = source.pick(radius_km) if isinstance(source, AutoSource) else source
        return {"source": used.name, "aircraft": planes}

    @app.get("/api/aircraft/{icao24}")
    def details(icao24: str = PathParam(pattern="^[0-9a-fA-F]{6}$")) -> dict:
        try:
            return {"details": photos.lookup(icao24)}
        except SourceError as error:
            raise HTTPException(status_code=502, detail=str(error)) from error

    @app.get("/")
    def index() -> FileResponse:
        return FileResponse(STATIC / "index.html")

    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    return app

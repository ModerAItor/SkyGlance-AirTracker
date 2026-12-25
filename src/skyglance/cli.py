"""Command line interface: `skyglance serve` and `skyglance list`."""

from __future__ import annotations

import argparse
import sys
import threading
import time
import webbrowser

from .service import MAX_RADIUS_KM, nearby
from .sources import AdsbFiSource, AutoSource, DemoSource, OpenSkySource, SourceError

# Thessaloniki, Greece. Change with --lat and --lon.
DEFAULT_LAT = 40.6401
DEFAULT_LON = 22.9444


def build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--lat", type=float, default=DEFAULT_LAT)
    common.add_argument("--lon", type=float, default=DEFAULT_LON)
    common.add_argument("--radius", type=float, default=150, help=f"km, up to {MAX_RADIUS_KM}")
    common.add_argument("--demo", action="store_true", help="simulated flights")

    parser = argparse.ArgumentParser(prog="skyglance", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    serve = commands.add_parser("serve", parents=[common], help="open the live map")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8000)
    serve.add_argument("--open", action="store_true", help="open the map in a browser")
    commands.add_parser("list", parents=[common], help="print nearby aircraft")
    return parser


def open_when_ready(server, url: str, timeout: float = 15) -> bool:
    """Open the browser once the server is listening, and not if it never does."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if server.started:
            webbrowser.open(url)
            return True
        time.sleep(0.1)
    return False


def format_table(planes: list[dict]) -> str:
    header = f"{'CALLSIGN':<10}{'DIST km':>8}{'BRG':>6}{'ALT m':>8}{'km/h':>7}  COUNTRY/TYPE"
    lines = [header]
    for p in planes:
        altitude = "ground" if p["on_ground"] else _number(p["altitude_m"])
        speed = None if p["speed_ms"] is None else p["speed_ms"] * 3.6
        lines.append(
            f"{p['callsign'] or p['icao24']:<10}{p['distance_km']:>8.1f}"
            f"{p['bearing_deg']:>6}{altitude:>8}{_number(speed):>7}  {p['country'] or p['type']}"
        )
    return "\n".join(lines)


def _number(value: float | None) -> str:
    return "-" if value is None else f"{value:.0f}"


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not (-90 <= args.lat <= 90 and -180 <= args.lon <= 180):
        parser.error("latitude or longitude is out of range")
    if not 0 < args.radius <= MAX_RADIUS_KM:
        parser.error(f"--radius must be above 0 and at most {MAX_RADIUS_KM}")
    try:
        source = DemoSource() if args.demo else AutoSource(AdsbFiSource(), OpenSkySource())
    except SourceError as error:
        print(error, file=sys.stderr)
        return 1
    if not args.demo:
        signed_in = source.wide.client_id and source.wide.client_secret
        mode = "with your API client" if signed_in else "anonymously"
        print(
            f"Live data: adsb.fi (https://adsb.fi). Above 463 km: OpenSky {mode}.",
            file=sys.stderr,
        )

    if args.command == "serve":
        import uvicorn

        from .web import create_app

        app = create_app(source, args.lat, args.lon, args.radius)
        server = uvicorn.Server(uvicorn.Config(app, host=args.host, port=args.port))
        if args.open:
            host = "127.0.0.1" if args.host == "0.0.0.0" else args.host
            url = f"http://{host}:{args.port}"
            threading.Thread(target=open_when_ready, args=(server, url), daemon=True).start()
        server.run()
        return 0

    try:
        planes = nearby(source, args.lat, args.lon, args.radius)
    except SourceError as error:
        print(error, file=sys.stderr)
        return 1
    if args.demo:
        print("DEMO MODE: these flights are simulated.")
    print(format_table(planes) if planes else "No aircraft found.")
    return 0

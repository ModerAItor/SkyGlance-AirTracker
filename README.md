# ✈️ Skyglance

See which aircraft are flying around you, on a live map or in your terminal.

## Features

- Live map with rotating plane icons, trails and callsign filter
- Click anywhere to watch a different patch of sky (radius 25 to 2000 km)
- Click a plane to see a photo of its livery, operator, type and registration
- `skyglance list` prints nearby aircraft in the terminal
- Demo mode that needs no flight data connection
- Caches responses and pauses in hidden tabs to save API credits

## Quick start

Requires Python 3.10 or newer.

**One-click:** double-click `run.bat` (Windows) or `run.command` (macOS), or run
`python3 run.py`. It installs on first use, starts the server and opens your
browser. Add `--demo` for simulated flights. Close the window to stop it.

**Manual:**

```bash
python -m venv .venv
source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -e .

skyglance serve --demo         # then open http://127.0.0.1:8000
skyglance serve                # live data
skyglance list --lat 51.47 --lon -0.45 --radius 50
```

The default location is Thessaloniki, Greece. The map page loads Leaflet and
OpenStreetMap tiles from the internet, including in demo mode.

## Live data and credentials

Up to 463 km, positions come from [adsb.fi](https://adsb.fi/). It needs no
account, allows one request per second, and is for personal, non-commercial use.

Wider searches use the [OpenSky Network](https://opensky-network.org/), which
works anonymously with a small daily quota. For a larger one, create an API
client on your OpenSky account page, download `credentials.json` and put it in
the project folder. It is listed in `.gitignore`, so keep that name and never
commit it. Alternatively, set environment variables:

```bash
export OPENSKY_CLIENT_ID=...
export OPENSKY_CLIENT_SECRET=...
```

OpenSky data is for research and non-commercial use; read their
[terms](https://opensky-network.org/about/terms-of-use). Coverage depends on
volunteer receivers, so some aircraft will be missing. Do not use this for
navigation.

## Photos

Photos come from [Planespotters.net](https://www.planespotters.net/), looked up
by hex code and then by registration, with [hexdb.io](https://hexdb.io/) as a
last resort. Aircraft details come from hexdb.io. Not every aircraft has a
photo, and one can show an older paint scheme. Your browser loads Planespotters
photos directly; they are credited, linked and never stored. hexdb.io is free
for personal and hobby use; a public deployment needs their paid plan.

Radii above 463 km refresh every 60 seconds, but large areas still use up the
anonymous OpenSky quota quickly.

## API

`GET /api/aircraft?lat=40.64&lon=22.94&radius_km=150`

Returns aircraft sorted by distance. Interactive docs are at `/docs`.

## How it fits together

```
sources.py  adsb.fi, OpenSky, simulator
models.py   data types and geometry
service.py  filtering and sorting
web.py      JSON API + static map (static/)
cli.py      `serve` and `list`
```

## Development

```bash
pip install -e ".[dev]"
ruff check .
pytest
```

## Ideas for contributions

Airline and route lookup, altitude colouring, overhead-flight notifications.

## License

MIT (code only; flight data and map tiles have their own terms).

import httpx
import pytest
from fastapi.testclient import TestClient

from skyglance.cli import main, open_when_ready
from skyglance.models import Aircraft, BoundingBox, bearing_deg, distance_km
from skyglance.photos import PhotoLookup
from skyglance.service import nearby
from skyglance.sources import (
    TOKEN_URL,
    AdsbFiSource,
    AutoSource,
    DemoSource,
    OpenSkySource,
    SourceError,
)
from skyglance.web import create_app

BOX = BoundingBox(40, 22, 41, 23)
ROW = ["abc123", "TEST1   ", "Greece", 0, 0, 22.9, 40.6,
       9000.0, False, 230.0, 90.0, 0.0, None, 9100.0, None, False, 0]


def opensky(handler, **kwargs):
    client = httpx.Client(transport=httpx.MockTransport(handler))
    kwargs.setdefault("client_id", None)
    return OpenSkySource(client=client, **kwargs)


@pytest.fixture(autouse=True)
def no_real_credentials(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("OPENSKY_CLIENT_ID", raising=False)
    monkeypatch.delenv("OPENSKY_CLIENT_SECRET", raising=False)


def test_distance_and_bearing():
    assert distance_km(0, 0, 0, 1) == pytest.approx(111.19, abs=0.1)
    assert bearing_deg(0, 0, 0, 1) == pytest.approx(90)
    assert bearing_deg(0, 0, 1, 0) == pytest.approx(0)


def test_box_contains_radius():
    box = BoundingBox.around(40, 22, 100)
    assert distance_km(40, 22, box.lamax, 22) == pytest.approx(100, abs=0.1)
    assert distance_km(40, 22, 40, box.lomax) == pytest.approx(100, abs=0.5)


def test_invalid_box():
    with pytest.raises(ValueError):
        BoundingBox(41, 22, 40, 23)


def test_parse_state_vector():
    plane = Aircraft.from_state_vector(ROW)
    assert (plane.callsign, plane.lat, plane.lon) == ("TEST1", 40.6, 22.9)


def test_parse_skips_missing_position():
    assert Aircraft.from_state_vector(ROW[:5] + [None, None] + ROW[7:]) is None


def test_fetch_is_cached_then_expires():
    calls, now = [], [0.0]

    def handler(request):
        calls.append(request)
        return httpx.Response(200, json={"states": [ROW]})

    source = opensky(handler, clock=lambda: now[0])
    assert len(source.fetch(BOX)) == 1
    source.fetch(BOX)
    assert len(calls) == 1
    now[0] = 16
    source.fetch(BOX)
    assert len(calls) == 2


def test_null_states_means_empty_sky():
    source = opensky(lambda r: httpx.Response(200, json={"states": None}))
    assert source.fetch(BOX) == []


def test_token_is_sent_and_reused():
    calls = []

    def handler(request):
        calls.append(str(request.url))
        if str(request.url) == TOKEN_URL:
            return httpx.Response(200, json={"access_token": "t0k", "expires_in": 1800})
        assert request.headers["Authorization"] == "Bearer t0k"
        return httpx.Response(200, json={"states": []})

    source = opensky(handler, client_id="id", client_secret="secret", cache_seconds=0)
    source.fetch(BOX)
    source.fetch(BOX)
    assert calls.count(TOKEN_URL) == 1


@pytest.mark.parametrize("status,message", [(429, "rate limit"), (500, "Could not reach")])
def test_http_errors_are_readable(status, message):
    source = opensky(lambda r: httpx.Response(status))
    with pytest.raises(SourceError, match=message):
        source.fetch(BOX)


def test_nearby_is_filtered_and_sorted():
    planes = nearby(DemoSource(count=200, clock=lambda: 1000), 40.6, 22.9, 100)
    distances = [p["distance_km"] for p in planes]
    assert distances and distances == sorted(distances)
    assert max(distances) <= 100


def test_demo_flights_move():
    first = DemoSource(clock=lambda: 0).fetch(BOX)
    later = DemoSource(clock=lambda: 30).fetch(BOX)
    assert first[0].icao24 == later[0].icao24
    assert first[0].lat != later[0].lat


def test_api_and_pages():
    client = TestClient(create_app(DemoSource(), 40.6, 22.9, 150))
    assert client.get("/").status_code == 200
    assert client.get("/static/app.js").status_code == 200
    assert client.get("/api/config").json()["source"] == "demo"
    response = client.get("/api/aircraft", params={"lat": 40.6, "lon": 22.9})
    assert response.status_code == 200
    assert client.get("/api/aircraft", params={"lat": 99, "lon": 0}).status_code == 422


def test_api_reports_upstream_failure():
    source = opensky(lambda r: httpx.Response(429))
    client = TestClient(create_app(source, 40.6, 22.9, 150))
    response = client.get("/api/aircraft", params={"lat": 40.6, "lon": 22.9})
    assert response.status_code == 502
    assert "rate limit" in response.json()["detail"]


def test_cli_list(capsys):
    assert main(["list", "--demo", "--radius", "300"]) == 0
    out = capsys.readouterr().out
    assert "simulated" in out and "CALLSIGN" in out


def test_browser_opens_only_when_server_is_ready(monkeypatch):
    opened = []
    monkeypatch.setattr("webbrowser.open", opened.append)

    class Server:
        started = True

    assert open_when_ready(Server(), "http://x")
    Server.started = False
    assert not open_when_ready(Server(), "http://y", timeout=0.2)
    assert opened == ["http://x"]


def test_wide_radius():
    client = TestClient(create_app(DemoSource(), 40.6, 22.9, 150))
    params = {"lat": 40.6, "lon": 22.9, "radius_km": 2000}
    assert client.get("/api/aircraft", params=params).status_code == 200
    assert client.get("/api/aircraft", params=params | {"radius_km": 2001}).status_code == 422
    box = BoundingBox.around(89, 0, 500)
    assert (box.lomin, box.lomax) == (-180, 180)


def test_photo_lookup_is_cached():
    calls = []
    body = {
        "registration": "G-TEST",
        "type": "A320",
        "registered_owner": "Test Air",
        "images": {
            "thumbnail": "https://example.org/t.jpg",
            "link": "https://example.org/p",
            "photographer": "Ann",
        },
    }

    def handler(request):
        calls.append(request)
        return httpx.Response(200, json=body)

    photos = PhotoLookup(client=httpx.Client(transport=httpx.MockTransport(handler)))
    client = TestClient(create_app(DemoSource(), 40.6, 22.9, 150, photos))
    for _ in range(2):
        details = client.get("/api/aircraft/abc123").json()["details"]
    assert (details["operator"], details["photographer"]) == ("Test Air", "Ann")
    assert len(calls) == 1
    assert client.get("/api/aircraft/nothex").status_code == 422


def test_unknown_aircraft_has_no_details():
    transport = httpx.MockTransport(lambda r: httpx.Response(404))
    assert PhotoLookup(client=httpx.Client(transport=transport)).lookup("abc123") is None


@pytest.mark.parametrize(
    "text",
    ['{"clientId": "a", "clientSecret": "b"}', '{"client_id": "a", "client_secret": "b"}'],
)
def test_credentials_file(tmp_path, text):
    (tmp_path / "credentials.json").write_text(text)
    source = OpenSkySource()
    assert (source.client_id, source.client_secret) == ("a", "b")


def test_rejected_credentials_are_explained():
    source = opensky(lambda r: httpx.Response(401), client_id="a", client_secret="b")
    with pytest.raises(SourceError, match="rejected your credentials"):
        source.fetch(BOX)


def test_adsbfi_converts_units_and_respects_rate_limit():
    item = {"hex": "abc123", "flight": "TEST1 ", "lat": 40.6, "lon": 22.9,
            "alt_baro": 10000, "gs": 100, "baro_rate": 600, "t": "A320"}
    urls, waits = [], []

    def handler(request):
        urls.append(str(request.url))
        return httpx.Response(200, json={"ac": [item, {"hex": "nopos"}]})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    source = AdsbFiSource(client=client, clock=lambda: 5.0, sleep=waits.append)
    [plane] = source.fetch(BoundingBox.around(40.6, 22.9, 100))
    assert plane.altitude_m == pytest.approx(3048)
    assert plane.speed_ms == pytest.approx(51.44, abs=0.01)
    assert plane.vertical_ms == pytest.approx(3.048)
    assert urls[0].endswith("/v3/lat/40.6000/lon/22.9000/dist/54")
    source.fetch(BoundingBox.around(41, 22.9, 100))
    assert waits == [1]


def test_wide_searches_use_opensky():
    near = AdsbFiSource()
    wide = opensky(lambda r: httpx.Response(200, json={"states": [ROW]}))
    auto = AutoSource(near, wide)
    assert auto.pick(463) is near
    assert len(auto.fetch(BoundingBox.around(40.6, 22.9, 1000))) == 1

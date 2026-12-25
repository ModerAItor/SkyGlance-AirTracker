"use strict";

const REFRESH_MS = 20000;
const WIDE_REFRESH_MS = 60000; // large areas cost more API credits
const LIST_LIMIT = 200;
const TRAIL_POINTS = 30;

const $ = (id) => document.getElementById(id);
const state = { center: null, radius: 150, planes: [], selected: null, trails: new Map(), request: 0 };
const markers = new Map();
let map, circle, trailLine, timer;

// External data goes into the page as text nodes, never as HTML.
function element(tag, text) {
  const node = document.createElement(tag);
  node.textContent = text;
  return node;
}

function describe(p) {
  const altitude = p.on_ground ? "on ground"
    : p.altitude_m == null ? "altitude unknown" : `${Math.round(p.altitude_m).toLocaleString()} m`;
  const speed = p.speed_ms == null ? "speed unknown" : `${Math.round(p.speed_ms * 3.6)} km/h`;
  const trend = p.vertical_ms > 1 ? " ↑" : p.vertical_ms < -1 ? " ↓" : "";
  return `${altitude}${trend} · ${speed} · ${p.distance_km} km away`;
}

const nameOf = (p) => p.callsign || p.icao24;
const originOf = (p) => p.country || [p.type, p.registration].filter(Boolean).join(" ");

function matches(p) {
  const needle = $("search").value.trim().toLowerCase();
  return !needle || `${nameOf(p)} ${originOf(p)}`.toLowerCase().includes(needle);
}

function icon(p) {
  // The ✈ glyph points east in most fonts, so subtract 90 degrees.
  const angle = Math.round((p.heading_deg ?? 90) - 90);
  return L.divIcon({
    className: "plane",
    iconSize: [24, 24],
    html: `<span style="transform: rotate(${angle}deg)">✈\uFE0E</span>`,
  });
}

function select(id) {
  state.selected = id;
  showDetails(id);
  const plane = state.planes.find((p) => p.icao24 === id);
  if (plane) map.panTo([plane.lat, plane.lon]);
  render();
}

function link(url, text) {
  const node = element("a", text);
  // Only web addresses from the lookup service become links.
  if (/^https?:\/\//.test(url)) node.href = url;
  node.target = "_blank";
  node.rel = "noopener"; // no nofollow: photo credits must be real links
  return node;
}

const PHOTO_API = "https://api.planespotters.net/pub/photos";
const PHOTO_CACHE_MS = 24 * 60 * 60 * 1000; // the longest their terms allow
const photoCache = new Map();

// Planespotters requires the browser to ask directly and to use its URLs unchanged.
async function planespotters(kind, value) {
  const url = `${PHOTO_API}/${kind}/${encodeURIComponent(value)}`;
  const hit = photoCache.get(url);
  if (hit && Date.now() - hit.time < PHOTO_CACHE_MS) return hit.photo;
  try {
    const response = await fetch(url);
    if (!response.ok) return null;
    const found = (await response.json()).photos?.[0];
    const src = found?.thumbnail_large?.src ?? found?.thumbnail?.src;
    const photo = src && found.link
      ? { thumbnail: src, link: found.link, photographer: found.photographer } : null;
    photoCache.set(url, { time: Date.now(), photo });
    return photo;
  } catch {
    return null; // fall through to the next source
  }
}

async function lookupDetails(id) {
  const response = await fetch(`/api/aircraft/${id}`);
  const body = await response.json();
  if (!response.ok) throw new Error(body.detail);
  return body.details;
}

async function showDetails(id) {
  const panel = $("details");
  panel.hidden = false;
  if (!/^[0-9a-f]{6}$/i.test(id)) {
    panel.replaceChildren(element("p", "No photo lookup for this aircraft."));
    return;
  }
  panel.replaceChildren(element("p", "Looking for a photo…"));
  const plane = state.planes.find((p) => p.icao24 === id);
  // hexdb supplies operator and type, and is the last resort for a photo.
  const [byHex, details] = await Promise.all([
    planespotters("hex", id),
    lookupDetails(id).catch(() => null),
  ]);
  const registration = plane?.registration || details?.registration;
  let photo = byHex;
  if (!photo && registration) photo = await planespotters("reg", registration);
  if (!photo && details?.thumbnail && details.link) photo = details;

  const content = [];
  if (photo) {
    const image = document.createElement("img");
    image.src = photo.thumbnail;
    image.alt = `Photo of ${registration || id}`;
    const anchor = link(photo.link, "");
    anchor.append(image);
    content.push(anchor, element("small", `Photo © ${photo.photographer || "see photo page"}`));
  } else {
    content.push(element("p", "No photo found for this aircraft."));
  }
  const facts = [details?.operator, details?.type || plane?.type, registration];
  if (facts.some(Boolean)) content.push(element("p", facts.filter(Boolean).join(" · ")));
  if (state.selected === id) panel.replaceChildren(...content); // ignore stale replies
}

function render() {
  const visible = state.planes.filter(matches);
  const ids = new Set(visible.map((p) => p.icao24));

  for (const [id, marker] of markers) {
    if (!ids.has(id)) { marker.remove(); markers.delete(id); }
  }
  for (const p of visible) {
    let marker = markers.get(p.icao24);
    if (!marker) {
      marker = L.marker([p.lat, p.lon]).addTo(map).on("click", () => select(p.icao24));
      marker.bindTooltip("");
      markers.set(p.icao24, marker);
    }
    marker.setLatLng([p.lat, p.lon]).setIcon(icon(p));
    marker.setTooltipContent(element("span", `${nameOf(p)}: ${describe(p)}`));
  }

  $("flights").replaceChildren(...visible.slice(0, LIST_LIMIT).map((p) => {
    const button = element("button", "");
    button.append(element("strong", nameOf(p)), " ", element("small", originOf(p)),
      document.createElement("br"), element("small", describe(p)));
    button.className = p.icao24 === state.selected ? "selected" : "";
    button.addEventListener("click", () => select(p.icao24));
    const item = document.createElement("li");
    item.append(button);
    return item;
  }));

  trailLine.setLatLngs(ids.has(state.selected) ? state.trails.get(state.selected) ?? [] : []);
}

async function refresh() {
  clearTimeout(timer);
  const request = ++state.request;
  const query = new URLSearchParams({ ...state.center, radius_km: state.radius });
  try {
    const response = await fetch(`/api/aircraft?${query}`);
    const body = await response.json();
    if (request !== state.request) return; // a newer request has replaced this one
    if (!response.ok) throw new Error(body.detail);
    state.planes = body.aircraft;
    for (const p of state.planes) {
      const trail = state.trails.get(p.icao24) ?? [];
      trail.push([p.lat, p.lon]);
      state.trails.set(p.icao24, trail.slice(-TRAIL_POINTS));
    }
    const count = ` · ${state.planes.length} aircraft`;
    if (body.source === "demo") {
      $("status").textContent = `DEMO: simulated flights${count}`;
    } else {
      const credit = body.source === "adsb.fi"
        ? link("https://adsb.fi", "adsb.fi") : link("https://opensky-network.org", "OpenSky Network");
      $("status").replaceChildren("Live data: ", credit, count);
    }
    render();
  } catch (error) {
    if (request !== state.request) return;
    $("status").textContent = `Update failed: ${error.message}`;
  }
  // Skip polling in hidden tabs to save API credits.
  if (!document.hidden) timer = setTimeout(refresh, state.radius > 463 ? WIDE_REFRESH_MS : REFRESH_MS);
}

function moveTo(lat, lon) {
  state.center = { lat: lat.toFixed(4), lon: lon.toFixed(4) };
  state.trails.clear();
  circle.setLatLng([lat, lon]).setRadius(state.radius * 1000);
  refresh();
}

async function start() {
  const config = await (await fetch("/api/config")).json();
  state.radius = config.radius_km;
  map = L.map("map").setView([config.lat, config.lon], 8);
  L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
    maxZoom: 18,
    attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
  }).addTo(map);
  circle = L.circle([config.lat, config.lon], { radius: state.radius * 1000, fill: false, color: "#3b6ea8" }).addTo(map);
  trailLine = L.polyline([], { color: "#e85d04", weight: 3 }).addTo(map);

  $("radius").value = state.radius;
  $("radius-label").textContent = `${state.radius} km`;
  $("radius").addEventListener("input", (e) => { $("radius-label").textContent = `${e.target.value} km`; });
  $("radius").addEventListener("change", (e) => {
    state.radius = Number(e.target.value);
    circle.setRadius(state.radius * 1000);
    map.fitBounds(circle.getBounds());
    refresh();
  });
  $("search").addEventListener("input", render);
  map.on("click", (e) => { const p = e.latlng.wrap(); moveTo(p.lat, p.lng); });
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) clearTimeout(timer); else refresh();
  });
  moveTo(config.lat, config.lon);
}

start();

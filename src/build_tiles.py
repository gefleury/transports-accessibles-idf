"""Build site/data/ web assets from data/processed/*.geojson.

Packaging step of the pipeline:
- transports.pmtiles — vector tiles (layers `lines` and `stops`) served
  statically to the map;
- lines.json — one record per transport line (name, mode, bounding box,
  accessibility counts, overall and per city, and what tells it apart from
  lines of the same name), plus the city labels, used
  by the sidebar to build the filter widgets, and the stops whose lines
  have different statuses (colored "partial" on the map).

Requires tippecanoe (https://github.com/felt/tippecanoe).
Run from the repo root:

    python src/build_tiles.py
"""

import json
import shutil
import subprocess
import sys
import tempfile
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

LINES_SRC = Path("data/processed/lines.geojson")
STOPS_SRC = Path("data/processed/stops.geojson")
OUT_PATH = Path("site/data/transports.pmtiles")
LINES_JSON_PATH = Path("site/data/lines.json")

# Per-line attributes exposed to the sidebar in lines.json.
LINES_JSON_ATTRIBUTES = [
    "route_id",
    "route_long_name",
    "mode",
    "count_accessible",
    "count_partial",
    "count_inaccessible",
    "count_unknown",
    "bus_period",
    "bus_service",
    "bus_type",
]

# Zoom range of the generated tiles. Below MIN_ZOOM the map shows only the
# basemap; above MAX_ZOOM MapLibre reuses the last tiles (overzooming), so
# 13 is enough detail while keeping the file small.
MIN_ZOOM_LINES = 5
MAX_ZOOM = 13
# Every stop is kept from this zoom up (-r1, no thinning) and the frontend
# hides the stops layer below it: stops are either all shown or all hidden,
# never a zoom-dependent subset. 9 is the lowest zoom where full tiles still
# fit tippecanoe's 500 kB tile-size limit (the build fails loudly otherwise).
MIN_ZOOM_STOPS = 9

# Attributes kept in the tiles — everything else is dropped to keep them small.
LINES_ATTRIBUTES = [
    "route_id",
    "route_short_name",
    "route_long_name",
    "mode",
    "operatorname",
    "route_color",
    "count_accessible",
    "count_partial",
    "count_inaccessible",
    "count_unknown",
]
STOPS_ATTRIBUTES = [
    "stop_id",
    "stop_name",
    "id",
    "route_long_name",
    "mode",
    "ArRAccessibility",
    "access_detail",
    "nom_commune",
    "streetview_lng",
    "streetview_lat",
]

# One tiling specification per tile layer.
# - lines: thin dense areas out at low zooms if a tile would exceed the size
#   limit (geometry is simplified per zoom anyway);
# - stops: -r1 disables tippecanoe's default point thinning at low zooms, so
#   the browser can show all stops or none, never a zoom-dependent subset.
LAYERS = [
    {
        "src": LINES_SRC,
        "layer": "lines",
        "min_zoom": MIN_ZOOM_LINES,
        "attributes": LINES_ATTRIBUTES,
        "extra": ["--drop-densest-as-needed"],
    },
    {
        "src": STOPS_SRC,
        "layer": "stops",
        "min_zoom": MIN_ZOOM_STOPS,
        "attributes": STOPS_ATTRIBUTES,
        "extra": ["-r1"],
    },
]


def find_tool(name: str) -> str:
    """Locate a tippecanoe executable on PATH or in ~/.local/bin."""
    found = shutil.which(name)
    if found:
        return found
    local = Path.home() / ".local" / "bin" / name
    if local.is_file():
        return str(local)
    sys.exit(f"error: {name} not found (PATH or ~/.local/bin) — see README")


def run(cmd: list[str]) -> None:
    """Echo then execute a command, failing loudly on a non-zero exit."""
    print("+", " ".join(cmd))
    subprocess.run(cmd, check=True)


def build_layer(tippecanoe: str, spec: dict, out: Path) -> None:
    """Tile one GeoJSON source into a single-layer PMTiles file."""
    run(
        [
            tippecanoe,
            "-o",
            str(out),
            "--force",
            f"--layer={spec['layer']}",
            f"--minimum-zoom={spec['min_zoom']}",
            f"--maximum-zoom={MAX_ZOOM}",
            *spec["extra"],
            *[f"--include={attr}" for attr in spec["attributes"]],
            str(spec["src"]),
        ]
    )


def city_label(name: str, code_insee: str) -> str:
    """A city as listed in the sidebar: its name and département, e.g.
    "Orly (94)" — the département tells apart homonyms such as
    Marolles-en-Brie (77) and Marolles-en-Brie (94)."""
    return f"{name} ({code_insee[:2]})"


def line_cities(stops: list[dict]) -> tuple[dict, dict]:
    """Per-line stop counts by city and accessibility status, and city labels.

    Takes the stops' GeoJSON properties. Returns {route id: {INSEE code:
    {status: count}}}, with only non-zero counts, so the sidebar can tell
    whether a line has a stop matching the selected accessibility in each
    selected city; and {INSEE code: label}.
    """
    counts = defaultdict(lambda: defaultdict(Counter))
    labels = {}
    for stop in stops:
        code = stop["code_insee"]
        counts[stop["id"]][code][stop["ArRAccessibility"]] += 1
        labels[code] = city_label(stop["nom_commune"], code)
    per_line = {
        line: {code: dict(statuses) for code, statuses in cities.items()}
        for line, cities in counts.items()
    }
    return per_line, labels


def mixed_stops(stops: list[dict]) -> dict[str, dict[str, str]]:
    """Stops whose lines have different known statuses, e.g. Châtelet - Les
    Halles: RER A and B partial, RER D not accessible.

    Takes the stops' GeoJSON properties. Returns {stop_id: {route id:
    status}}. Each line of a stop is a separate feature, stacked at the
    same point: the frontend draws such a stop in the "partial" color when
    the lines it shows have different statuses, rather than whichever
    feature happens to be on top. "unknown" is left out: a known status
    alongside it isn't contradicted (thousands of bus stops), and the map
    already draws known statuses on top.
    """
    statuses = defaultdict(dict)
    for stop in stops:
        if stop["ArRAccessibility"] != "unknown":
            statuses[stop["stop_id"]][stop["id"]] = stop["ArRAccessibility"]
    return {
        stop_id: lines for stop_id, lines in statuses.items()
        if len(set(lines.values())) > 1
    }


def bbox(points) -> list[float]:
    """Bounding box of (lng, lat) points, [west, south, east, north]. 4
    decimals: ~10 m, plenty for framing the map, and a smaller lines.json."""
    lngs, lats = zip(*points)
    return [round(v, 4) for v in (min(lngs), min(lats), max(lngs), max(lats))]


def line_bbox(geometry: dict) -> list[float]:
    """A line's bounding box: the map zooms to the lines serving the
    selected cities."""
    lines = geometry["coordinates"]
    if geometry["type"] == "LineString":
        lines = [lines]
    return bbox(point for line in lines for point in line)


def city_bboxes(stops: list[dict]) -> dict[str, list[float]]:
    """Each city's bounding box, from its stops' GeoJSON features: the map
    frames the selected cities themselves when no shown line serves them
    (e.g. only stops of an accessibility left unticked)."""
    points = defaultdict(list)
    for stop in stops:
        points[stop["properties"]["code_insee"]].append(stop["geometry"]["coordinates"])
    return {code: bbox(city_points) for code, city_points in points.items()}


def name_details(lines: list[dict]) -> dict[str, str]:
    """What tells a line apart from lines of the same mode and name (e.g. two
    bus lines "1"): its network, or its operator if it has none. Only for
    names shared by lines with different details: route_id → detail.
    """
    detail = {line["route_id"]: line.get("networkname") or line.get("operatorname")
              for line in lines}
    shared = defaultdict(list)
    for line in lines:
        shared[(line["mode"], line["route_long_name"])].append(line["route_id"])
    return {route_id: detail[route_id]
            for route_ids in shared.values()
            if len({detail[r] for r in route_ids}) > 1
            for route_id in route_ids}


def write_lines_json(src: Path, stops_src: Path, out: Path) -> None:
    """Extract one sidebar record per line from the lines GeoJSON, with its
    bounding box, and its stop counts per city from the stops GeoJSON.

    Lines with a null geometry cannot be drawn (tippecanoe skips them too),
    so they are excluded to keep the sidebar consistent with the map.

    `updated_on` is the modification date of the processed file, i.e. the
    last run of prepare_data.py — which in CI is also the download date of
    the raw data. The frontend shows it as the data-freshness date.
    """
    with src.open() as f:
        features = json.load(f)["features"]
    with stops_src.open() as f:
        stop_features = json.load(f)["features"]
    stop_properties = [feat["properties"] for feat in stop_features]
    cities_per_line, city_labels = line_cities(stop_properties)
    features = [feat for feat in features if feat["geometry"] is not None]
    details = name_details([feat["properties"] for feat in features])
    records = [
        {attr: feat["properties"].get(attr) for attr in LINES_JSON_ATTRIBUTES}
        | {"name_detail": details.get(feat["properties"]["route_id"]),
           "bbox": line_bbox(feat["geometry"]),
           "cities": cities_per_line.get(feat["properties"]["route_id"], {})}
        for feat in features
    ]
    payload = {
        "updated_on": date.fromtimestamp(src.stat().st_mtime).isoformat(),
        "cities": city_labels,
        "city_bboxes": city_bboxes(stop_features),
        "mixed_stops": mixed_stops(stop_properties),
        "lines": records,
    }
    with out.open("w") as f:
        json.dump(payload, f, ensure_ascii=False, separators=(",", ":"))
    print(f"wrote {out} ({len(records)} lines, {out.stat().st_size / 1e3:.0f} kB)")


def main() -> None:
    """Build all site/data/ web assets from the processed GeoJSON files."""
    tippecanoe = find_tool("tippecanoe")
    tile_join = find_tool("tile-join")

    for src in (LINES_SRC, STOPS_SRC):
        if not src.is_file():
            sys.exit(f"error: {src} not found — run src/prepare_data.py first")

    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp = Path(tmp_dir)
        for spec in LAYERS:
            build_layer(tippecanoe, spec, tmp / f"{spec['layer']}.pmtiles")
        # Merge both layers into the single file served to the browser.
        # Each input already respects tippecanoe's per-tile size limit;
        # without --no-tile-size-limit, tile-join silently DROPS merged
        # tiles exceeding it (dense Paris tiles), leaving holes in the map.
        run(
            [
                tile_join,
                "-o",
                str(OUT_PATH),
                "--force",
                "--no-tile-size-limit",
                *[str(tmp / f"{spec['layer']}.pmtiles") for spec in LAYERS],
            ]
        )

    size_mb = OUT_PATH.stat().st_size / 1e6
    print(f"wrote {OUT_PATH} ({size_mb:.1f} MB)")

    write_lines_json(LINES_SRC, STOPS_SRC, LINES_JSON_PATH)


if __name__ == "__main__":
    main()

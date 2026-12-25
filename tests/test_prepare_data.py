"""Integration tests for prepare_data.py against the current source CSV files.

These tests:
- Verify that the input files have the columns required by the pipeline. They
  will fail with a clear message if the API delivers files with a different
  structure.
- Assert known accessibility values for specific stops (e.g. Châtelet).

Note: tests are skipped automatically when the data/ directory is absent (e.g.
in CI without the source files). Run them locally after downloading the data.

Run with:
    python -m pytest tests/
"""

import sys
import warnings

sys.path.insert(0, "src")

import geopandas as gpd
import pandas as pd
import pytest

from shapely.geometry import Point

from prepare_data import (
    OUT_LINES,
    OUT_STOPS,
    RAW_ACCESSIBILITY_BUS,
    RAW_ACCESSIBILITY_TRAIN,
    RAW_ENTRANCE_RELATIONS,
    RAW_ENTRANCES,
    RAW_LINE_REFERENCE,
    RAW_OPERATORS,
    RAW_STATIONS,
    RAW_STOP_RELATIONS,
    RAW_STOPS,
    STOP_AREA_PREFIX,
    add_streetview_coordinates,
    drop_unrated_ter_platforms,
    parse_train_comment,
    prepare_accessibility_metro,
)

DATA_AVAILABLE = all(
    path.exists()
    for path in (
        RAW_STOPS,
        RAW_ACCESSIBILITY_BUS,
        RAW_ACCESSIBILITY_TRAIN,
        RAW_ENTRANCES,
        RAW_ENTRANCE_RELATIONS,
        RAW_STOP_RELATIONS,
        RAW_LINE_REFERENCE,
        RAW_STATIONS,
        RAW_OPERATORS,
    )
)
skip_if_no_data = pytest.mark.skipif(
    not DATA_AVAILABLE, reason="data/ files not present — skipping integration tests"
)

PROCESSED_AVAILABLE = OUT_STOPS.exists() and OUT_LINES.exists()
skip_if_no_processed = pytest.mark.skipif(
    not PROCESSED_AVAILABLE,
    reason="processed data/ files not present — run python src/prepare_data.py first",
)


@pytest.fixture(scope="module")
def gdf_stops():
    return gpd.read_file(RAW_STOPS)


@pytest.fixture(scope="module")
def df_accessibility_bus():
    return pd.read_csv(RAW_ACCESSIBILITY_BUS, sep=";")


@pytest.fixture(scope="module")
def df_accessibility_train():
    return pd.read_csv(RAW_ACCESSIBILITY_TRAIN, sep=";")


@pytest.fixture(scope="module")
def metro_accessibility(gdf_stops):
    return prepare_accessibility_metro(gdf_stops)


def _get_accessibility(result: pd.DataFrame, stop_id: str, line: str) -> str | None:
    rows = result[(result["stop_id"] == stop_id) & (result["route_long_name"] == line)]
    return rows["ArRAccessibility"].iloc[0] if not rows.empty else None


# ── Input file structure ──────────────────────────────────────────────────
# If any of these tests fail after updating the source files (e.g. from an
# API), it means the pipeline functions need to be updated to match the new
# schema.


@skip_if_no_data
def test_stops_required_columns(gdf_stops):
    required = {"stop_id", "route_long_name", "stop_name", "mode", "nom_commune", "code_insee"}
    missing = required - set(gdf_stops.columns)
    assert not missing, f"arrets-lignes.geojson is missing columns: {missing}"


def _assert_one_city_per_stop(stops: pd.DataFrame) -> None:
    """Every stop has exactly one city: a name and a well-formed INSEE code,
    the same on all its rows (one per line), and each code a single name.
    The sidebar's city filter relies on it: a stop without a city would be
    unreachable through it, and a code with two names would be listed under
    one of them only.
    """
    blank_name = stops["nom_commune"].isna() | (stops["nom_commune"].str.strip() == "")
    assert not blank_name.any(), (
        f"{blank_name.sum()} stop row(s) have no city name, e.g. stop_id="
        f"{stops.loc[blank_name, 'stop_id'].iloc[0]!r}"
    )
    bad_code = ~stops["code_insee"].fillna("").str.fullmatch(r"\d{5}")
    assert not bad_code.any(), (
        f"{bad_code.sum()} stop row(s) have no or a malformed INSEE code, e.g. "
        f"{stops.loc[bad_code, 'code_insee'].iloc[0]!r}"
    )
    codes_per_stop = stops.groupby("stop_id")["code_insee"].nunique()
    assert (codes_per_stop == 1).all(), (
        f"Stop(s) in several cities, e.g. stop_id={codes_per_stop.idxmax()!r}"
    )
    names_per_code = stops.groupby("code_insee")["nom_commune"].nunique()
    assert (names_per_code == 1).all(), (
        f"INSEE code(s) with several city names, e.g. {names_per_code.idxmax()!r}"
    )


@skip_if_no_data
def test_stops_each_have_one_city(gdf_stops):
    _assert_one_city_per_stop(gdf_stops)


@skip_if_no_data
def test_bus_accessibility_required_columns(df_accessibility_bus):
    required = {"stop_id", "route_id", "arraccessibility"}
    missing = required - set(df_accessibility_bus.columns)
    assert not missing, f"sdap-arrets-associes.csv is missing columns: {missing}"


@skip_if_no_data
def test_train_accessibility_required_columns(df_accessibility_train):
    required = {"stop_point_id", "accessibility_level_id"}
    missing = required - set(df_accessibility_train.columns)
    assert not missing, f"accessibilite-en-gare.csv is missing columns: {missing}"


@skip_if_no_data
@pytest.mark.parametrize(
    "path, required",
    [
        (RAW_ENTRANCES, {"accid", "accisentry", "accxespg2154", "accyespg2154"}),
        (RAW_ENTRANCE_RELATIONS, {"accid", "zdaid"}),
        (RAW_STOP_RELATIONS, {"arrid", "zdaid"}),
        (RAW_LINE_REFERENCE, {"id_line", "shortname_line", "transportsubmode", "type", "operatorname"}),
        (RAW_STATIONS, {"id_ref_zda", "idrefligc", "exploitant"}),
        (RAW_OPERATORS, {"operatorname", "phone", "email", "url", "furtherdetails"}),
    ],
    ids=lambda v: v.name if hasattr(v, "name") else "",
)
def test_entrance_files_required_columns(path, required):
    missing = required - set(pd.read_csv(path, sep=";", nrows=0).columns)
    assert not missing, f"{path.name} is missing columns: {missing}"


@skip_if_no_data
def test_bus_accessibility_values_are_valid(df_accessibility_bus):
    valid = {"true", "false", "partial", "unknown"}
    actual = set(df_accessibility_bus["arraccessibility"].dropna().unique())
    unexpected = actual - valid
    assert not unexpected, f"Unexpected arraccessibility values in bus file: {unexpected}"


@skip_if_no_data
def test_train_accessibility_level_ids_are_known(df_accessibility_train):
    known = {1, 3, 4, 6}
    actual = set(df_accessibility_train["accessibility_level_id"].dropna().unique())
    unexpected = actual - known
    assert not unexpected, f"Unknown accessibility_level_id values in train file: {unexpected}"


@skip_if_no_data
def test_train_comments_are_all_parsed(df_accessibility_train, gdf_stops):
    """Every `commentaire` of accessibilite-en-gare.csv must be understood by
    parse_train_comment, and name only lines serving its station. Otherwise
    the station silently keeps its single station-level status for all its
    lines (e.g. Châtelet - Les Halles: RER A and B shown "non accessible"):
    add the new phrasing to parse_train_comment.
    """
    commented = df_accessibility_train.dropna(subset=["commentaire"])
    stop_ids = commented["stop_point_id"].str.replace("stop_point:", "", regex=False)
    problems = []
    for stop_id, name, comment in zip(stop_ids, commented["stop_name"], commented["commentaire"]):
        statuses = parse_train_comment(comment)
        if statuses is None:
            problems.append(f"{name}: unparsed comment {comment!r}")
            continue
        served = set(gdf_stops.loc[gdf_stops["stop_id"] == stop_id, "route_long_name"])
        if unknown := set(statuses) - served:
            problems.append(f"{name}: line(s) {sorted(unknown)} not served, in {comment!r}")
    assert not problems, "\n".join(problems)


# ── parse_train_comment on synthetic comments ─────────────────────────────


@pytest.mark.parametrize(
    "comment, expected",
    [
        (  # Several clauses; "Ligne A et B": several lines; extra spaces.
            "Ligne A et B accessibles sur demande auprès d'un agent en station. "
            "Ligne  D non accessible.",
            {"A": ("partial", "agent"), "B": ("partial", "agent"), "D": ("false", None)},
        ),
        (  # Comma-separated lines; no final period; Accès Plus Transilien = reservation.
            "Ligne H accessible en toute autonomie. Lignes B, D et K accessibles "
            "sur réservation préalable auprès du service Accès Plus Transilien",
            {"H": ("true", None), "B": ("partial", "reservation"),
             "D": ("partial", "reservation"), "K": ("partial", "reservation")},
        ),
        (  # Both "partial" ways together, in either order: "reservation".
            "Ligne C accessible sur demande auprès d'un agent en station et accessible "
            "sur réservation préalable auprès du service AssistenGare.",
            {"C": ("partial", "reservation")},
        ),
        (
            "Ligne E et C accessible sur réservation préalable auprès du service "
            "AssistenGare et sur demande auprès d'un agent en station",
            {"E": ("partial", "reservation"), "C": ("partial", "reservation")},
        ),
        (  # Clauses joined by "et", lowercase "ligne", curly apostrophe.
            "Ligne H accessible en toute autonomie et  ligne D  assistance nécessaire "
            "pour les clients en FR afin d’accéder aux trains.",
            {"H": ("true", None), "D": ("partial", "reservation")},
        ),
        # Unknown phrasings: the whole comment is rejected, not partly read.
        ("Ligne H accessible en toute autonomie. Ligne C accessible avec rampe.", None),
        ("Travaux en cours. Ligne C non accessible.", None),
        ("Ligne C non accessible jusqu'en 2027.", None),
    ],
)
def test_parse_train_comment(comment, expected):
    assert parse_train_comment(comment) == expected


# ── prepare_accessibility_metro against the real stops file ────────────────


@skip_if_no_data
def test_chatelet_line_11_is_inaccessible(gdf_stops, metro_accessibility):
    chatelet_11 = gdf_stops[
        (gdf_stops["mode"] == "Metro")
        & (gdf_stops["route_long_name"] == "11")
        & (gdf_stops["stop_name"] == "Châtelet")
    ]
    assert not chatelet_11.empty, "Châtelet on line 11 not found in input — stop name may have changed"
    for stop_id in chatelet_11["stop_id"].unique():
        assert _get_accessibility(metro_accessibility, stop_id, "11") == "false", (
            f"Châtelet (stop_id={stop_id}) on line 11 should be inaccessible"
        )


@skip_if_no_data
def test_chatelet_line_14_is_accessible(gdf_stops, metro_accessibility):
    chatelet_14 = gdf_stops[
        (gdf_stops["mode"] == "Metro")
        & (gdf_stops["route_long_name"] == "14")
        & (gdf_stops["stop_name"] == "Châtelet")
    ]
    assert not chatelet_14.empty, "Châtelet on line 14 not found in input — stop name may have changed"
    for stop_id in chatelet_14["stop_id"].unique():
        assert _get_accessibility(metro_accessibility, stop_id, "14") == "true", (
            f"Châtelet (stop_id={stop_id}) on line 14 should be accessible"
        )


@skip_if_no_data
def test_porte_des_lilas_line_11_is_accessible(gdf_stops, metro_accessibility):
    pdl = gdf_stops[
        (gdf_stops["mode"] == "Metro")
        & (gdf_stops["route_long_name"] == "11")
        & (gdf_stops["stop_name"] == "Porte des Lilas")
    ]
    assert not pdl.empty, "Porte des Lilas on line 11 not found — stop name may have changed"
    for stop_id in pdl["stop_id"].unique():
        assert _get_accessibility(metro_accessibility, stop_id, "11") == "true", (
            f"Porte des Lilas (stop_id={stop_id}) on line 11 should be accessible"
        )


@skip_if_no_data
def test_line_4_southern_stations_are_partial(gdf_stops, metro_accessibility):
    """The three line 4 stations are matched by name: fails if IDFM renames
    one, which would otherwise silently fall back to "false"."""
    line_4 = gdf_stops[(gdf_stops["mode"] == "Metro") & (gdf_stops["route_long_name"] == "4")]
    merged = line_4[["stop_id", "stop_name"]].merge(
        metro_accessibility[metro_accessibility["route_long_name"] == "4"], on="stop_id"
    )
    partial = merged[merged["ArRAccessibility"] == "partial"]
    assert set(partial["stop_name"]) == {"Mairie de Montrouge", "Barbara", "Bagneux - Lucie Aubrac"}
    assert (partial["access_detail"] == "lift").all()


@skip_if_no_data
def test_metro_output_values_are_valid(metro_accessibility):
    valid = {"true", "partial", "false"}
    unexpected = set(metro_accessibility["ArRAccessibility"].unique()) - valid
    assert not unexpected, f"Unexpected ArRAccessibility values in metro output: {unexpected}"


@skip_if_no_data
def test_metro_output_columns(metro_accessibility):
    for col in ("stop_id", "route_long_name", "ArRAccessibility"):
        assert col in metro_accessibility.columns


@skip_if_no_data
def test_operators_all_have_contacts():
    """Every line operator must have a row in liste-transporteurs.csv, joined
    on operatorname, for its customer-service contacts. Warns (doesn't fail
    — the CI workflow turns this into a GitHub issue) if one is missing, e.g.
    a new operator or a renamed one: its lines would only get the IDFM
    fallback contacts.
    """
    operators = set(pd.read_csv(RAW_LINE_REFERENCE, sep=";", usecols=["operatorname"])["operatorname"])
    listed = set(pd.read_csv(RAW_OPERATORS, sep=";", usecols=["operatorname"])["operatorname"])
    missing = operators - listed
    if missing:
        warnings.warn(f"Operators missing from liste-transporteurs.csv: {sorted(missing)}")


@skip_if_no_data
def test_metro_lines_are_all_known(gdf_stops):
    """prepare_accessibility_metro's rules (line >= 14 accessible, line 11
    named stations accessible, else inaccessible) were written for today's
    Paris metro lines. Warns (doesn't fail — the CI workflow turns this into
    a GitHub issue) if IDFM data ever includes a line outside this set, so
    the rules get reviewed before being trusted for it.
    """
    known_lines = {str(n) for n in range(1, 15)} | {"3B", "7B"}
    actual_lines = set(gdf_stops[gdf_stops["mode"] == "Metro"]["route_long_name"].unique())
    unknown = actual_lines - known_lines
    if unknown:
        warnings.warn(f"Unknown metro line(s) in data, review prepare_accessibility_metro: {unknown}")


@skip_if_no_data
def test_train_accessibility_rates_stations_only(df_accessibility_train):
    """accessibilite-en-gare.csv has only ever rated stop areas ("zones
    d'arrêt"), i.e. stations ("gares"), never boarding areas ("zones
    d'embarquement"), i.e. platforms ("quais") — drop_unrated_ter_platforms
    relies on that to treat TER platforms as redundant. Warns (doesn't fail
    — the CI workflow turns this into a GitHub issue) if platform-level
    ratings appear, so the popup and drop_unrated_ter_platforms can be revisited
    to make use of them. Rated platforms are already kept, so nothing is
    lost meanwhile.
    """
    stop_ids = df_accessibility_train["stop_point_id"].str.replace("stop_point:", "", regex=False)
    platforms = stop_ids[~stop_ids.str.startswith(STOP_AREA_PREFIX)]
    if not platforms.empty:
        warnings.warn(
            f"Platform-level accessibility in train data, review drop_unrated_ter_platforms: "
            f"{len(platforms)} platform(s), e.g. {platforms.iloc[0]}"
        )


# ── drop_unrated_ter_platforms on a synthetic stops table ─────────────────────


def test_drop_unrated_ter_platforms():
    # Lambert-93 coordinates (meters), so distances are easy to read.
    station = f"{STOP_AREA_PREFIX}1"
    rows = [
        # (stop_id, route id, mode, status, x offset from the station in m)
        (station, "L1", "TER", "false", 0),
        ("near-unrated", "L1", "TER", "unknown", 50),  # dropped
        ("near-rated", "L1", "TER", "partial", 50),  # kept: platform-level data
        ("far-unrated", "L1", "TER", "unknown", 500),  # kept: other station
        ("other-line", "L2", "TER", "unknown", 50),  # kept: no station on L2
        ("rer-platform", "L1", "RER", "unknown", 50),  # kept: not TER
    ]
    stops = gpd.GeoDataFrame(
        [{"stop_id": s, "id": r, "mode": m, "ArRAccessibility": a} for s, r, m, a, _ in rows],
        geometry=[Point(650_000 + dx, 6_860_000) for *_, dx in rows],
        crs="EPSG:2154",
    )
    kept = set(drop_unrated_ter_platforms(stops)["stop_id"])
    assert kept == {station, "near-rated", "far-unrated", "other-line", "rer-platform"}


# ── add_streetview_coordinates on synthetic tables ──────────────────────────


def test_add_streetview_coordinates():
    # Lambert-93 coordinates (meters), so distances are easy to read.
    x0, y0 = 650_000, 6_860_000
    station = f"{STOP_AREA_PREFIX}1"
    stops = gpd.GeoDataFrame(
        {"stop_id": [station, "IDFM:500", "IDFM:900"]},  # station, metro platform, bus stop
        geometry=[Point(x0, y0), Point(x0, y0 + 1000), Point(x0, y0 + 2000)],
        crs="EPSG:2154",
    )
    entrances = pd.DataFrame(
        # (accid, accisentry, x offset from its stop in m, y)
        [
            (1, False, 10, y0),  # station: nearest, but exit-only → skipped
            (2, True, 60, y0),  # station: nearest entry → chosen
            (3, True, 80, y0),  # station: farther entry
            (4, True, 30, y0 + 1000),  # metro platform's only entrance
        ],
        columns=["accid", "accisentry", "dx", "accyespg2154"],
    ).assign(accxespg2154=lambda df: x0 + df["dx"])
    entrance_relations = pd.DataFrame({"accid": [1, 2, 3, 4], "zdaid": [1, 1, 1, 2]})
    stop_relations = pd.DataFrame({"arrid": [500], "zdaid": [2]})  # bus stop 900: no stop area

    result = add_streetview_coordinates(stops, entrances, entrance_relations, stop_relations)

    expected = gpd.GeoSeries(
        [Point(x0 + 60, y0), Point(x0 + 30, y0 + 1000)], crs="EPSG:2154"
    ).to_crs(epsg=4326)
    assert result["streetview_lng"].iloc[:2].tolist() == pytest.approx(expected.x.tolist())
    assert result["streetview_lat"].iloc[:2].tolist() == pytest.approx(expected.y.tolist())
    assert result[["streetview_lng", "streetview_lat"]].iloc[2].isna().all(), (
        "A stop without entrances should be left null (the frontend uses the stop itself)"
    )


# ── End-to-end tests on the processed GeoJSON files ─────────────────────────
# These catch bugs in join_accessibility, join_stops_to_lines, and
# join_line_accessibility that individual prepare_* tests would miss.
# Run `python src/prepare_data.py` before running these tests.


@pytest.fixture(scope="module")
def processed_stops():
    return gpd.read_file(OUT_STOPS)


@pytest.fixture(scope="module")
def processed_lines():
    return gpd.read_file(OUT_LINES)


@skip_if_no_processed
def test_stops_accessibility_values_are_valid(processed_stops):
    valid = {"true", "false", "partial", "unknown"}
    unexpected = set(processed_stops["ArRAccessibility"].unique()) - valid
    assert not unexpected, f"Unexpected ArRAccessibility values in stops: {unexpected}"


@skip_if_no_processed
def test_processed_stops_each_have_one_city(processed_stops):
    _assert_one_city_per_stop(processed_stops)


@skip_if_no_processed
def test_processed_chatelet_line_11_is_inaccessible(processed_stops):
    rows = processed_stops[
        (processed_stops["stop_name"] == "Châtelet")
        & (processed_stops["route_long_name"] == "11")
        & (processed_stops["mode"] == "Métro")
    ]
    assert not rows.empty, "Châtelet on line 11 not found in processed stops"
    assert (rows["ArRAccessibility"] == "false").all(), (
        "Châtelet on line 11 should be 'false' in processed stops"
    )


@skip_if_no_processed
def test_processed_chatelet_line_14_is_accessible(processed_stops):
    rows = processed_stops[
        (processed_stops["stop_name"] == "Châtelet")
        & (processed_stops["route_long_name"] == "14")
        & (processed_stops["mode"] == "Métro")
    ]
    assert not rows.empty, "Châtelet on line 14 not found in processed stops"
    assert (rows["ArRAccessibility"] == "true").all(), (
        "Châtelet on line 14 should be 'true' in processed stops"
    )


@skip_if_no_processed
@pytest.mark.parametrize("mode", ["Métro", "RER", "Transilien"])
def test_processed_stations_have_streetview_entrance(processed_stops, mode):
    """Nearly every metro/RER/Transilien stop point has an entrance to point
    Street View at (100%/99%/100% when written). A sharp drop means the join
    in add_streetview_coordinates broke (e.g. IDFM changed an id format),
    silently sending links back to the platforms.
    No TER case: IDFM barely lists entrances outside Île-de-France (TER
    coverage ~50%), and TER stations join exactly like RER/Transilien ones.
    """
    points = processed_stops[processed_stops["mode"] == mode].drop_duplicates("stop_id")
    coverage = points["streetview_lng"].notna().mean()
    assert coverage >= 0.95, f"Only {coverage:.0%} of {mode} stop points have an entrance"


@skip_if_no_processed
@pytest.mark.parametrize(
    "mode, line, stop_name, expected",
    [
        ("RER", "B", "Bourg-la-Reine", "RATP"),
        ("RER", "B", "Aulnay-sous-Bois", "SNCF"),
        ("RER", "B", "Saint-Michel Notre-Dame", "RATP"),
        ("RER", "C", "Saint-Michel Notre-Dame", "SNCF"),
        ("RER", "A", "La Défense", "RATP"),
        ("Transilien", "L", "La Défense", "SNCF"),
        ("RER", "A", "Cergy le Haut", "SNCF"),
        ("Métro", "8", "Invalides", "RATP"),
    ],
)
def test_processed_station_operator(processed_stops, mode, line, stop_name, expected):
    """Stations are run by RATP or SNCF per line, whatever the line's
    operator (RER A and B are listed as SNCF), and lines sharing a station
    can differ. A wrong or null value means the join in add_station_operator
    broke (e.g. IDFM changed an id format in emplacement-des-gares-idf.csv).
    """
    stop = processed_stops[
        (processed_stops["mode"] == mode)
        & (processed_stops["route_short_name"] == line)
        & (processed_stops["stop_name"] == stop_name)
    ]
    assert not stop.empty, f"{mode} {line} {stop_name} not found"
    assert set(stop["station_operator"]) == {expected}


@skip_if_no_processed
def test_processed_ter_termini_show_their_station_only(processed_stops):
    """Paris termini TER platforms ("Paris Montparnasse", unrated) are named
    differently from their station ("Gare Montparnasse", rated): only the station
    must remain, checking drop_unrated_ter_platforms matches on line + distance,
    not name, on real data.
    """
    ter = processed_stops[
        (processed_stops["mode"] == "TER")
        & (processed_stops["route_long_name"] == "TER Centre - Val de Loire")
    ]
    assert not ter.empty, "TER Centre - Val de Loire not found — line name may have changed"
    names = set(ter["stop_name"])
    assert "Gare Montparnasse" in names, "Gare Montparnasse missing from TER Centre - Val de Loire"
    assert "Paris Montparnasse" not in names, (
        "Unrated 'Paris Montparnasse' TER platforms should be dropped in favor of 'Gare Montparnasse'"
    )


@skip_if_no_processed
def test_non_t14_tramway_stops_are_all_accessible(processed_stops):
    tramway = processed_stops[processed_stops["mode"] == "Tramway"]
    assert not tramway.empty, "No tramway stops found in processed stops"
    non_t14 = tramway[tramway["route_long_name"] != "T14"]
    assert (non_t14["ArRAccessibility"] == "true").all(), (
        "All non-T14 tramway stops should be 'true'"
    )


@skip_if_no_processed
def test_metro_line_14_has_accessible_flag(processed_lines):
    line_14 = processed_lines[
        (processed_lines["mode"] == "Métro") & (processed_lines["route_long_name"] == "14")
    ]
    assert not line_14.empty, "Metro line 14 not found in processed lines"
    assert (line_14["count_accessible"] > 0).all(), "Metro line 14 should have count_accessible > 0"


@skip_if_no_processed
def test_metro_line_11_has_both_accessible_and_inaccessible_flags(processed_lines):
    line_11 = processed_lines[
        (processed_lines["mode"] == "Métro") & (processed_lines["route_long_name"] == "11")
    ]
    assert not line_11.empty, "Metro line 11 not found in processed lines"
    assert (line_11["count_accessible"] > 0).any(), "Metro line 11 should have count_accessible > 0"
    assert (line_11["count_inaccessible"] > 0).any(), "Metro line 11 should have count_inaccessible > 0"


@skip_if_no_processed
def test_lines_accessibility_counts_are_non_negative_ints(processed_lines):
    for col in ("count_accessible", "count_partial", "count_inaccessible", "count_unknown"):
        assert col in processed_lines.columns, f"Missing column: {col}"
        assert (processed_lines[col] >= 0).all(), f"Column {col} contains negative values"


@skip_if_no_processed
def test_no_stops_with_missing_mode(processed_stops):
    assert not processed_stops["mode"].isna().any(), (
        "Some stops have no mode — orphan stops may be leaking into the output"
    )


@skip_if_no_processed
def test_processed_chatelet_rer_statuses_per_line(processed_stops):
    """Châtelet - Les Halles is rated "non accessible" as a station, but its
    comment makes RER A and B partial ("agent"): checks the per-line statuses
    and details from parse_train_comment reach the processed stops."""
    rows = processed_stops[
        (processed_stops["stop_name"] == "Châtelet - Les Halles")
        & (processed_stops["mode"] == "RER")
    ]
    statuses = {
        line: (status, None if pd.isna(detail) else detail)
        for line, status, detail in zip(
            rows["route_long_name"], rows["ArRAccessibility"], rows["access_detail"]
        )
    }
    assert statuses == {"A": ("partial", "agent"), "B": ("partial", "agent"), "D": ("false", None)}


@skip_if_no_processed
def test_processed_partial_trains_have_access_detail(processed_stops):
    """Every partial train/RER stop says how to board (access_detail), so
    the popup never shows "partly accessible" without explaining how."""
    is_train = processed_stops["mode"].isin(["RER", "Transilien", "TER"])
    is_partial = processed_stops["ArRAccessibility"] == "partial"
    missing = processed_stops[is_train & is_partial & processed_stops["access_detail"].isna()]
    assert missing.empty, f"Partial train stops without access_detail: {sorted(set(missing['stop_name']))}"


@skip_if_no_processed
def test_no_stop_mixes_accessible_and_inaccessible(processed_stops):
    """A stop whose shown lines have different statuses is drawn in the
    "partial" color (mixed_stops in build_tiles.py). Fair for today's mixes
    (accessible or not + partial), but a stop with an accessible line and an
    inaccessible one would show orange even with "Partiellement accessible"
    unticked. Warns (doesn't fail — the CI workflow turns this into a GitHub
    issue) if one appears, in any mode, so a two-color marker can be
    considered with a real example.
    """
    statuses = processed_stops.groupby("stop_id")["ArRAccessibility"].agg(set)
    both = statuses[statuses.map(lambda s: {"true", "false"} <= s)]
    if not both.empty:
        warnings.warn(
            f"Stop mixing accessible and inaccessible lines: {len(both)} stop(s), "
            f"e.g. stop_id={both.index[0]!r}"
        )


@skip_if_no_data
@skip_if_no_processed
def test_every_line_is_in_the_reference(processed_lines):
    """prepare_lines (operator) and add_bus_categories (night, evening,
    on-demand…) join referentiel-des-lignes on the line id: "IDFM:" +
    id_line = the traces' route_id. A line not found silently loses its
    categories, e.g. a night bus shown by default (or all of them, if IDFM
    changed the id format). A couple only warn (the CI workflow turns this
    into a GitHub issue): a new line can reach the traces before the
    reference. More fail."""
    reference = "IDFM:" + pd.read_csv(RAW_LINE_REFERENCE, sep=";", usecols=["id_line"])["id_line"]
    missing = processed_lines.loc[~processed_lines["route_id"].isin(reference)]
    message = (
        f"{len(missing)} line(s) missing from referentiel-des-lignes, e.g. "
        f"{missing[['route_id', 'route_long_name']].head(10).values.tolist()}"
    )
    assert len(missing) <= 2, message
    if len(missing):
        warnings.warn(message)


@skip_if_no_processed
def test_processed_operator_comes_from_reference(processed_lines):
    """The operator comes from referentiel-des-lignes, not from the traces,
    whose value is out of date for some lines: bus 80's traces still say
    "RATP", the reference "RATP Cap Rive Droite"."""
    bus_80 = processed_lines[processed_lines["route_id"] == "IDFM:C01112"]
    assert set(bus_80["operatorname"]) == {"RATP Cap Rive Droite"}


@skip_if_no_processed
def test_processed_bus_categories(processed_lines):
    """add_bus_categories' rules, on real data (the join itself:
    test_every_line_is_in_the_reference): known lines, so a renamed IDFM
    code shows up instead of night buses silently reappearing in the
    default view, or labels silently disappearing."""
    bus = processed_lines[processed_lines["mode"] == "Bus"]

    def categories(name):
        rows = bus.loc[bus["route_long_name"] == name, ["bus_period", "bus_service", "bus_type"]]
        return set(rows.fillna("-").itertuples(index=False, name=None))

    expected = {  # name: (bus_period, bus_service, bus_type)
        "N01": ("night", "-", "-"), "N122": ("night", "-", "-"),
        "4251": ("night", "-", "-"),  # nightBus, though its name doesn't say it
        "TàD Bassin Chellois": ("-", "on_demand", "-"),
        "N1": ("-", "airport", "-"),  # ADP shuttle between CDG terminals
        "4407": ("-", "-", "seasonal"),
        "TVM": ("-", "-", "-"),
    }
    for name, category in expected.items():
        assert categories(name) == {category}, f"{name} should be {category}"
    # Lines named "Soir…" are evening buses, even those IDFM marks nightBus
    # (e.g. "Soir Sannois"): checked as a rule, as such a line can be left
    # out for a while (its stops missing from arrets-lignes).
    evening = bus[bus["route_long_name"].str.startswith("Soir")]
    assert (evening["bus_period"] == "evening").all()
    # Most of them are booked in advance: a line can have a period and a
    # service.
    assert (evening["bus_service"] == "on_demand").any()
    # Replacement lines are on the map only while works are planned: none
    # can be named here, but each of them is one.
    replacement = bus[bus["route_long_name"].str.startswith("Remplacement ")]
    assert (replacement["bus_type"] == "replacement").all()


@skip_if_no_data
@skip_if_no_processed
def test_no_unclassified_evening_or_night_bus(processed_lines):
    """add_bus_categories reads IDFM codes, not wording. Warns (doesn't fail —
    the CI workflow turns this into a GitHub issue) if a bus line on the map
    mentions the evening or night in its name, notice title or group name
    ("shortname_groupoflines") yet gets no bus_period: a new wording to
    cover. On-demand lines are left out (e.g. "TàD Bassin Chellois - Matin
    et Soir", which also runs in the morning): they are labelled as such.
    """
    text_columns = ["name_line", "notice_title", "shortname_groupoflines"]
    reference = pd.read_csv(RAW_LINE_REFERENCE, sep=";", usecols=["id_line", *text_columns])
    text = reference[text_columns].fillna("").agg(" ".join, axis=1)
    mentions = text.str.contains(r"\b(?:soir|soirée|nuit|noctilien)\b", case=False)
    suspect_ids = "IDFM:" + reference.loc[mentions, "id_line"]
    bus = processed_lines[processed_lines["mode"] == "Bus"]
    unclassified = bus[
        bus["route_id"].isin(suspect_ids)
        & bus["bus_period"].isna()
        & (bus["bus_service"] != "on_demand")
    ]
    if not unclassified.empty:
        warnings.warn(
            f"Unclassified evening or night bus: {len(unclassified)} line(s), "
            f"e.g. {unclassified['route_long_name'].iloc[0]!r} — review add_bus_categories"
        )

"""
One-shot data preparation script.

Reads raw source files from data/ and writes cleaned, joined outputs to
data/processed/. Re-run whenever the source files are updated.

Usage:
    python src/prepare_data.py
"""

import re
from pathlib import Path

import geopandas as gpd
import pandas as pd

RAW_LINES = Path("data/traces-des-lignes-de-transport-en-commun-idfm.geojson")
RAW_STOPS = Path("data/arrets-lignes.geojson")
RAW_ACCESSIBILITY_BUS = Path("data/sdap-arrets-associes.csv")
RAW_ACCESSIBILITY_TRAIN = Path("data/accessibilite-en-gare.csv")
RAW_ENTRANCES = Path("data/acces.csv")
RAW_ENTRANCE_RELATIONS = Path("data/relations-acces.csv")
RAW_STOP_RELATIONS = Path("data/relations.csv")
RAW_LINE_REFERENCE = Path("data/referentiel-des-lignes.csv")
RAW_STATIONS = Path("data/emplacement-des-gares-idf.csv")
RAW_OPERATORS = Path("data/liste-transporteurs.csv")
OUT_DIR = Path("data/processed")

OUT_LINES = OUT_DIR / "lines.geojson"
OUT_STOPS = OUT_DIR / "stops.geojson"


def map_mode(series: pd.Series) -> pd.Series:
    mode_map = {
        "Bus": "Bus",
        "CableWay": "Autre",
        "Funicular": "Autre",
        "LocalTrain": "Transilien",
        "Metro": "Métro",
        "RailShuttle": "Navette aéroport",
        "RapidTransit": "RER",
        "Tramway": "Tramway",
        "regionalRail": "TER",
    }
    return series.map(mode_map)


def prepare_lines(
    gdf_lines: gpd.GeoDataFrame, gdf_stops: gpd.GeoDataFrame, df_line_reference: pd.DataFrame
) -> gpd.GeoDataFrame:
    """Build the lines table from the line traces (one row per line).

    - Keeps the columns used downstream.
    - operatorname: taken from referentiel-des-lignes, joined on the line
      id. The traces' own value is out of date for some lines (e.g. Paris
      buses 64 and 80 still say "RATP" instead of "RATP Cap Rive Gauche" and
      "RATP Cap Rive Droite"), so it is only kept for lines missing from the
      reference.
    - Drops SNCF bus lines: all replacement lines.
    - route_color: adds the missing "#" prefix.
    - mode: taken from the stops (one per line), normalised by map_mode.
    """
    mode_per_route = gdf_stops[["id", "mode"]].drop_duplicates("id")
    operator = df_line_reference.set_index("IDFM:" + df_line_reference["id_line"])["operatorname"]
    out_gdf = (
        gdf_lines[
            [
                "route_id",
                "route_short_name",
                "route_long_name",
                "route_type",
                "route_color",
                "operatorname",
                "networkname",
                "geometry",
            ]
        ]
        .copy()
        .assign(
            operatorname=lambda df: df["route_id"].map(operator).fillna(df["operatorname"])
        )
        # Drop SNCF bus lines: all replacement lines (type REPLACEMENT_LINE_TYPE
        # in referentiel-des-lignes), not shown on the map
        .loc[lambda df: ~((df["route_type"] == "Bus") & (df["operatorname"] == "SNCF"))]
        # Normalise route_color: source has no '#' prefix
        .assign(
            route_color=lambda df: df["route_color"].apply(
                lambda c: f"#{c}" if pd.notna(c) and not str(c).startswith("#") else c
            )
        )
        # Add normalised mode from stops (one value per route_id)
        .merge(mode_per_route, left_on="route_id", right_on="id", how="left")
        .drop(columns=["id"])
        .assign(mode=lambda df: map_mode(df["mode"]))
    )
    return out_gdf


def add_bus_categories(
    lines: gpd.GeoDataFrame, df_line_reference: pd.DataFrame
) -> gpd.GeoDataFrame:
    """Add three bus line categories from referentiel-des-lignes, joined on
    the line id; null for other lines.

    bus_period: when the line runs. The sidebar hides both values by
    default, and lists the Bus lines by it ("Bus de jour", "Bus de
    soirée", "Bus de nuit").

    - "evening": shortname_line "Soir" (e.g. "Soir Poissy", "Soirée
      Pontault-Combault Roissy-en-Brie", mostly on-demand transport). Their
      name says it, so this comes first, even for the 6 such lines IDFM
      marks "nightBus" (e.g. "Soir Sannois").
    - "night": transportsubmode "nightBus". Covers the Noctilien lines
      (N01…N162) and lines whose name doesn't say it (e.g. 4251), and
      leaves out ADP's N1 and N2, shuttles between the CDG terminals. The
      network name can't be used: it is the local network (e.g. "Seine
      Orly"), not "Noctilien".

    bus_service: a service other than a regular bus, which the sidebar
    badges ("à la demande", "navette aéroport").

    - "on_demand": transportsubmode "demandAndResponseBus", booked in
      advance ("TàD …" lines, and most "Soir …" ones).
    - "airport": transportsubmode "airportLinkBus" (ADP's N1 and N2,
      Magical Shuttle).

    bus_type: the line's type.

    - "seasonal": type "SEASONAL_LINE_TYPE", runs only part of the year
      (which part, the data doesn't say), e.g. 4407. The sidebar badges it.
    - "replacement": type "REPLACEMENT_LINE_TYPE" ("Remplacement Tram T1"…),
      runs only during works on the rail line it replaces, though its status
      is "active" all year. The sidebar lists it in its own section, hidden
      by default.
    """
    reference = df_line_reference.assign(route_id="IDFM:" + df_line_reference["id_line"])
    columns = ["shortname_line", "transportsubmode", "type"]
    enriched = lines.merge(reference[["route_id", *columns]], on="route_id", how="left")
    is_bus = enriched["mode"] == "Bus"
    submode = enriched["transportsubmode"].where(is_bus)
    evening = is_bus & (enriched["shortname_line"] == "Soir")
    night = (submode == "nightBus") & ~evening
    enriched["bus_period"] = None
    enriched.loc[night, "bus_period"] = "night"
    enriched.loc[evening, "bus_period"] = "evening"
    enriched["bus_service"] = submode.map(
        {"demandAndResponseBus": "on_demand", "airportLinkBus": "airport"}
    )
    enriched["bus_type"] = (
        enriched["type"]
        .where(is_bus)
        .map({"SEASONAL_LINE_TYPE": "seasonal", "REPLACEMENT_LINE_TYPE": "replacement"})
    )
    enriched = enriched.drop(columns=columns)
    return gpd.GeoDataFrame(enriched, geometry="geometry", crs=lines.crs)


def prepare_stops(gdf: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    return gdf[
        [
            "id",
            "stop_id",
            "stop_name",
            "shortname",
            "nom_commune",
            "code_insee",
            "geometry",
        ]
    ].copy()


def prepare_accessibility_bus(
    df: pd.DataFrame, gdf_stops: gpd.GeoDataFrame
) -> pd.DataFrame:
    """Assign wheelchair accessibility to bus stops.

    Inner-joins with gdf_stops on (stop_id, route_id) to keep only pairs
    that match a real current stop-route combination, and to fetch
    route_long_name for display/logic elsewhere. route_id, not
    route_long_name, is what join_accessibility matches on: it's the
    stable identifier, whereas route_long_name is a human-readable string
    IDFM can (and has) silently reworded.
    Returns one row per (stop_id, route_id) pair with ArRAccessibility.
    """
    bus_stop_lines = gdf_stops[gdf_stops["mode"] == "Bus"][
        ["stop_id", "id", "route_long_name"]
    ].drop_duplicates()
    return (
        df[["stop_id", "route_id", "arraccessibility"]]
        .drop_duplicates(subset=["stop_id", "route_id"])
        .rename(columns={"arraccessibility": "ArRAccessibility"})
        .fillna({"ArRAccessibility": "unknown"})
        .merge(
            bus_stop_lines,
            left_on=["stop_id", "route_id"],
            right_on=["stop_id", "id"],
            how="inner",
        )[["stop_id", "route_id", "route_long_name", "ArRAccessibility"]]
        .drop_duplicates(subset=["stop_id", "route_id"])
        .reset_index(drop=True)
    )


def prepare_accessibility_tramway(gdf_stops: gpd.GeoDataFrame) -> pd.DataFrame:
    """Assign wheelchair accessibility to tramway stops.

    Tramway lines in Île-de-France are fully accessible by design (low-floor
    vehicles, level boarding), except T14 (a former SNCF line predating this
    design): all its stations are inaccessible except "Esbly", which is
    partially accessible.
    Returns one row per unique (stop_id, route_long_name) pair.
    """
    t14_status = {
        "Couilly - Saint-Germain - Quincy": "false",
        "Crécy-la-Chapelle": "false",
        "Esbly": "partial",
        "Montry - Condé": "false",
        "Villiers Montbarbin": "false",
    }

    def get_status(row) -> str:
        if row["route_long_name"] != "T14":
            return "true"
        return t14_status[row["stop_name"]]

    return (
        gdf_stops[gdf_stops["mode"] == "Tramway"][
            ["stop_id", "route_long_name", "stop_name", "id"]
        ]
        .drop_duplicates(subset=["stop_id", "route_long_name"])
        .assign(ArRAccessibility=lambda df: df.apply(get_status, axis=1))
        .rename(columns={"id": "route_id"})[
            ["stop_id", "route_id", "route_long_name", "ArRAccessibility"]
        ]
        .reset_index(drop=True)
    )


def prepare_accessibility_metro(gdf_stops: gpd.GeoDataFrame) -> pd.DataFrame:
    """Assign wheelchair accessibility to metro stops.

    Rules:
    - Line 14 (≥ 14): all stops accessible ("true").
    - Line 11: a fixed set of newly-built stations are accessible ("true"),
      the rest are not ("false").
    - Line 4: the three southern stations opened in 2013 and 2022 are
      "partial" with access_detail "lift": lifts reach the platform ("quai"),
      but boarding the train isn't guaranteed; a station agent may help.
    - All other metro lines: "false".
    Returns one row per (stop_id, route_long_name) pair, so a stop shared
    between line 11 and line 14 gets the correct status for each line.
    """
    # route_long_name holds the line number (e.g. "11", "14"); stop_name is the station name
    line_11_accessible = {
        "Porte des Lilas",
        "Mairie des Lilas",
        "Serge Gainsbourg",
        "Romainville - Carnot",
        "Montreuil - Hôpital",
        "La Dhuys",
        "Coteaux Beauclair",
        "Rosny-Bois-Perrier",
    }
    line_4_partial = {
        "Mairie de Montrouge",
        "Barbara",
        "Bagneux - Lucie Aubrac",
    }

    def get_status(row) -> str:
        line = row["route_long_name"]
        try:
            if int(line) >= 14:
                return "true"
        except (ValueError, TypeError):
            pass
        if line == "11" and row["stop_name"] in line_11_accessible:
            return "true"
        if line == "4" and row["stop_name"] in line_4_partial:
            return "partial"
        return "false"

    out = (
        gdf_stops[gdf_stops["mode"] == "Metro"][
            ["stop_id", "route_long_name", "stop_name", "id"]
        ]
        .drop_duplicates(subset=["stop_id", "route_long_name"])
        .assign(
            ArRAccessibility=lambda df: df.apply(get_status, axis=1),
            # Only line 4's partial stations so far, all boarded the same way.
            access_detail=lambda df: df["ArRAccessibility"].map({"partial": "lift"}),
        )
        .rename(columns={"id": "route_id"})[
            ["stop_id", "route_id", "route_long_name", "ArRAccessibility", "access_detail"]
        ]
        .reset_index(drop=True)
    )
    return out


def parse_train_comment(comment: str) -> dict[str, tuple[str, str | None]] | None:
    """Per-line status and detail from a station's `commentaire` in
    accessibilite-en-gare.csv, e.g. Châtelet - Les Halles: "Ligne A et B
    accessibles sur demande auprès d'un agent en station. Ligne D non
    accessible." → {"A": ("partial", "agent"), "B": ("partial", "agent"),
    "D": ("false", None)}. Keys are RER/Transilien line letters, i.e. their
    route_long_name. The detail says how a partial line can be boarded,
    "reservation" or "agent" (see prepare_accessibility_train), None for
    other statuses.

    The comment is split into one clause per group of lines ("Lignes B, D
    et K accessibles sur ..."), separated by ". " or " et " (Saint-Denis);
    each clause must fully match one of the known phrasings. Returns None
    otherwise: the station then keeps its single station-level status, and
    test_train_comments_are_all_parsed fails so the new phrasing gets added.
    """
    # Comments still name Accès Plus Transilien, since merged into
    # Assist'enGare: both are the same "reservation".
    reservation = (
        r"sur réservation préalable auprès du service (?:Accès Plus Transilien|AssistenGare)"
    )
    agent = r"sur demande auprès d'un agent en station"
    status_patterns = {
        r"accessibles? en toute autonomie": ("true", None),
        rf"accessibles? {reservation}": ("partial", "reservation"),
        rf"accessibles? {agent}": ("partial", "agent"),
        # Both ways, in either order (Gare d'Austerlitz, Neuilly - Porte
        # Maillot): what "reservation" means anyway (see
        # prepare_accessibility_train).
        rf"accessibles? (?:{reservation} et (?:accessibles? )?{agent}"
        rf"|{agent} et (?:accessibles? )?{reservation})": ("partial", "reservation"),
        # Saint-Denis, line D ("FR": "fauteuil roulant"): the same assistance,
        # and its station's level (3).
        r"assistance nécessaire pour les clients en FR afin d'accéder aux trains": (
            "partial", "reservation"),
        r"non accessibles?": ("false", None),
    }
    clause_start = r"(?:\.? | et )(?=(?i:lignes?) [A-Z]\b)"
    clause_pattern = r"(?i:lignes?) (?P<lines>[A-Z](?:(?:, | et )[A-Z])*) (?P<status>.+?)\.?"

    # Collapse runs of spaces (e.g. "Ligne B  accessible") and use straight
    # apostrophes, so the patterns don't have to allow for them.
    comment = " ".join(comment.replace("’", "'").split())
    statuses = {}
    for clause in re.split(clause_start, comment):
        match = re.fullmatch(clause_pattern, clause)
        if not match:
            return None
        status = next(
            (s for pattern, s in status_patterns.items()
             if re.fullmatch(pattern, match["status"], re.IGNORECASE)),
            None,
        )
        if status is None:
            return None
        for line in re.split(r", | et ", match["lines"]):
            statuses[line] = status
    return statuses


def prepare_accessibility_train(
    df: pd.DataFrame, gdf_stops: gpd.GeoDataFrame
) -> pd.DataFrame:
    """Assign wheelchair accessibility to train/RER stations.

    - Strips the "stop_point:" prefix from stop_point_id and renames it stop_id.
    - Maps accessibility_level_id to the shared vocabulary:
        6 → true, 3/4 → partial, 1 → false, NaN → unknown.
    - Keeps how a partial station can be boarded in access_detail (shown
      in the stop popup, merged as "partial" in the filter), null for other
      statuses:
        - "reservation" (level 3): assistance booked with Assist'enGare.
          Per the dataset page, SNCF also helps passengers who haven't
          booked, but only commits to doing its best ("obligation de
          moyens"); booking makes it a commitment ("obligation de
          résultat"):
          https://data.iledefrance-mobilites.fr/explore/dataset/accessibilite-en-gare/information/
        - "agent" (level 4): on request to a station agent.
    - Merges with gdf_stops (the station's lines) to get one row per
      (stop_id, route_long_name) pair.
    - The file has one row per station ("gare"), so its level sums up all
      the station's lines; when they differ, its `commentaire` details them
      (e.g. Châtelet - Les Halles: level "non accessible", but lines A and B
      "sur demande auprès d'un agent"). The lines named there get their own
      status and detail (parse_train_comment); the others (e.g. TER lines,
      never named) keep the station's.
    """
    accessibility_map = {1: "false", 3: "partial", 4: "partial", 6: "true"}
    detail_map = {3: "reservation", 4: "agent"}
    train_modes = {"LocalTrain", "RapidTransit", "regionalRail"}

    accessibility = df[["stop_point_id", "accessibility_level_id", "commentaire"]].copy()
    accessibility["stop_id"] = accessibility["stop_point_id"].str.replace(
        "stop_point:", "", regex=False
    )
    accessibility["ArRAccessibility"] = (
        accessibility["accessibility_level_id"].map(accessibility_map).fillna("unknown")
    )
    accessibility["access_detail"] = accessibility["accessibility_level_id"].map(detail_map)
    commented = accessibility.dropna(subset=["commentaire"])
    line_statuses = pd.DataFrame(
        [
            {"stop_id": stop_id, "route_long_name": line,
             "line_status": status, "line_detail": detail}
            for stop_id, comment in zip(commented["stop_id"], commented["commentaire"])
            for line, (status, detail) in (parse_train_comment(comment) or {}).items()
        ],
        columns=["stop_id", "route_long_name", "line_status", "line_detail"],
    )

    train_stop_lines = (
        gdf_stops[gdf_stops["mode"].isin(train_modes)][
            ["stop_id", "route_long_name", "id"]
        ]
        .drop_duplicates()
        .rename(columns={"id": "route_id"})
    )
    out = (
        train_stop_lines.merge(
            accessibility[["stop_id", "ArRAccessibility", "access_detail"]],
            on="stop_id", how="left",
        )
        .fillna({"ArRAccessibility": "unknown"})
        .merge(line_statuses, on=["stop_id", "route_long_name"], how="left")
    )
    # A line named in the comment takes both its status and its detail (none
    # when not partial), never the station's detail.
    named = out["line_status"].notna()
    out.loc[named, "ArRAccessibility"] = out.loc[named, "line_status"]
    out.loc[named, "access_detail"] = out.loc[named, "line_detail"]
    return out.drop(columns=["line_status", "line_detail"]).reset_index(drop=True)


def prepare_accessibility_fixed_line(
    gdf_stops: gpd.GeoDataFrame, mode: str, line_status: dict[str, str]
) -> pd.DataFrame:
    """Assign fixed per-line accessibility to stops of a given mode.

    A new, unlisted line for this mode raises KeyError rather than being
    silently assumed accessible.
    Returns one row per unique (stop_id, route_long_name) pair.
    """

    def get_status(row) -> str:
        return line_status[row["route_long_name"]]

    return (
        gdf_stops[gdf_stops["mode"] == mode][["stop_id", "route_long_name", "id"]]
        .drop_duplicates()
        .assign(ArRAccessibility=lambda df: df.apply(get_status, axis=1))
        .rename(columns={"id": "route_id"})
        .reset_index(drop=True)
    )


def prepare_accessibility_airport_shuttle(gdf_stops: gpd.GeoDataFrame) -> pd.DataFrame:
    """CDG VAL and Orlyval are both fully accessible."""
    return prepare_accessibility_fixed_line(
        gdf_stops, "RailShuttle", {"CDG VAL": "true", "ORLYVAL": "true"}
    )


def prepare_accessibility_cableway(gdf_stops: gpd.GeoDataFrame) -> pd.DataFrame:
    """C1 is fully accessible."""
    return prepare_accessibility_fixed_line(gdf_stops, "CableWay", {"C1": "true"})


def prepare_accessibility_funicular(gdf_stops: gpd.GeoDataFrame) -> pd.DataFrame:
    """FUNICULAIRE is fully accessible."""
    return prepare_accessibility_fixed_line(
        gdf_stops, "Funicular", {"FUNICULAIRE": "true"}
    )


def join_stops_to_lines(
    lines: gpd.GeoDataFrame, stops: gpd.GeoDataFrame
) -> gpd.GeoDataFrame:
    """Left-join stops onto lines metadata.

    Lines is the left table, so only stops that match a known route_id are
    kept — orphan stops are discarded automatically.
    """
    lines_meta = lines.drop(columns=["geometry"]).drop_duplicates(subset="route_id")[
        [
            "route_id",
            "route_type",
            "route_short_name",
            "route_long_name",
            "route_color",
            "mode",
        ]
    ]
    enriched = (
        lines_meta.merge(stops, left_on="route_id", right_on="id", how="left")
        .drop(columns=["route_id"])
        .dropna(subset=["mode"])
    )
    return gpd.GeoDataFrame(enriched, geometry="geometry", crs=stops.crs)


def join_accessibility(
    stops: gpd.GeoDataFrame,
    *accessibility_dfs: pd.DataFrame,
) -> gpd.GeoDataFrame:
    """Left-join accessibility status onto stops by (stop_id, route_id).

    route_id, not route_long_name, is the join key: it's IDFM's stable
    per-route identifier, whereas route_long_name is a human-readable string
    that can be (and has been) silently reworded upstream, which previously
    made stops fall back to "unknown" once the wording drifted out of sync
    between the stops and accessibility source files.

    Accepts any number of accessibility DataFrames (each with stop_id,
    route_long_name, and ArRAccessibility columns). They are concatenated in
    call order and deduplicated on (stop_id, route_long_name) with keep="last",
    so if two tables ever produced the same key, the one passed later would
    win. In practice each caller-supplied table is drawn from a disjoint set
    of modes, so no key collision happens today and nothing is dropped here -
    this is a safety net, not an active conflict-resolution path.
    Stops with no match get "unknown" in ArRAccessibility.
    access_detail (train and metro tables only) is carried along, null elsewhere.
    """
    combined = pd.concat(accessibility_dfs, ignore_index=True)
    combined = combined.drop_duplicates(subset=["stop_id", "route_id"], keep="last")
    enriched = stops.merge(
        combined.reindex(columns=["stop_id", "route_id", "ArRAccessibility", "access_detail"]),
        left_on=["stop_id", "id"],
        right_on=["stop_id", "route_id"],
        how="left",
    ).drop(columns=["route_id"])
    enriched["ArRAccessibility"] = enriched["ArRAccessibility"].fillna("unknown")
    return gpd.GeoDataFrame(enriched, geometry="geometry", crs=stops.crs)


STOP_AREA_PREFIX = "IDFM:monomodalStopPlace:"
TER_PLATFORM_MAX_DISTANCE_M = 200


def drop_unrated_ter_platforms(stops: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    """Drop TER platforms that duplicate their station without adding information.

    IDFM's stop reference has two levels: the stop area ("zone d'arrêt"),
    i.e. the whole station ("gare") for one mode, stop_id prefixed with
    STOP_AREA_PREFIX; and the boarding areas ("zones d'embarquement"), i.e.
    the platforms ("quais") inside it. accessibilite-en-gare.csv rates
    stations only, and its levels describe access to the train, platforms
    included. RER and Transilien stops are listed as stations only, but TER
    lines list both a station and some of its platforms — the platforms then
    fall back to "unknown", showing a spurious "Inconnu" dot a few meters
    from a rated station (e.g. Joigny: station "false", two platforms
    "unknown").

    A TER platform is dropped when it is unrated and a station on the same
    line lies within TER_PLATFORM_MAX_DISTANCE_M. Same line rather than same
    name: Paris termini platforms are named e.g. "Paris Montparnasse" while
    their station is "Gare Montparnasse" (114 m away). Rated platforms are
    always kept, so platform-level data would never be discarded if IDFM
    ever publishes it. A platform whose only nearby station serves other
    modes (e.g. Mitry - Claye: TER platforms, station on RER B / Transilien
    K only) is kept as "unknown": accessibility is never borrowed from
    another mode.
    Must be called after join_accessibility.
    """
    ter = stops[stops["mode"] == "TER"].to_crs(epsg=2154)
    is_station = ter["stop_id"].str.startswith(STOP_AREA_PREFIX)
    platforms = ter[~is_station & (ter["ArRAccessibility"] == "unknown")]
    stations = ter[is_station]
    pairs = platforms[["id", "stop_id", "geometry"]].reset_index().merge(
        stations[["id", "geometry"]], on="id", suffixes=("", "_station")
    )
    distance = gpd.GeoSeries(pairs["geometry"]).distance(gpd.GeoSeries(pairs["geometry_station"]))
    redundant = pairs.loc[distance <= TER_PLATFORM_MAX_DISTANCE_M, "index"].unique()
    return stops.drop(index=redundant)


def stop_area_ids(stops: gpd.GeoDataFrame, df_stop_relations: pd.DataFrame) -> pd.Series:
    """Stop area ("zone d'arrêt") id of each stop point, aligned on stops.

    Stations listed as stop areas (STOP_AREA_PREFIX: RER, Transilien, TER)
    carry it in their stop_id; other stop points (e.g. metro platforms) are
    looked up in df_stop_relations (arrid: stop point id → zdaid).
    """
    raw_id = stops["stop_id"].str.removeprefix("IDFM:")
    is_stop_area = stops["stop_id"].str.startswith(STOP_AREA_PREFIX)
    stop_area_of_point = df_stop_relations.drop_duplicates("arrid").set_index("arrid")["zdaid"]
    ids = pd.Series(pd.NA, index=stops.index, dtype="Int64")
    ids[is_stop_area] = raw_id[is_stop_area].str.removeprefix("monomodalStopPlace:").astype(int)
    ids[~is_stop_area] = pd.to_numeric(raw_id[~is_stop_area], errors="coerce").map(stop_area_of_point)
    return ids


def entry_entrances(
    df_entrances: pd.DataFrame, df_entrance_relations: pd.DataFrame
) -> gpd.GeoDataFrame:
    """Station entrances ("accès") usable to enter (exit-only ones dropped),
    one row per (entrance, stop area) pair, in Lambert-93."""
    entries = df_entrances[df_entrances["accisentry"].astype(str).str.lower() == "true"]
    entries = entries.merge(df_entrance_relations[["accid", "zdaid"]], on="accid")
    return gpd.GeoDataFrame(
        entries[["accid", "zdaid"]],
        geometry=gpd.points_from_xy(entries["accxespg2154"], entries["accyespg2154"]),
        crs="EPSG:2154",
    )


def add_streetview_coordinates(
    stops: gpd.GeoDataFrame,
    df_entrances: pd.DataFrame,
    df_entrance_relations: pd.DataFrame,
    df_stop_relations: pd.DataFrame,
) -> gpd.GeoDataFrame:
    """Add streetview_lng/streetview_lat: where the stop's Street View link
    should point, when not at the stop point itself.

    Station stop points sit on the platforms — over a railway cutting or
    underground — where the nearest Street View panorama is often unrelated
    to the station (e.g. RER B Cité Universitaire: a park, 114 m from its
    entrance on Boulevard des Maréchaux). Point instead at the entrance
    nearest to the stop point, among those of its stop area usable to enter.

    Only stations have entrances: bus and tram stops, already on the street,
    are left null rather than repeating their geometry (which would grow the
    tiles by ~10% for no information), and the frontend falls back to the
    stop point. Two numeric columns rather than a second point geometry:
    GeoJSON allows one geometry per feature, and vector tile attributes
    only hold plain values.
    """
    points = (
        stops[["stop_id", "geometry"]]
        .assign(zdaid=stop_area_ids(stops, df_stop_relations))
        .dropna(subset=["zdaid"])
        .drop_duplicates("stop_id")
        .to_crs(epsg=2154)
    )
    entrances = entry_entrances(df_entrances, df_entrance_relations)

    pairs = points.merge(entrances, on="zdaid", suffixes=("", "_entrance"))
    distance = gpd.GeoSeries(pairs["geometry"]).distance(gpd.GeoSeries(pairs["geometry_entrance"]))
    nearest = pairs.loc[distance.groupby(pairs["stop_id"]).idxmin()]

    location = gpd.GeoSeries(nearest["geometry_entrance"].values, crs="EPSG:2154").to_crs(epsg=4326)
    coordinates = pd.DataFrame(
        {"streetview_lng": location.x.values, "streetview_lat": location.y.values},
        index=nearest["stop_id"].values,
    )
    return stops.join(coordinates, on="stop_id")


STATION_MODES = ["Métro", "RER", "Transilien", "TER"]


def add_station_operator(
    stops: gpd.GeoDataFrame,
    df_stations: pd.DataFrame,
    df_stop_relations: pd.DataFrame,
) -> gpd.GeoDataFrame:
    """Add station_operator: who runs the stop's station ("gare") for its
    line, e.g. "RATP" or "SNCF"; null for other modes.

    The line's operator doesn't tell: RER A and B are listed as "SNCF" +
    RATP, but their stations are split (RER B: RATP south of Gare du Nord,
    SNCF from Gare du Nord northwards), and in an interchange station each
    line has its own operator (Saint-Michel Notre-Dame: RER B RATP, RER C
    SNCF). emplacement-des-gares-idf.csv gives it per (stop area, line):
    exploitant, joined on id_ref_zda and idrefligc.

    Rail modes only (STATION_MODES): tram, cable car and airport shuttle
    stops are not stations, and the file's tram values are out of date (e.g.
    TRANSKEO, replaced by STRETTO in 2025).
    """
    operators = df_stations.assign(
        id="IDFM:" + df_stations["idrefligc"], zdaid=df_stations["id_ref_zda"]
    ).drop_duplicates(["id", "zdaid"]).set_index(["id", "zdaid"])["exploitant"]
    keys = pd.MultiIndex.from_arrays([stops["id"], stop_area_ids(stops, df_stop_relations)])
    station_operator = operators.reindex(keys).to_numpy()
    return stops.assign(
        station_operator=pd.Series(station_operator, index=stops.index).where(
            stops["mode"].isin(STATION_MODES)
        )
    )


def join_line_accessibility(
    lines: gpd.GeoDataFrame,
    stops: gpd.GeoDataFrame,
) -> gpd.GeoDataFrame:
    """Add per-line accessibility stop counts to lines.

    For each route, counts its stops for each accessibility status
    (count_accessible, count_partial, count_inaccessible, count_unknown),
    then left-joins onto lines. The frontend requires at least 2 matching
    stops for a line to be considered usable under a given filter — a
    single matching stop isn't enough to board and alight accessibly.
    Must be called after join_accessibility so stops already have ArRAccessibility.
    """
    status_cols = {
        "true": "count_accessible",
        "partial": "count_partial",
        "false": "count_inaccessible",
        "unknown": "count_unknown",
    }
    counts = (
        stops.groupby(["id", "ArRAccessibility"])
        .size()
        .unstack(fill_value=0)
        .rename(columns=status_cols)
        .reindex(columns=list(status_cols.values()), fill_value=0)
        .reset_index()
    )

    enriched = lines.merge(counts, left_on="route_id", right_on="id", how="left")
    enriched = enriched.drop(columns=["id"])
    for col in status_cols.values():
        enriched[col] = enriched[col].fillna(0).astype(int)
    return gpd.GeoDataFrame(enriched, geometry="geometry", crs=lines.crs)


def main():
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    print("Loading raw data...")
    gdf_lines = gpd.read_file(RAW_LINES)
    gdf_stops = gpd.read_file(RAW_STOPS)
    df_accessibility_bus = pd.read_csv(RAW_ACCESSIBILITY_BUS, sep=";")
    df_accessibility_train = pd.read_csv(RAW_ACCESSIBILITY_TRAIN, sep=";")
    df_entrances = pd.read_csv(RAW_ENTRANCES, sep=";")
    df_entrance_relations = pd.read_csv(RAW_ENTRANCE_RELATIONS, sep=";")
    df_stop_relations = pd.read_csv(RAW_STOP_RELATIONS, sep=";", usecols=["zdaid", "arrid"])
    df_stations = pd.read_csv(
        RAW_STATIONS, sep=";", usecols=["id_ref_zda", "idrefligc", "exploitant"]
    )
    df_line_reference = pd.read_csv(
        RAW_LINE_REFERENCE,
        sep=";",
        usecols=["id_line", "shortname_line", "transportsubmode", "type", "operatorname"],
    )

    # Lines first: the stops are joined to them, and their stop counts
    # (join_line_accessibility) come last, once the stops are done.
    print("Preparing lines...")
    lines = prepare_lines(gdf_lines, gdf_stops, df_line_reference)
    lines = add_bus_categories(lines, df_line_reference)

    print("Preparing stops...")
    accessibility_bus = prepare_accessibility_bus(df_accessibility_bus, gdf_stops)
    accessibility_tramway = prepare_accessibility_tramway(gdf_stops)
    accessibility_metro = prepare_accessibility_metro(gdf_stops)
    accessibility_train = prepare_accessibility_train(df_accessibility_train, gdf_stops)
    accessibility_airport_shuttle = prepare_accessibility_airport_shuttle(gdf_stops)
    accessibility_cableway = prepare_accessibility_cableway(gdf_stops)
    accessibility_funicular = prepare_accessibility_funicular(gdf_stops)
    stops = prepare_stops(gdf_stops)
    stops = join_stops_to_lines(lines, stops)
    # These 7 accessibility tables each cover a disjoint mode (accessibility_bus only mode
    # == "Bus", accessibility_train only LocalTrain/RapidTransit/regionalRail,
    # etc.), and no (stop_id, route_long_name) pair spans two modes, so none
    # of them share a key today - see join_accessibility's docstring. The
    # precedence order below only matters as a safety net if that changes:
    # bus < tramway < metro < train < airport shuttle < cableway < funicular.
    stops = join_accessibility(
        stops,
        accessibility_bus,
        accessibility_tramway,
        accessibility_metro,
        accessibility_train,
        accessibility_airport_shuttle,
        accessibility_cableway,
        accessibility_funicular,
    )
    stops = drop_unrated_ter_platforms(stops)
    stops = add_streetview_coordinates(stops, df_entrances, df_entrance_relations, df_stop_relations)
    stops = add_station_operator(stops, df_stations, df_stop_relations)
    stops.to_file(OUT_STOPS, driver="GeoJSON")
    print(f"  Written {len(stops)} stops → {OUT_STOPS}")

    print("Counting each line's stops by accessibility...")
    lines = join_line_accessibility(lines, stops)
    lines.to_file(OUT_LINES, driver="GeoJSON")
    print(f"  Written {len(lines)} lines → {OUT_LINES}")


if __name__ == "__main__":
    main()

"""Tests for build_contacts.py: the merge on synthetic operators, and the
stations of the processed data.

Run with:
    python -m pytest tests/test_build_contacts.py
"""

import json
import sys

import pytest

sys.path.insert(0, "src")

from build_contacts import (
    HANDWRITTEN,
    OUT_LINES,
    OUT_STOPS,
    by_line_id,
    build_operators,
    read_properties,
    station_operators,
)


def test_build_operators():
    rows = [
        {
            "operatorname": "RATP Cap Rive Droite",
            "phone": "0800 10 20 20",  # IDFM's number: in the fallback
            "email": "https://www.iledefrance-mobilites.fr/aide-et-contacts/nous-ecrire",
            # An IDFM page, even a network's: it says nothing useful.
            "url": "https://www.iledefrance-mobilites.fr/actualites/locales/rive-droite",
        },
        {"operatorname": "RATP", "phone": "34 24"},  # its group's number
        {  # a form on the same website as its group's
            "operatorname": "SNCF",
            "email": "https://www.transilien.com/fr/page-services/nous-contacter",
        },
        {
            "operatorname": "Transdev Cœur Essonne",
            "phone": " 01 69 46 69 00 ",
            "email": "s.client.coeur@transdev.com",
            "url": "https://www.iledefrance-mobilites.fr/actualites/locales/coeur-dessonne",
            "furtherdetails": "https://x.com/CoeurEs_IDFM",
        },
        {
            "operatorname": "Bluestation",
            "email": "https://tisse.kidf.io/",
            "url": "www.puteaux.fr",
            "furtherdetails": float("nan"),  # how pandas gives an empty cell
        },
        {"operatorname": "Origami", "url": "https://www.ratpcap.com/origami/"},  # no other contact
    ]
    def contact(kind, value):
        return {"kind": kind, "label": "", "value": value}

    handwritten = {
        "groups": {
            "RATP": {"accessibility": [], "general": [contact("phone", "3424")]},
            "SNCF": {
                "accessibility": [],
                "general": [contact("form", "https://www.transilien.com/fr/nous-contacter")],
            },
        },
        "fallback": {
            "accessibility": [],
            "general": [
                contact("form", "https://www.iledefrance-mobilites.fr/aide-et-contacts/nous-ecrire"),
                contact("phone", "0800 10 20 20"),
            ],
        },
        "operator_groups": {"RATP": "RATP", "RD ": "RATP", "STRETTO": "RATP", "SNCF": "SNCF"},
        "social": {"SNCF": [{"network": "Instagram", "url": "https://www.instagram.com/sncf"}]},
    }
    names = {
        "RATP", "RATP Cap Rive Droite", "Transdev Cœur Essonne", "Bluestation", "RD Bièvre", "SNCF",
        "Origami",
    }
    assert build_operators(names, rows, handwritten) == {
        "Bluestation": {"form": "https://tisse.kidf.io/"},  # a form: no website
        "Origami": {"website": "https://www.ratpcap.com/origami/"},
        "RATP": {"group": "RATP"},
        "RATP Cap Rive Droite": {"group": "RATP"},
        "RD Bièvre": {"group": "RATP"},  # missing from liste-transporteurs
        "SNCF": {
            "group": "SNCF",
            "social": [{"network": "Instagram", "url": "https://www.instagram.com/sncf"}],
        },
        "Transdev Cœur Essonne": {
            "phone": "01 69 46 69 00",
            "email": "s.client.coeur@transdev.com",
            "social": [{"network": "X", "url": "https://x.com/CoeurEs_IDFM"}],
        },
    }


@pytest.mark.skipif(
    not (OUT_LINES.exists() and OUT_STOPS.exists()), reason="run prepare_data.py first"
)
def test_rer_a_b_d_have_their_stations():
    """RER A, B and D have stations run by RATP and others by SNCF."""
    line_operator = {
        line["route_id"]: line["operatorname"] for line in read_properties(OUT_LINES)
    }
    stations = station_operators(read_properties(OUT_STOPS), line_operator)
    rer_a, rer_b, rer_d = "IDFM:C01742", "IDFM:C01743", "IDFM:C01728"
    assert {rer_a, rer_b, rer_d} <= stations.keys()
    assert stations[rer_a]["Auber"] == "RATP"
    assert stations[rer_b]["Aulnay-sous-Bois"] == "SNCF"
    assert stations[rer_d]["Châtelet - Les Halles"] == "RATP"


def test_by_line_id_gives_every_line_of_a_name_its_values():
    """Two lines can share a name (both "Remplacement RER B", north and
    south): each gets the values, not just the last one."""
    lines = [
        {"route_id": "north", "mode": "Bus", "route_long_name": "Remplacement RER B"},
        {"route_id": "south", "mode": "Bus", "route_long_name": "Remplacement RER B"},
        {"route_id": "rer", "mode": "RER", "route_long_name": "B"},
    ]
    operators = ["SNCF", "RATP"]
    assert by_line_id({"Bus Remplacement RER B": operators, "Bus 1": []}, lines) == {
        "north": operators, "south": operators,
    }


@pytest.mark.skipif(not OUT_LINES.exists(), reason="run prepare_data.py first")
@pytest.mark.parametrize("key", ["line_social", "shared_lines"])
def test_line_names_match_lines(key):
    """Every "<mode> <line name>" of src/contacts.json is a line of ours (a
    typo or a renamed line would drop its values). Replacement buses are left
    out: they are on the map only while works are planned."""
    by_name = json.loads(HANDWRITTEN.read_text())[key]
    lines = read_properties(OUT_LINES)
    names = [name for name in by_name if not name.startswith("Bus Remplacement ")]
    assert [name for name in names if not by_line_id({name: []}, lines)] == []

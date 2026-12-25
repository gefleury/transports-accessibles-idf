"""Build site/data/contacts.json: whom to contact about each line and station.

Merges three sources:
- src/contacts.json, written by hand:
  - groups: contacts of each operator group (RATP, SNCF), split into
    "accessibility" (channels for accessibility problems), "general" and
    "mediation" (its mediator, when the customer service's answer is not
    good);
  - discrimination: the Défenseur des droits' contacts, for disability
    discrimination;
  - region_mediation: the Région Île-de-France's mediator, for lines whose
    operator has no mediator of its own;
  - association: an association that helps disabled people assert their
    rights (APF France handicap);
  - fallback: contacts for every line (Île-de-France Mobilités), same
    split, and its social network accounts ("social");
  - operator_groups: operator name prefix → group;
  - shared_lines: "<mode> <line name>" → the operators that run its trains
    or buses (RER A and B and their replacement buses: SNCF in
    referentiel-des-lignes's operatorname, RATP in its
    additionaloperators, which we don't read);
  - social: operator name → extra social network accounts, as
    {network, url};
  - line_social: "<mode> <line name>" (e.g. "Métro 1", "RER A") → the
    line's own social network accounts, same format.
  Each contact is {kind: form | email | phone, label, value}, with an
  optional note (e.g. opening hours).
- data/liste-transporteurs.csv: each operator's customer service (phone,
  email or form, website, X account);
- data/processed/: each line's operator, and the operator of each station
  ("gare").

Output (site/data/contacts.json):
- checked, groups, discrimination, region_mediation, association, fallback:
  copied from src/contacts.json;
- operators: operator name → {group, phone, email, form, website, social},
  for every operator of our lines and stations; missing values left out;
  website only if there is no phone, email or form, and never an IDFM page
  (its home, news or generic network pages say nothing useful);
- lines: line id → operator;
- line_social: line id → the line's own social network accounts;
- shared_lines: line id → the operators that run its trains;
- stations: line id → {station name → station operator}, only for the lines
  with a station run by a company other than the line's operator (RER A, B
  and D).

Run from the repo root, after prepare_data.py:

    python src/build_contacts.py
"""

import json
import re
from collections import defaultdict
from pathlib import Path
from urllib.parse import urlparse

import pandas as pd

from prepare_data import OUT_LINES, OUT_STOPS, RAW_OPERATORS

HANDWRITTEN = Path("src/contacts.json")
OUT_PATH = Path("site/data/contacts.json")

IDFM_HOST = "www.iledefrance-mobilites.fr"
SOCIAL_NETWORKS = {"x.com": "X", "twitter.com": "X"}


def clean(value) -> str | None:
    """The stripped string, or None if empty or missing."""
    if not isinstance(value, str):  # NaN from pandas
        return None
    return value.strip() or None


def is_idfm(url: str) -> bool:
    return urlparse(url).hostname == IDFM_HOST


def digits(phone: str) -> str:
    return re.sub(r"\D", "", phone)


def social_network(url: str) -> str:
    """Name of the social network a URL points to (its host if unknown)."""
    host = urlparse(url).hostname.removeprefix("www.")
    return SOCIAL_NETWORKS.get(host, host)


def operator_contacts(row: dict, shown: list[dict]) -> dict:
    """Contacts of one liste-transporteurs row, without those already shown
    (shown: hand-written contacts): same phone number, or a form on the same
    website. Its website only if no phone, email or form is left, and if not
    on the IDFM website.

    Its "email" column holds either an email address or a form URL.
    """
    shown_phones = {digits(c["value"]) for c in shown if c["kind"] == "phone"}
    shown_sites = {urlparse(c["value"]).hostname for c in shown if c["kind"] == "form"}
    contacts = {}
    phone = clean(row.get("phone"))
    if phone and digits(phone) not in shown_phones:
        contacts["phone"] = phone
    email = clean(row.get("email"))
    if email and email.startswith("http"):
        if urlparse(email).hostname not in shown_sites:
            contacts["form"] = email
    elif email and "@" in email:
        contacts["email"] = email
    website = clean(row.get("url"))
    if website and not website.startswith("http"):
        website = "https://" + website
    if website and not contacts and not is_idfm(website):  # a home page: only if nothing else
        contacts["website"] = website
    social = clean(row.get("furtherdetails"))
    if social:
        contacts["social"] = [{"network": social_network(social), "url": social}]
    return contacts


def operator_group(name: str, operator_groups: dict[str, str]) -> str | None:
    """The group of the first prefix the operator's name starts with."""
    return next(
        (group for prefix, group in operator_groups.items() if name.startswith(prefix)), None
    )


def build_operators(names: set[str], rows: list[dict], handwritten: dict) -> dict:
    """Contacts of each operator: its group, liste-transporteurs row (minus
    what its group and the fallback already show), extra social networks."""
    by_name = {row["operatorname"]: row for row in rows}
    operators = {}
    for name in sorted(names):
        group = operator_group(name, handwritten["operator_groups"])
        shown = [
            contact
            for contacts in (handwritten["fallback"], handwritten["groups"].get(group, {}))
            for contact in contacts.get("accessibility", []) + contacts.get("general", [])
        ]
        contacts = operator_contacts(by_name.get(name, {}), shown)
        social = contacts.pop("social", []) + handwritten["social"].get(name, [])
        operators[name] = {"group": group, **contacts, "social": social}
        operators[name] = {key: value for key, value in operators[name].items() if value}
    return operators


def by_line_id(by_name: dict[str, list], lines: list[dict]) -> dict:
    """The same values keyed by line id instead of "<mode> <line name>":
    for every line of that name (e.g. both "Remplacement RER B", north and
    south). Names matching no line are left out."""
    return {
        line["route_id"]: by_name[name]
        for line in lines
        if (name := f"{line['mode']} {line['route_long_name']}") in by_name
    }


def station_operators(stops: list[dict], line_operator: dict[str, str]) -> dict:
    """Station name → station operator, for the lines with a station run by
    a company other than the line's operator."""
    by_line = defaultdict(dict)
    for stop in stops:
        if stop.get("station_operator"):
            by_line[stop["id"]][stop["stop_name"]] = stop["station_operator"]
    return {
        line: dict(sorted(stations.items()))
        for line, stations in sorted(by_line.items())
        if any(operator != line_operator.get(line) for operator in stations.values())
    }


def read_properties(path: Path) -> list[dict]:
    return [feature["properties"] for feature in json.loads(path.read_text())["features"]]


def main() -> None:
    handwritten = json.loads(HANDWRITTEN.read_text())
    rows = pd.read_csv(RAW_OPERATORS, sep=";", dtype=str).to_dict("records")
    lines = read_properties(OUT_LINES)
    line_operator = {
        line["route_id"]: line["operatorname"] for line in lines if line["operatorname"]
    }
    stops = read_properties(OUT_STOPS)
    stations = station_operators(stops, line_operator)
    names = set(line_operator.values()) | {
        stop["station_operator"] for stop in stops if stop.get("station_operator")
    }
    payload = {
        "checked": handwritten["checked"],
        "groups": handwritten["groups"],
        "discrimination": handwritten["discrimination"],
        "region_mediation": handwritten["region_mediation"],
        "association": handwritten["association"],
        "fallback": handwritten["fallback"],
        "operators": build_operators(names, rows, handwritten),
        "lines": dict(sorted(line_operator.items())),
        "line_social": by_line_id(handwritten["line_social"], lines),
        "shared_lines": by_line_id(handwritten["shared_lines"], lines),
        "stations": stations,
    }
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    with OUT_PATH.open("w") as f:
        json.dump(payload, f, ensure_ascii=False, separators=(",", ":"))
    print(f"wrote {OUT_PATH} ({OUT_PATH.stat().st_size / 1e3:.0f} kB)")


if __name__ == "__main__":
    main()

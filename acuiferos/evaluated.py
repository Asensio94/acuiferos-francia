"""docs/evaluated.json: every piezometer the month was judged on, with or without a signal.

signals.json only carries the low ones, so a water body with no signal could be all normal or never
read. This file lists every piezometer with a series: "evaluated" when its last complete month has a
class, "no_data" when it has none (no reading, too few readings, or under 15 years of reference),
and the id of its signal or null. It follows terra-aperta's "conjunto evaluado" proposal and does
not touch the contract of signals.json.
"""
from __future__ import annotations

import calendar
import json
from collections import Counter
from datetime import datetime, timezone

from .config import DOCS_DIR, LOW_P, MIN_REFERENCE_YEARS
from .ips import LOW_CLASSES
from .report import Point, Report
from .signals import KIND, SOURCE

VERSION = 1
# Hub'Eau's codes_masse_eau_edl: groundwater bodies of the Sandre referential, "état des lieux 2019"
# version (MasseDEauSouterraine_VEDL2019), the one the SDAGE 2022-2027 are built on. All the codes in
# data/stations.csv are in it, with the same names; earlier versions miss a quarter of them.
SCHEME = "fr-sandre-mesout-edl2019"
RULE = (f"Clase del último mes completo frente al mismo mes de los demás años (al menos {MIN_REFERENCE_YEARS}); "
        f"señal si la probabilidad es {LOW_P:.2f} o menos (bajo o muy bajo)").replace("0.", "0,")


def unit(p: Point) -> dict:
    s, r = p.station, p.now
    u = {"id": s["bss_id"], "country": "FR",
         "territory": {"scheme": SCHEME, "code": s["water_body"]} if s["water_body"] else None}
    if s["lon"] and s["lat"]:
        u["point"] = [float(s["lon"]), float(s["lat"])]
    if r.status == "ok":
        u.update({"status": "evaluated", "class": r.cls, "p": r.p, "years": r.years})
    else:
        # ips.Reading's own words: "no_data" (no reading that month), "incomplete" (too few readings),
        # "short_record" (under 15 years of reference). All three are "no observation", never a zero.
        u.update({"status": "no_data", "reason": r.status})
    u["signal"] = s["bss_id"] if r.status == "ok" and r.cls in LOW_CLASSES else None
    return u


def territories(units: list[dict], names: dict[str, str]) -> list[dict]:
    """Per water body: how many piezometers, how many evaluated, how many low. The check a page needs
    ("4 of 15, 7 without data") without walking the 3 000 units."""
    total, evaluated, low = Counter(), Counter(), Counter()
    for u in units:
        code = (u["territory"] or {}).get("code")
        if not code:
            continue
        total[code] += 1
        evaluated[code] += u["status"] == "evaluated"
        low[code] += u["signal"] is not None
    return [{"code": c, "name": names.get(c) or None, "units": total[c], "evaluated": evaluated[c],
             "no_data": total[c] - evaluated[c], "low": low[c]} for c in sorted(total)]


def document(rep: Report, now: datetime) -> dict:
    y, m = int(rep.month[:4]), int(rep.month[5:7])
    points = sorted(rep.points, key=lambda p: p.station["bss_id"])
    units = [unit(p) for p in points]
    names = {p.station["water_body"]: p.station["water_body_name"] for p in points}
    return {"source": SOURCE, "version": VERSION,
            "generated": now.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%MZ"),
            "kind": KIND,
            "period": {"start": f"{rep.month}-01", "end": f"{rep.month}-{calendar.monthrange(y, m)[1]:02d}"},
            "rule": RULE,
            "territory_scheme": {"id": SCHEME, "label": "Masses d'eau souterraine, référentiel Sandre, "
                                 "version état des lieux 2019 (SDAGE 2022-2027)"},
            "territories": territories(units, names),
            "units": units}


def write(rep: Report, now: datetime) -> dict:
    """evaluated.json, and evaluated-territories.json: the same file without the units (about a tenth
    of it), for a page that only needs the count of one water body."""
    doc = document(rep, now)
    summary = {k: v for k, v in doc.items() if k != "units"}
    for name, content in (("evaluated.json", doc), ("evaluated-territories.json", summary)):
        with (DOCS_DIR / name).open("w", encoding="utf-8", newline="\n") as f:
            json.dump(content, f, ensure_ascii=False, separators=(",", ":"))
    return doc

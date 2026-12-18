import json
from collections import Counter
from datetime import date, datetime, timezone

import pytest
from jsonschema import Draft202012Validator

from acuiferos import evaluated, report, signals, store
from acuiferos.ips import classify
from acuiferos.report import Point, Report
from test_signals import SCHEMA, point, station

NOW = datetime(2026, 10, 22, 7, 5, tzinfo=timezone.utc)


def short(bss_id):
    """A well with five years of record: it has a level in 2026-09 but no class."""
    series = {f"{y}-09": (10.0, 30) for y in range(2021, 2027)}
    r = classify(series, "2026-09")
    return Point(station(bss_id), series, r, r, r)


def report_with_gaps():
    pts = [point("BSS1", 9.0), point("BSS2", 10.035, insee="2A004"), point("BSS3", 10.13), point("BSS4", 11.0),
           point("BSS5", 9.5, insee="", lon="", lat=""), short("BSS6")]
    pts[3].station["water_body"] = ""  # no water body: listed, but in no territory
    return Report("2026-09", pts, [], "2026-10-21")


def test_every_signal_has_its_evaluated_unit():
    rep = report_with_gaps()
    sig = signals.document(rep, {}, NOW)["signals"]
    units = {u["id"]: u for u in evaluated.document(rep, NOW)["units"]}
    assert sig and all(units[s["id"]]["status"] == "evaluated" and units[s["id"]]["signal"] == s["id"] for s in sig)
    assert {u["id"] for u in units.values() if u["signal"]} == {s["id"] for s in sig}
    # The same value: the class in the unit is the status of the signal.
    assert all(signals.STATUS[units[s["id"]]["class"]] == s["status"] for s in sig)
    assert all(s["details"]["water_body_code"] == units[s["id"]]["territory"]["code"] for s in sig)


def test_a_normal_well_is_listed_without_a_signal_and_a_short_one_is_no_data():
    doc = evaluated.document(report_with_gaps(), NOW)
    units = {u["id"]: u for u in doc["units"]}
    assert len(units) == 6
    assert units["BSS3"]["status"] == "evaluated" and units["BSS3"]["class"] == "normal"
    assert units["BSS3"]["signal"] is None and units["BSS3"]["p"] > 0.2
    assert units["BSS6"] == {"id": "BSS6", "country": "FR",
                             "territory": {"scheme": evaluated.SCHEME, "code": "AG314"},
                             "point": [2.1696, 50.97109], "status": "no_data", "reason": "short_record",
                             "signal": None}
    assert "value" not in units["BSS6"] and "class" not in units["BSS6"]  # never a zero
    assert units["BSS4"]["territory"] is None and "point" not in units["BSS5"]
    assert doc["period"] == {"start": "2026-09-01", "end": "2026-09-30"}
    assert doc["generated"] == "2026-10-22T07:05Z" and doc["kind"] == "groundwater_level"


def test_the_territories_add_up():
    doc = evaluated.document(report_with_gaps(), NOW)
    assert doc["territories"] == [{"code": "AG314", "name": "Sables", "units": 5, "evaluated": 4,
                                   "no_data": 1, "low": 3}]


def test_signals_still_follow_the_contract_with_the_water_body_code():
    doc = signals.document(report_with_gaps(), {}, NOW)
    errors = [f"{list(e.absolute_path)}: {e.message}" for e in Draft202012Validator(SCHEMA).iter_errors(doc)]
    assert errors == [] and doc["signals"][0]["details"]["water_body_code"] == "AG314"


def test_write_puts_both_files_in_docs(tmp_path, monkeypatch):
    monkeypatch.setattr(evaluated, "DOCS_DIR", tmp_path)
    doc = evaluated.write(report_with_gaps(), NOW)
    full = json.loads((tmp_path / "evaluated.json").read_text(encoding="utf-8"))
    summary = json.loads((tmp_path / "evaluated-territories.json").read_text(encoding="utf-8"))
    assert full == doc and summary == {k: v for k, v in doc.items() if k != "units"}


@pytest.mark.skipif(not store.load_stations(), reason="needs the stored series")
def test_the_real_data_add_up():
    """On the committed series: one unit per piezometer with a series, the counts per water body match
    the units, and every signal has its unit. Champigny (HG103) was 22 = 15 + 7 with 4 low in
    November 2026; the series change every day, so only the identities are asserted."""
    rep = report.build(date.today())
    doc = evaluated.document(rep, NOW)
    sig = signals.document(rep, {}, NOW)["signals"]
    units = doc["units"]
    assert len(units) == len(rep.points) == len({u["id"] for u in units})
    assert {u["id"] for u in units if u["signal"]} == {s["id"] for s in sig}
    by = Counter((u["territory"] or {}).get("code") for u in units)
    for t in doc["territories"]:
        assert t["units"] == by[t["code"]] == t["evaluated"] + t["no_data"] and t["low"] <= t["evaluated"]
    assert sum(t["units"] for t in doc["territories"]) + by[None] == len(units)

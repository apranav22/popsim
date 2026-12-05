"""Nexus17 export: evidence rules + both import contracts."""
import json
import sys

import pandas as pd
import pytest

from popsim import paths
from popsim.export_nexus17 import DIRECTORY_CHANNELS, SNAP_COLUMNS, directory_access, export, snap_fields

NEXUS = paths.REPO / "nexus17"


def _ev(**cols):
    base = dict(ACCESSINET=1, SMARTPHONE=1, LAPTOP=1, COMPOTHX=2, TEL=1, LNGI=1, all_adults_dout=False)
    base.update(cols)
    return pd.DataFrame([base])


@pytest.mark.parametrize("cols, online", [
    ({}, "Available"),                                                    # internet + devices
    (dict(ACCESSINET=2, LAPTOP=2), "Available"),                          # free internet + smartphone
    (dict(ACCESSINET=3), "Unknown"),                                      # no internet but has devices
    (dict(ACCESSINET=3, SMARTPHONE=2, LAPTOP=2, COMPOTHX=2), "Blocked"),  # no internet, no device
    (dict(ACCESSINET=8), "Unknown"),                                      # ACS-suppressed
    (dict(ACCESSINET=1, SMARTPHONE=2, LAPTOP=2, COMPOTHX=2), "Unknown"),  # paid internet, no device reported
])
def test_online_rule(cols, online):
    assert directory_access(_ev(**cols)).Online[0] == online


def test_phone_in_person_and_never_inferred():
    a = directory_access(_ev(TEL=2, all_adults_dout=True))
    assert a.Phone[0] == "Blocked" and a["In person"][0] == "Blocked"
    a = directory_access(_ev())
    assert a["In person"][0] == "Unknown"  # never asserted Available: time/transit not in PUMS
    assert a.Mail[0] == "Unknown" and a["Documents ready"][0] == "Unknown"
    assert list(a.columns) == ["Online", "Phone", "In person", "Mail", "Documents ready", "English"]


@pytest.mark.parametrize("lngi, english", [(1, "Available"), (2, "Blocked"), (None, "Unknown")])
def test_english_fact(lngi, english):
    assert directory_access(_ev(LNGI=lngi)).English[0] == english


def test_snap_fields():
    assert snap_fields(_ev()).iloc[0].to_dict() == {"mobile": "true", "center": ""}
    assert snap_fields(_ev(SMARTPHONE=2, all_adults_dout=True)).iloc[0].to_dict() == {"mobile": "false", "center": "false"}
    assert snap_fields(_ev(ACCESSINET=3)).mobile[0] == ""  # phone but no data: unknown


def test_snap_columns_match_nexus17_fixture():
    fixture = NEXUS / "public" / "fixture.csv"
    if not fixture.exists():
        pytest.skip("nexus17 not checked out")
    assert fixture.read_text(encoding="utf-8").splitlines()[0].split(",") == SNAP_COLUMNS


@pytest.fixture(scope="module")
def exported(tmp_path_factory):
    if not (paths.runs() / "baseline" / "households.parquet").exists():
        pytest.skip("needs a finished run: python -m popsim.run --run-id baseline")
    out = tmp_path_factory.mktemp("nexus17")
    export("baseline", out, directory_n=300, snap_n=60, snap_cohort="snap_or_income200", borough="Bronx", seed=1)
    return out


def test_directory_json_passes_directory_tsx_checks(exported):
    rows = json.loads((exported / "directory_population.json").read_text())
    # mirrors the upload validation in nexus17/Directory.tsx
    assert isinstance(rows, list) and rows
    assert len({r["id"] for r in rows}) == len(rows)
    for r in rows:
        assert isinstance(r["id"], str) and r["id"].strip()
        assert isinstance(r["access"], dict)
        assert all(k in DIRECTORY_CHANNELS and v in ("Available", "Blocked", "Unknown") for k, v in r["access"].items())


def test_snap_csv_accepted_by_nexus17_api(exported):
    pytest.importorskip("fastapi")
    sys.path.insert(0, str(NEXUS))
    try:
        from api import Scenario, Upload, ingest, simulate
    finally:
        sys.path.remove(str(NEXUS))
    cases = ingest(Upload(format="csv", content=(exported / "snap_cases.csv").read_text(encoding="utf-8")))
    assert len(cases) == 60 and all(c["borough"] == "Bronx" for c in cases)
    for c in cases:
        simulate(Scenario(record=c, patch={"mobile": True}))


def test_access_map_covers_every_household(exported):
    m = json.loads((exported / "access_map.json").read_text())
    hh = pd.read_parquet(paths.runs() / "baseline" / "households.parquet", columns=["county", "is_gq"])
    bronx = int(((hh.county == "005") & ~hh.is_gq).sum())
    assert m["meta"]["households"] == bronx  # export() was run for the Bronx
    keys = [tuple(sorted(p.items())) for p in m["profiles"]]
    assert len(keys) == len(set(keys)), "duplicate profiles"
    for p in m["profiles"]:
        assert set(p) <= set(m["channels"]) | set(m["facts"]) and set(p.values()) <= {"Available", "Blocked"}
    assert all(len(t["n"]) == len(m["profiles"]) and t["d"].startswith("M") for t in m["tracts"])
    assert sum(sum(t["n"]) for t in m["tracts"]) == bronx

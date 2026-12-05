"""Fare-free bus backtest: fare-saving arithmetic and the observed pilot figures."""
import json

import pytest

from popsim import paths
from popsim.farefree import FULL, HALF, OBSERVED, SYSTEM_GROWTH, fare_saving

OUT = paths.REPO / "nexus17" / "public" / "popsim" / "farefree.json"


def test_fare_saving_prices_each_fare_class():
    mix = {"Metrocard - Full Fare": 40, "OMNY - Full Fare": 10, "Metrocard - Seniors & Disability": 20,
           "OMNY - Fair Fare": 10, "Metrocard - Students": 10, "Metrocard - Unlimited 7-Day": 10}
    s, shares = fare_saving(mix)
    assert s == pytest.approx(0.5 * FULL + 0.3 * HALF)  # students and pass holders save nothing at the margin
    assert sum(shares.values()) == pytest.approx(1.0)


def test_observed_matches_mta_headline():
    pre = sum(p for p, _ in OBSERVED.values())
    gross = 100 * sum(i for _, i in OBSERVED.values()) / pre
    assert gross == pytest.approx(30, abs=1)               # MTA: weekday +30% (school months)
    assert 100 * ((1 + gross / 100) / (1 + SYSTEM_GROWTH) - 1) == pytest.approx(23, abs=1.5)  # IBO: ~24% net


def test_export(tmp_path):
    if not OUT.exists():
        pytest.skip("run: python -m popsim.farefree --run baseline")
    d = json.loads(OUT.read_text())
    assert {r["route"] for r in d["routes"]} == set(OBSERVED)
    assert all(0 < r["fare_saved"] <= FULL for r in d["routes"])
    assert 10 < d["citywide"]["M1"] < 40 and d["citywide"]["IBO"]["primary"] == 25.0
    assert "NaN" not in OUT.read_text()

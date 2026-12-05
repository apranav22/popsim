"""SNAP gap export: cell layout, totals, and the independent ACS validation."""
import json

import numpy as np
import pytest

from popsim import paths

OUT = paths.REPO / "nexus17" / "public" / "popsim" / "snap_gap.json"


@pytest.fixture(scope="module")
def gap():
    if not OUT.exists():
        pytest.skip("run: python -m popsim.snap --run baseline")
    return json.loads(OUT.read_text())


def test_cells_are_consistent(gap):
    tr = gap["tracts"].values()
    assert all(len(t["c"]) == 48 and sum(t["c"]) <= t["hh"] for t in tr)
    c = np.array([t["c"] for t in tr]).sum(0).reshape(3, 2, 8)  # band x snap x barrier bits
    total_hh, total_snap = sum(t["hh"] for t in tr), sum(t["snap"] for t in tr)
    assert total_hh == gap["meta"]["households"]
    assert c[:, 1].sum() <= total_snap                            # SNAP households under 200% <= all SNAP households
    gap130, gap200 = c[0, 0].sum(), c[:, 0].sum()
    assert 0 < gap130 < gap200 < total_hh                         # wider screens only add households


def test_snap_receipt_validates_against_acs(gap):
    v = gap["validation"]
    assert abs(v["synthetic"] / v["acs"] - 1) < 0.05              # citywide within 5% of ACS B22010
    assert v["tract_share_correlation"] > 0.85
    assert all(abs(b["synthetic_pct"] - b["acs_pct"]) < 3 for b in v["boroughs"])

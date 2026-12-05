"""Route builder export: the browser algorithm (RouteBuilder.tsx), replayed here, reproduces the IBX results."""
import json

import numpy as np
import pytest

from popsim import paths

OUT = paths.REPO / "nexus17" / "public" / "popsim" / "route_builder.json"
IBX = paths.REPO / "nexus17" / "public" / "popsim" / "ibx_benefits.json"


@pytest.fixture(scope="module")
def model():
    if not (OUT.exists() and IBX.exists()):
        pytest.skip("run: python -m popsim.route --run baseline (and popsim.ibx)")
    return json.loads(OUT.read_text()), json.loads(IBX.read_text())


def replay(m, stops, radius):
    """Same steps as RouteBuilder.tsx: nearest placed station within radius, bg-share weights."""
    blocks = np.array([b[:8] for b in m["blocks"]], dtype=float)
    F, bgs = m["meta"]["bg_fields"], np.array(m["bgs"])
    xy = np.array([[s["x"], s["y"]] for s in stops])
    d = np.hypot(blocks[:, 5, None] - xy[None, :, 0], blocks[:, 6, None] - xy[None, :, 1]).min(axis=1)
    near = d <= radius / m["meta"]["ft_per_unit"]
    newly = near & (blocks[:, 7] > radius)
    g = blocks[:, 1].astype(int)
    fh = np.zeros(len(bgs))
    ok = newly & (g >= 0)
    np.add.at(fh, g[ok], blocks[ok, 2] / bgs[g[ok], F.index("hh")])
    return {"near_hh": blocks[near, 2].sum(), "jobs": blocks[near, 4].sum(), "newly_hh": blocks[newly, 2].sum(),
            "newly_noveh_pct": 100 * (fh * bgs[:, F.index("noveh")]).sum() / (fh * bgs[:, F.index("hh")]).sum()}


def test_totals_and_frame(model):
    m, _ = model
    assert sum(b[2] for b in m["blocks"]) == pytest.approx(sum(g[m["meta"]["bg_fields"].index("hh")] for g in m["bgs"]), rel=1e-6)
    w, h = m["meta"]["viewBox"]
    assert all(0 <= b[5] <= w and 0 <= b[6] <= h for b in m["blocks"])
    assert len(m["presets"]["Interborough Express (MTA plan)"]) == 18
    assert "NaN" not in OUT.read_text()


def test_ibx_preset_reproduces_ibx_export(model):
    m, ibx = model
    got = replay(m, m["presets"]["Interborough Express (MTA plan)"], 2640)
    g = ibx["groups"]
    # centroids are rounded to 0.1 map unit (~15 ft), so a handful of blocks on the 1/2-mile edge can flip
    assert got["near_hh"] == pytest.approx(g["near_ibx"]["households"], rel=0.01)
    assert got["newly_hh"] == pytest.approx(g["newly_served"]["households"], rel=0.01)
    assert got["jobs"] == pytest.approx(ibx["jobs_near_ibx"], rel=0.01)
    assert got["newly_noveh_pct"] == pytest.approx(g["newly_served"]["no_vehicle_pct"], abs=0.5)

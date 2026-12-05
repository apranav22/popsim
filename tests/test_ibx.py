"""IBX counterfactual export: reference stations + browser model == Python classification."""
import json

import numpy as np
import pandas as pd
import pytest

from popsim import paths

OUT = paths.REPO / "nexus17" / "public" / "popsim" / "ibx_benefits.json"


def test_reference_stations():
    st = pd.read_csv(paths.REFERENCE / "ibx_stations.csv").fillna({"connections": ""})
    assert len(st) == 18 and list(st.order) == list(range(1, 19))  # MTA ibx.mta.info/map lists 18
    assert st.station.iloc[0] == "Brooklyn Army Terminal" and st.station.iloc[-1] == "Roosevelt Av"
    assert st.lat.between(40.60, 40.76).all() and st.lon.between(-74.05, -73.84).all()
    # Queens stations sit north of the Brooklyn ones (the line runs south-west to north-east)
    assert st[st.borough == "Queens"].lat.min() > st[st.borough == "Brooklyn"].lat.median()


@pytest.fixture(scope="module")
def model():
    if not OUT.exists():
        pytest.skip("run: python -m popsim.ibx --run baseline")
    return json.loads(OUT.read_text())


def test_browser_model_matches_python(model):
    """Recompute 1/2-mile, all-stations results exactly as Ibx.tsx does and compare with the Python groups."""
    F, bgs, r = model["meta"]["bg_fields"], np.array(model["bgs"]), 2640
    fh, fp = np.zeros(len(bgs)), np.zeros(len(bgs))
    near_hh = jobs = 0.0
    for t, g, h, p, j, ds, ib in model["blocks"]:
        if not any(d <= r for _, d in ib):
            continue
        near_hh += h
        jobs += j
        if ds > r and g >= 0:
            fh[g] += h / bgs[g, F.index("hh")] if bgs[g, F.index("hh")] else 0
            fp[g] += p / bgs[g, F.index("p")] if bgs[g, F.index("p")] else 0
    g = model["groups"]
    assert near_hh == pytest.approx(g["near_ibx"]["households"], rel=1e-4)
    assert jobs == model["jobs_near_ibx"]
    new = g["newly_served"]
    assert (fh * bgs[:, F.index("hh")]).sum() == pytest.approx(new["households"], rel=1e-4)
    noveh = 100 * (fh * bgs[:, F.index("noveh")]).sum() / (fh * bgs[:, F.index("hh")]).sum()
    assert noveh == pytest.approx(new["no_vehicle_pct"], abs=0.01)
    assert "NaN" not in OUT.read_text()  # browsers reject NaN in JSON

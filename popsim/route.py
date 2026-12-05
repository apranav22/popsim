"""Draw-your-own-route counterfactual: citywide ingredients for Nexus17's route builder (?view=route).

    python -m popsim.route --run baseline        # -> nexus17/public/popsim/route_builder.json

The IBX export (popsim.ibx) ships distances to 18 fixed stations. A route the analyst draws has stations
anywhere in the city, so this export ships every populated or employed 2020 census block with its centroid in
the map's SVG frame instead, and the browser measures walk distance to whatever stations are placed.

Same method as popsim.ibx (see its docstring): straight-line walk catchments from station points; "today" =
MTA subway + Staten Island Railway; each block's share of its block group's occupied housing units (2020 PL
H1) / persons (P1) is applied to that block group's PopSim synthetic households / persons; LODES 2024 jobs.
Block centroids are rounded to 0.1 SVG unit (~15 ft at NYC scale), so browser distances match an exact
computation to within about 15 ft. This is an accessibility counterfactual, not a ridership forecast.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import logging
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
from scipy.spatial import cKDTree

from . import paths
from .export_nexus17 import _svg_paths
from .ibx import _xy, bg_attributes, block_estimates, blocks, synthetic

log = logging.getLogger(__name__)
OUT = paths.REPO / "nexus17" / "public" / "popsim" / "route_builder.json"
BLOCK_FIELDS = ["tract", "bg", "households", "persons", "jobs", "x", "y", "ft_to_subway"]


def build(run: str) -> dict:
    subway = pd.read_csv(paths.subway_stations())
    ibx = pd.read_csv(paths.REFERENCE / "ibx_stations.csv")
    hh, pp = synthetic(run)
    b = block_estimates(blocks(), hh, pp)
    sxy = _xy(subway["GTFS Longitude"], subway["GTFS Latitude"])
    b["d_sub"], _ = cKDTree(sxy).query(b[["x", "y"]].to_numpy())
    b = b[(b.hh_est > 0) | (b.p_est > 0) | (b.jobs > 0)]

    shp = paths.cb_tracts() if paths.cb_tracts().exists() else paths.tiger("tract")
    g = gpd.read_file(f"zip://{shp}")
    g = g[g.COUNTYFP.isin(paths.NYC_COUNTIES) & (g.ALAND > 0)].to_crs(2263).sort_values("GEOID")
    g["geometry"] = g.geometry.simplify(60, preserve_topology=True)
    g = g[~g.geometry.is_empty]
    d, view = _svg_paths(g.geometry)
    minx, _, maxx, maxy = g.total_bounds
    k = view[0] / (maxx - minx)  # SVG units per foot

    def svg(x, y):
        return np.round((np.asarray(x) - minx) * k, 1), np.round((maxy - np.asarray(y)) * k, 1)

    tpos = {t: i for i, t in enumerate(g.GEOID)}
    attr = bg_attributes(hh, pp)
    bg_ids = sorted(set(b.bg) & set(attr.index))
    bpos = {gid: i for i, gid in enumerate(bg_ids)}
    b = b[b.tract.isin(tpos)]
    bx, by = svg(b.x, b.y)
    out_blocks = [[tpos[t], bpos.get(gid, -1), round(float(h), 2), round(float(p), 2), int(j), float(x), float(y), int(np.ceil(ds))]
                  for t, gid, h, p, j, x, y, ds in zip(b.tract, b.bg, b.hh_est, b.p_est, b.jobs, bx, by, b.d_sub)]
    sx, sy = svg(sxy[:, 0], sxy[:, 1])
    ixy = _xy(ibx.lon, ibx.lat)
    ix, iy = svg(ixy[:, 0], ixy[:, 1])
    boro = g.dissolve(by=g.COUNTYFP).representative_point()
    lx, ly = svg(boro.x, boro.y)
    return {
        "meta": {"run": run, "built": dt.date.today().isoformat(), "viewBox": view, "ft_per_unit": 1 / k,
                 "boundaries": shp.name, "today": "MTA subway + Staten Island Railway stations (data.ny.gov 39hk-dx4f)",
                 "catchment": "straight-line distance from station point", "block_fields": BLOCK_FIELDS,
                 "bg_fields": list(attr.columns)},
        "tracts": [{"id": t, "b": paths.BOROUGHS[t[2:5]], "d": p} for t, p in zip(g.GEOID, d)],
        "boroughs": [{"name": paths.BOROUGHS[c], "x": float(x), "y": float(y)} for c, x, y in zip(boro.index, lx, ly)],
        "subway": [[float(x), float(y)] for x, y in zip(sx, sy)],
        "presets": {"Interborough Express (MTA plan)": [{"name": n, "x": float(x), "y": float(y)} for n, x, y in zip(ibx.station, ix, iy)]},
        "bgs": [[round(float(v), 1) for v in attr.loc[gid]] for gid in bg_ids],
        "blocks": out_blocks,
    }


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--run", default="baseline")
    ap.add_argument("--out", default=str(OUT))
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    res = build(a.run)
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(res, separators=(",", ":"), allow_nan=False))  # browsers reject NaN in JSON
    print(f"{len(res['blocks']):,} blocks, {len(res['bgs']):,} block groups, {len(res['tracts']):,} tracts, "
          f"{len(res['subway'])} stations today -> {out} ({out.stat().st_size / 1e6:.1f} MB)")


if __name__ == "__main__":
    main()

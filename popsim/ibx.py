"""Interborough Express (IBX) counterfactual: who gains walkable rapid-transit access, and who are they?

    python -m popsim.ibx --run baseline        # -> nexus17/public/popsim/ibx_benefits.json + data/exports/ibx/

Method
  1. Walk catchment = straight-line 1/2 mile (2,640 ft) from a station point. Today = MTA subway + Staten
     Island Railway stations (data.ny.gov 39hk-dx4f). With IBX = today + the 18 IBX stations
     (popsim/reference/ibx_stations.csv, placed from MTA's station list; see scripts/build_ibx_reference.py).
  2. Every 2020 census block is classified by its centroid (LODES crosswalk). Within each block group, the
     share of occupied housing units (2020 PL H1) / persons (P1) in each class is applied to that block
     group's PopSim synthetic households / persons. Synthetic attributes come from their ACS PUMS records.
  3. Classes: newly served (near IBX, no subway within 1/2 mile today), added connection (near IBX and
     already near the subway), unchanged.
  4. Commute trips the line could carry: LODES 2024 primary jobs (JT01) whose home block AND work block are
     both within 1/2 mile of different IBX stations. LODES is not linked to synthetic persons; it is reported
     alongside, not through, the synthetic population.

Straight-line distance overstates walk access a little (no street network); 2020 block shares are applied
to 2020-24 synthetic households. Results are model estimates, not ridership forecasts.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import logging
import zipfile

import geopandas as gpd
import numpy as np
import pandas as pd
from scipy.spatial import cKDTree

from . import paths
from .export_nexus17 import _svg_paths, pums_access

log = logging.getLogger(__name__)
HALF_MILE_FT = 2640
NYC = tuple(paths.STATE + c for c in paths.NYC_COUNTIES)
CORRIDOR = ("047", "081")  # Brooklyn, Queens: the map extent


def _xy(lon, lat) -> np.ndarray:
    g = gpd.GeoSeries(gpd.points_from_xy(lon, lat), crs=4326).to_crs(2263)
    return np.c_[g.x, g.y]


def blocks() -> pd.DataFrame:
    xw = pd.read_csv(paths.lodes("ny_xwalk.csv.gz"), usecols=["tabblk2020", "blklatdd", "blklondd"], dtype={"tabblk2020": str})
    xw = xw[xw.tabblk2020.str[:5].isin(NYC)]
    pl = pd.read_csv(paths.pl("block"), usecols=["GEOID", "P0010001", "H0010002"], dtype={"GEOID": str})
    b = xw.merge(pl, left_on="tabblk2020", right_on="GEOID").rename(columns={"P0010001": "pop", "H0010002": "occ"})
    b["bg"], b["tract"] = b.GEOID.str[:12], b.GEOID.str[:11]
    xy = _xy(b.blklondd, b.blklatdd)
    b["x"], b["y"] = xy[:, 0], xy[:, 1]
    return b.drop(columns=["tabblk2020"])


def classify(b: pd.DataFrame, subway: pd.DataFrame, ibx: pd.DataFrame) -> pd.DataFrame:
    sxy, ixy = _xy(subway["GTFS Longitude"], subway["GTFS Latitude"]), _xy(ibx.lon, ibx.lat)
    d_sub, _ = cKDTree(sxy).query(b[["x", "y"]].to_numpy())
    d_ibx, near = cKDTree(ixy).query(b[["x", "y"]].to_numpy())
    b = b.assign(d_sub=d_sub, d_ibx=d_ibx, ibx_station=ibx.station.to_numpy()[near])
    b["served_today"] = b.d_sub <= HALF_MILE_FT
    b["near_ibx"] = b.d_ibx <= HALF_MILE_FT
    b["newly"] = b.near_ibx & ~b.served_today
    b.loc[~b.near_ibx, "ibx_station"] = None
    return b


def bg_shares(b: pd.DataFrame) -> pd.DataFrame:
    """Per block group: share of occupied units (hh_*) and persons (p_*) in each class."""
    g = b.groupby("bg")
    out = {}
    for k in ("served_today", "near_ibx", "newly"):
        out[f"hh_{k}"] = g.apply(lambda d: (d.occ * d[k]).sum() / d.occ.sum() if d.occ.sum() else 0.0, include_groups=False)
        out[f"p_{k}"] = g.apply(lambda d: (d["pop"] * d[k]).sum() / d["pop"].sum() if d["pop"].sum() else 0.0, include_groups=False)
    return pd.DataFrame(out)


def person_extras(serials: set[str]) -> pd.DataFrame:
    """JWMNP (minutes to work) per PUMS person; cached."""
    cache = paths.interim() / "pums_jwmnp.parquet"
    if cache.exists():
        return pd.read_parquet(cache)
    with zipfile.ZipFile(paths.pums_zip("p")) as zf:
        name = next(n for n in zf.namelist() if n.endswith(".csv"))
        parts = [c[c.SERIALNO.isin(serials)] for c in pd.read_csv(zf.open(name), usecols=["SERIALNO", "SPORDER", "JWMNP"],
                                                                     dtype={"SERIALNO": str}, chunksize=500_000)]
    df = pd.concat(parts, ignore_index=True)
    df.to_parquet(cache, index=False)
    return df


def profile(hh: pd.DataFrame, pp: pd.DataFrame, w_hh: pd.Series, w_p: pd.Series) -> dict:
    """Weighted indicators. w_hh / w_p: expected count of each synthetic household / person in the group."""
    def share(mask, w):
        return float(100 * (w * mask).sum() / w.sum()) if w.sum() else 0.0
    workers = pp.JWTRNS.notna() & (pp.JWTRNS != 11)  # commuters (excludes work-from-home)
    ww = w_p * workers
    return {
        "households": float(w_hh.sum()), "persons": float(w_p.sum()),
        "income_lt50k_pct": share(hh.HINC < 50_000, w_hh),
        "no_vehicle_pct": share(hh.VEH == 0, w_hh),
        "renter_pct": share(hh.TEN.isin([3, 4]), w_hh),
        "limited_english_pct": share(hh.LNGI == 2, w_hh),
        "age65_pct": share(pp.AGEP >= 65, w_p),
        "black_nh_pct": share((pp.HISP == 1) & (pp.RAC1P == 2), w_p),
        "hispanic_pct": share(pp.HISP > 1, w_p),
        "asian_nh_pct": share((pp.HISP == 1) & (pp.RAC1P == 6), w_p),
        "commuters": float(ww.sum()),
        "bus_commute_pct": share(pp.JWTRNS == 2, ww) if ww.sum() else 0.0,
        "car_commute_pct": share(pp.JWTRNS == 1, ww) if ww.sum() else 0.0,
        "commute_min_mean": float((ww * pp.JWMNP.fillna(0)).sum() / ww.sum()) if ww.sum() else 0.0,
        "commute_60plus_pct": share(pp.JWMNP >= 60, ww) if ww.sum() else 0.0,
    }


def commute_flows(b: pd.DataFrame) -> dict:
    near = b.loc[b.near_ibx, ["GEOID", "ibx_station", "served_today"]].set_index("GEOID")
    od = pd.read_csv(paths.lodes("ny_od_main_JT01_2024.csv.gz"), usecols=["w_geocode", "h_geocode", "S000"],
                     dtype={"w_geocode": str, "h_geocode": str})
    od = od[od.h_geocode.isin(near.index) & od.w_geocode.isin(near.index)]
    od = od.assign(h=near.ibx_station.reindex(od.h_geocode).to_numpy(), w=near.ibx_station.reindex(od.w_geocode).to_numpy(),
                   hb=od.h_geocode.str[2:5], wb=od.w_geocode.str[2:5],
                   h_new=~near.served_today.reindex(od.h_geocode).to_numpy())
    od = od[od.h != od.w]
    boro = {"047": "Brooklyn", "081": "Queens"}
    pairs = od.groupby(["hb", "wb"]).S000.sum()
    top = od.groupby(["h", "w"]).S000.sum().sort_values(ascending=False).head(10)
    return {
        "workers": int(od.S000.sum()),
        "workers_home_newly_served": int(od.loc[od.h_new, "S000"].sum()),
        "cross_borough": int(od.loc[od.hb != od.wb, "S000"].sum()),
        "by_borough_pair": [{"home": boro.get(h, h), "work": boro.get(w, w), "workers": int(v)} for (h, w), v in pairs.items()],
        "top_station_pairs": [{"home": h, "work": w, "workers": int(v)} for (h, w), v in top.items()],
    }


def jobs_near(b: pd.DataFrame) -> int:
    wac = pd.read_csv(paths.lodes("ny_wac_S000_JT00_2024.csv.gz"), usecols=["w_geocode", "C000"], dtype={"w_geocode": str})
    return int(wac[wac.w_geocode.isin(set(b.loc[b.near_ibx, "GEOID"]))].C000.sum())


def synthetic(run: str) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Synthetic households (+ LNGI) and their persons (+ JWMNP) for a run; group-quarters units excluded."""
    rdir = paths.runs() / run
    hh = pd.read_parquet(rdir / "households.parquet", columns=["hh_id", "bg", "county", "is_gq", "SERIALNO", "HINC", "VEH", "TEN"])
    hh = hh[~hh.is_gq]
    pp = pd.read_parquet(rdir / "persons.parquet", columns=["hh_id", "bg", "SPORDER", "AGEP", "HISP", "RAC1P", "JWTRNS"])
    pp = pp.merge(hh[["hh_id", "SERIALNO"]], on="hh_id")  # household persons only
    acc = pums_access(set(hh.SERIALNO.unique())).set_index("SERIALNO")
    hh = hh.join(acc[["LNGI"]], on="SERIALNO")
    pp = pp.merge(person_extras(set(hh.SERIALNO.unique())), on=["SERIALNO", "SPORDER"], how="left")
    return hh, pp


def block_estimates(b: pd.DataFrame, hh: pd.DataFrame, pp: pd.DataFrame) -> pd.DataFrame:
    """Add LODES jobs and each block's share of its block group's synthetic households (hh_est) / persons (p_est)."""
    wac = pd.read_csv(paths.lodes("ny_wac_S000_JT00_2024.csv.gz"), usecols=["w_geocode", "C000"], dtype={"w_geocode": str})
    b = b.join(wac.set_index("w_geocode").C000.rename("jobs"), on="GEOID").fillna({"jobs": 0})
    hh_bg, p_bg = hh.groupby("bg").size(), pp.groupby("bg").size()
    for col, tot, base in (("hh_est", hh_bg, "occ"), ("p_est", p_bg, "pop")):
        bt = b.groupby("bg")[base].transform("sum")
        b[col] = np.where(bt > 0, b.bg.map(tot).fillna(0) * b[base] / bt.where(bt > 0, 1), 0.0)
    return b


def bg_attributes(hh: pd.DataFrame, pp: pd.DataFrame) -> pd.DataFrame:
    """Synthetic attribute counts per block group: the browser weights these by a block's share of its block group."""
    commuter = pp.JWTRNS.notna() & (pp.JWTRNS != 11)
    return pd.DataFrame({
        "hh": hh.groupby("bg").size(),
        "lt50k": (hh.HINC < 50_000).groupby(hh.bg).sum(),
        "noveh": (hh.VEH == 0).groupby(hh.bg).sum(),
        "renter": hh.TEN.isin([3, 4]).groupby(hh.bg).sum(),
        "lep": (hh.LNGI == 2).groupby(hh.bg).sum(),
        "p": pp.groupby("bg").size(),
        "age65": (pp.AGEP >= 65).groupby(pp.bg).sum(),
        "black": ((pp.HISP == 1) & (pp.RAC1P == 2)).groupby(pp.bg).sum(),
        "hisp": (pp.HISP > 1).groupby(pp.bg).sum(),
        "asian": ((pp.HISP == 1) & (pp.RAC1P == 6)).groupby(pp.bg).sum(),
        "comm": commuter.groupby(pp.bg).sum(),
        "bus": (commuter & (pp.JWTRNS == 2)).groupby(pp.bg).sum(),
        "car": (commuter & (pp.JWTRNS == 1)).groupby(pp.bg).sum(),
        "cmin": (pp.JWMNP.where(commuter, 0).fillna(0)).groupby(pp.bg).sum(),
        "c60": (commuter & (pp.JWMNP >= 60)).groupby(pp.bg).sum(),
    }).fillna(0)


def build(run: str) -> dict:
    ibx = pd.read_csv(paths.REFERENCE / "ibx_stations.csv").fillna({"connections": ""})
    subway = pd.read_csv(paths.subway_stations())
    b = classify(blocks(), subway, ibx)
    sh = bg_shares(b)

    hh, pp = synthetic(run)

    def w(frame, col):
        return frame.bg.map(sh[col]).fillna(0.0)

    corridor_hh, corridor_p = hh.county.isin(CORRIDOR).astype(float), pp.bg.str[2:5].isin(CORRIDOR).astype(float)
    groups = {
        "newly_served": profile(hh, pp, w(hh, "hh_newly"), w(pp, "p_newly")),
        "near_ibx": profile(hh, pp, w(hh, "hh_near_ibx"), w(pp, "p_near_ibx")),
        "brooklyn_queens": profile(hh, pp, corridor_hh, corridor_p),
        "nyc": profile(hh, pp, pd.Series(1.0, index=hh.index), pd.Series(1.0, index=pp.index)),
    }

    # ---------------- browser model: corridor blocks + block-group attribute totals --------------------
    # The site recomputes everything for any walk radius / station set, so ship the ingredients:
    #   block: tract, bg, est. synthetic households & persons, jobs, distance to nearest subway, IBX stations <= 1 mi
    #   bg:    synthetic attribute totals (counts), so a block contributes (block share of bg) x (bg totals)
    b = block_estimates(b, hh, pp)
    cb = b[b.GEOID.str[2:5].isin(CORRIDOR) & ((b.hh_est > 0) | (b.p_est > 0) | (b.jobs > 0))].copy()
    bg_attr = bg_attributes(hh[hh.county.isin(CORRIDOR)], pp[pp.bg.str[2:5].isin(CORRIDOR)])
    bg_ids = sorted(set(cb.bg) & set(bg_attr.index))
    bg_pos = {g: i for i, g in enumerate(bg_ids)}
    # blocks in block groups without synthetic households (parks, industrial) keep their jobs; bg index -1
    ixy, bxy = _xy(ibx.lon, ibx.lat), cb[["x", "y"]].to_numpy()
    pairs = cKDTree(bxy).query_ball_tree(cKDTree(ixy), r=5280)  # IBX stations within 1 mile of each block
    # distances rounded UP to whole feet so "<= radius" matches the exact Python classification
    ib = [sorted(([j, int(np.ceil(np.hypot(*(bxy[i] - ixy[j]))))] for j in js), key=lambda t: t[1]) for i, js in enumerate(pairs)]

    # geometry: Brooklyn + Queens tracts, IBX line and stations in one SVG frame
    shp = paths.cb_tracts() if paths.cb_tracts().exists() else paths.tiger("tract")
    g = gpd.read_file(f"zip://{shp}")
    g = g[g.COUNTYFP.isin(CORRIDOR) & (g.ALAND > 0)].to_crs(2263).sort_values("GEOID")
    g["geometry"] = g.geometry.simplify(50, preserve_topology=True)
    d, view = _svg_paths(g.geometry)
    minx, _, maxx, maxy = g.total_bounds
    k = view[0] / (maxx - minx)

    def to_svg(x, y):
        return round((x - minx) * k, 1), round((maxy - y) * k, 1)

    line = gpd.read_file(paths.REFERENCE / "ibx_alignment.geojson").to_crs(2263).geometry.iloc[0]
    line_d = "".join("M" + "L".join(f"{a} {c}" for a, c in (to_svg(x, y) for x, y in part.coords))
                     for part in getattr(line, "geoms", [line]))
    tract_ids = list(g.GEOID)
    tpos = {t: i for i, t in enumerate(tract_ids)}
    keep = cb.tract.isin(tpos).to_numpy()
    blocks_out = [[tpos[t], bg_pos.get(gid, -1), round(float(h), 2), round(float(pe), 2), int(j), int(np.ceil(ds)), ibs]
                  for t, gid, h, pe, j, ds, ibs, kp in zip(cb.tract, cb.bg, cb.hh_est, cb.p_est, cb.jobs, cb.d_sub, ib, keep) if kp]
    today = dt.date.today().isoformat()
    return {
        "meta": {"run": run, "built": today, "catchment": "straight-line distance from station point",
                 "today": "MTA subway + Staten Island Railway stations (data.ny.gov 39hk-dx4f)",
                 "ibx": "18 stations, MTA ibx.mta.info/map; placed on the right-of-way at each named street (OSM)",
                 "viewBox": view, "boundaries": shp.name,
                 "mta": {"daily_riders": "160,000+ projected weekday riders", "end_to_end": "about 32 minutes",
                         "source": "https://ibx.mta.info/about"},
                 "block_fields": ["tract", "bg", "households", "persons", "jobs", "ft_to_subway", "ibx_[station, ft]_within_1mi"],
                 "bg_fields": list(bg_attr.columns)},
        "groups": groups,                      # fixed 1/2-mile, all-stations results (also in data/exports/ibx)
        "commutes": commute_flows(b),          # LODES, fixed 1/2 mile, all stations
        "jobs_near_ibx": jobs_near(b),
        "stations": [{"order": int(r.order), "name": r.station, "borough": r.borough, "connections": r.connections,
                      "x": to_svg(x, y)[0], "y": to_svg(x, y)[1]}
                     for r, (x, y) in zip(ibx.itertuples(), ixy)],
        "line": line_d,
        "tracts": [{"id": t, "b": paths.BOROUGHS[t[2:5]], "d": p} for t, p in zip(tract_ids, d)],
        "bgs": [[round(float(v), 1) for v in bg_attr.loc[gid]] for gid in bg_ids],
        "blocks": blocks_out,
    }


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--run", default="baseline")
    ap.add_argument("--out", default=str(paths.REPO / "nexus17" / "public" / "popsim" / "ibx_benefits.json"))
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    res = build(a.run)
    from pathlib import Path
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(res, separators=(",", ":"), allow_nan=False))  # browsers reject NaN in JSON
    g = res["groups"]
    summary = {"newly_households": round(g["newly_served"]["households"]), "newly_persons": round(g["newly_served"]["persons"]),
               "near_households": round(g["near_ibx"]["households"]), "jobs_near": res["jobs_near_ibx"],
               "stations": len(res["stations"]), "catchment": "1/2 mile", "built": res["meta"]["built"]}
    out.with_name("ibx_summary.json").write_text(json.dumps(summary))
    exp = paths.data_dir() / "exports" / "ibx"
    exp.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(res["groups"]).T.round(2).to_csv(exp / "profiles.csv")
    pd.DataFrame(res["stations"]).drop(columns=["x", "y"]).to_csv(exp / "stations.csv", index=False)
    print(f"{len(res['blocks']):,} corridor blocks, {len(res['bgs']):,} block groups, {len(res['tracts']):,} tracts")
    print(pd.DataFrame(res["groups"]).round(1).to_string())
    print(json.dumps({k: v for k, v in res["commutes"].items() if k != "top_station_pairs"}, indent=1))
    print("jobs within 1/2 mile of IBX stations:", f"{res['jobs_near_ibx']:,}")
    print(f"-> {out}  ({out.stat().st_size / 1e3:.0f} KB)")


if __name__ == "__main__":
    main()

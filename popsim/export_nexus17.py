"""Export PopSim synthetic households in the two Nexus17 import contracts.

    python -m popsim.export_nexus17 --run baseline                       # -> data/exports/nexus17/baseline/
    python -m popsim.export_nexus17 --run baseline --borough Bronx --directory-n 5000 --snap-n 500

Writes
  directory_population.json  Directory view ("Test a population"): [{"id", "access": {channel: answer}}]
  snap_cases.csv             SNAP view (SDG 2) case intake, same columns as nexus17/public/fixture.csv
  sample_attributes.csv      the sampled households' PopSim/PUMS attributes, keyed by the same id
  profile_summary.csv        access profile counts over the FULL synthetic population (not the sample), by borough
  README.md                  provenance, rules, sample design
  access_map.json            (also copied to nexus17/public/popsim/) every synthetic household's access profile
                             counted by 2020 census tract + SVG tract outlines, for the counterfactual map

Evidence rules (RULES = "access_v2"; v2 adds the English fact). Nexus17 treats an omitted/blank value as Unknown and False/Blocked
as a modelled barrier, so a route is only set where ACS PUMS speaks to it directly:

  Directory channel   Available                                  Blocked                                         else
  Online              home internet (ACCESSINET 1/2) AND          no home internet (ACCESSINET 3) AND no          Unknown
                      a smartphone, laptop/desktop or other       smartphone, no laptop/desktop, no other
                      computer                                    computer
  Phone               telephone service (TEL 1)                   no telephone service (TEL 2)                    Unknown
  In person           --                                          every member 15+ has an independent-living      Unknown
                                                                  difficulty (DOUT 1)
  Mail, Documents ready  never set: PUMS has no evidence
  English             not a limited-English household (LNGI 1)   limited-English household: no member 14+       Unknown
                                                                  speaks English only or very well (LNGI 2)

English is a household fact, not a route. Nexus17 uses it only when the analyst turns on the English-language
barrier: a route whose city record states no language support then also needs English (policyGraph.evaluate).

  SNAP field   true                                    false                               else
  mobile       smartphone (SMARTPHONE 1) AND home      no smartphone (SMARTPHONE 2)        blank
               internet (ACCESSINET 1/2)
  center       --                                      every member 15+ has DOUT 1         blank
  all others   blank (application, interview, proof, fax, cbo, mail, minutes, decision: not in PUMS)

ACS suppressed values (code 8) stay Unknown. GQ persons are excluded (no household access items).
The sample is a simple random sample of synthetic households, so it is self-weighting: each sampled
household stands for (cohort size / n) households; README.md states the factor.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import logging
import zipfile

import numpy as np
import pandas as pd

from . import paths

log = logging.getLogger(__name__)

RULES = "access_v2"
DIRECTORY_CHANNELS = ("Online", "Mail", "In person", "Phone", "Documents ready", "English")
# exact column order of nexus17/public/fixture.csv (the API rejects unknown columns)
SNAP_COLUMNS = ["id", "source", "borough", "age_band", "application", "interview", "docs_required", "proof_ready",
                "mobile", "fax", "center", "cbo", "mail", "available_minutes", "visit_minutes", "decision_received"]
H_EXTRA = ["SERIALNO", "ACCESSINET", "SMARTPHONE", "LAPTOP", "COMPOTHX", "TEL", "FS", "LNGI", "HHL"]
P_EXTRA = ["SERIALNO", "SPORDER", "AGEP", "RELSHIPP", "DOUT", "POVPIP"]
COHORTS = {
    "all": "all synthetic households",
    "snap": "households that received SNAP in the past 12 months (FS 1)",
    "income200": "householder income-to-poverty ratio <= 200% (POVPIP; a screening proxy, not an eligibility determination)",
    "snap_or_income200": "SNAP recipients or householder income-to-poverty ratio <= 200%",
}


def age_band(age: pd.Series) -> pd.Series:
    return pd.cut(age, [0, 25, 45, 65, 200], right=False, labels=["Under 25", "25–44", "45–64", "65+"]).astype(str)


# --------------------------------------------------------------------------- evidence

def pums_access(serials: set[str]) -> pd.DataFrame:
    """One row per PUMS household (SERIALNO) with the raw evidence fields + person-derived flags. Cached."""
    cache = paths.interim() / "pums_access.parquet"
    if cache.exists():
        df = pd.read_parquet(cache)
        if serials <= set(df.SERIALNO):
            return df

    def read(kind, cols):
        with zipfile.ZipFile(paths.pums_zip(kind)) as zf:
            name = next(n for n in zf.namelist() if n.endswith(".csv"))
            parts = [c[c.SERIALNO.isin(serials)] for c in
                     pd.read_csv(zf.open(name), usecols=cols, dtype={"SERIALNO": str}, chunksize=500_000)]
        return pd.concat(parts, ignore_index=True)

    h = read("h", H_EXTRA)
    p = read("p", P_EXTRA)
    adults = p[p.AGEP >= 15]
    per = pd.DataFrame({
        "all_adults_dout": adults.groupby("SERIALNO").DOUT.apply(lambda s: bool(len(s)) and bool((s == 1).all())),
        "householder_age": p[p.RELSHIPP == 20].groupby("SERIALNO").AGEP.first(),
        "householder_povpip": p[p.RELSHIPP == 20].groupby("SERIALNO").POVPIP.first(),
    })
    df = h.join(per, on="SERIALNO")
    df["all_adults_dout"] = df.all_adults_dout.fillna(False).astype(bool)
    df.to_parquet(cache, index=False)
    return df


def directory_access(e: pd.DataFrame) -> pd.DataFrame:
    """Directory-view answers per PUMS household. Columns = channels; values Available/Blocked/Unknown."""
    internet = e.ACCESSINET.isin([1, 2])
    device = (e.SMARTPHONE == 1) | (e.LAPTOP == 1) | (e.COMPOTHX == 1)
    no_device = (e.SMARTPHONE == 2) & (e.LAPTOP == 2) & (e.COMPOTHX == 2)
    out = pd.DataFrame(index=e.index)
    out["Online"] = np.select([internet & device, (e.ACCESSINET == 3) & no_device], ["Available", "Blocked"], "Unknown")
    out["Phone"] = np.select([e.TEL == 1, e.TEL == 2], ["Available", "Blocked"], "Unknown")
    out["In person"] = np.where(e.all_adults_dout, "Blocked", "Unknown")
    out["Mail"] = "Unknown"
    out["Documents ready"] = "Unknown"
    out["English"] = np.select([e.LNGI == 1, e.LNGI == 2], ["Available", "Blocked"], "Unknown")
    return out


def snap_fields(e: pd.DataFrame) -> pd.DataFrame:
    """SNAP-view flags per PUMS household: True / False / None (blank)."""
    out = pd.DataFrame(index=e.index)
    mobile = np.select([(e.SMARTPHONE == 1) & e.ACCESSINET.isin([1, 2]), e.SMARTPHONE == 2], ["true", "false"], "")
    out["mobile"] = mobile
    out["center"] = np.where(e.all_adults_dout, "false", "")
    return out


def cohort_mask(e: pd.DataFrame, cohort: str) -> pd.Series:
    snap, low = e.FS == 1, e.householder_povpip <= 200
    return {"all": pd.Series(True, index=e.index), "snap": snap, "income200": low,
            "snap_or_income200": snap | low}[cohort]


# --------------------------------------------------------------------------- export

def export(run: str, out_dir, directory_n: int, snap_n: int, snap_cohort: str, borough: str | None, seed: int,
           map_out=None) -> dict:
    rdir = paths.runs() / run
    hh = pd.read_parquet(rdir / "households.parquet",
                         columns=["hh_id", "bg", "tract", "county", "puma", "unit_idx", "SERIALNO", "is_gq",
                                  "NP", "TEN", "HINC", "VEH"])
    hh = hh[~hh.is_gq]
    boro_of = {k: v for k, v in paths.BOROUGHS.items()}
    hh["borough"] = hh.county.map(boro_of)
    if borough:
        hh = hh[hh.borough == borough]
        if hh.empty:
            raise SystemExit(f"no households for borough {borough!r}; use one of {sorted(boro_of.values())}")

    ev = pums_access(set(hh.SERIALNO.unique())).set_index("SERIALNO")
    acc = directory_access(ev)
    snapf = snap_fields(ev)
    today = dt.date.today().isoformat()
    source = f"PopSim synthetic household · run {run} · ACS 2020–24 PUMS · rules {RULES} · exported {today}"

    rng = np.random.default_rng(seed)
    out_dir.mkdir(parents=True, exist_ok=True)

    # ---- full-population profile summary (every synthetic household, not just the sample)
    full = hh[["borough", "SERIALNO"]].join(acc, on="SERIALNO").join(ev[["FS", "LNGI"]], on="SERIALNO")
    full = full.join(cohort_mask(ev, snap_cohort).rename("in_snap_cohort"), on="SERIALNO")
    rows = []
    for ch in ("Online", "Phone", "In person"):
        t = full.groupby(["borough", ch]).size().rename("households").reset_index().rename(columns={ch: "answer"})
        t.insert(1, "item", ch)
        rows.append(t)
    for item, mask in (("SNAP received (FS 1)", full.FS == 1), ("Limited-English household (LNGI 2)", full.LNGI == 2),
                       (f"SNAP cohort: {snap_cohort}", full.in_snap_cohort)):
        t = mask.groupby(full.borough).sum().rename("households").reset_index()
        t.insert(1, "item", item)
        t.insert(2, "answer", "Yes")
        rows.append(t)
    prof = pd.concat(rows, ignore_index=True)
    tot = full.groupby("borough").size()
    prof["share_pct"] = (100 * prof.households / prof.borough.map(tot)).round(2)
    prof.to_csv(out_dir / "profile_summary.csv", index=False)

    # ---- Directory population (simple random sample of synthetic households)
    n_dir = min(directory_n, len(hh))
    dsamp = hh.iloc[np.sort(rng.choice(len(hh), n_dir, replace=False))]
    dsamp = dsamp.assign(id="PS-" + run + "-" + dsamp.hh_id.astype(str))
    a = acc.loc[dsamp.SERIALNO].reset_index(drop=True)
    pop = [{"id": i, "access": {ch: v for ch, v in row.items() if v != "Unknown"}}
           for i, row in zip(dsamp.id, a.to_dict(orient="records"))]
    (out_dir / "directory_population.json").write_text(json.dumps(pop, ensure_ascii=False))

    # ---- SNAP cases (simple random sample within the cohort)
    in_cohort = cohort_mask(ev, snap_cohort).reindex(hh.SERIALNO).to_numpy()
    pool = hh[in_cohort]
    n_snap = min(snap_n, len(pool))
    ssamp = pool.iloc[np.sort(rng.choice(len(pool), n_snap, replace=False))]
    ssamp = ssamp.assign(id="PS-" + run + "-" + ssamp.hh_id.astype(str))
    f = snapf.loc[ssamp.SERIALNO].reset_index(drop=True)
    cases = pd.DataFrame({c: "" for c in SNAP_COLUMNS}, index=range(n_snap))
    cases["id"] = ssamp.id.to_numpy()
    cases["source"] = source
    cases["borough"] = ssamp.borough.to_numpy()
    cases["age_band"] = age_band(ev.householder_age.reindex(ssamp.SERIALNO)).to_numpy()
    cases["mobile"], cases["center"] = f.mobile.to_numpy(), f.center.to_numpy()
    cases[SNAP_COLUMNS].to_csv(out_dir / "snap_cases.csv", index=False, quoting=csv.QUOTE_MINIMAL)

    # ---- attributes of every sampled household (join key = id)
    both = pd.concat([dsamp.assign(sample="directory"), ssamp.assign(sample="snap")], ignore_index=True)
    attrs = both[["id", "sample", "bg", "tract", "puma", "borough", "SERIALNO", "NP", "TEN", "HINC", "VEH"]]
    attrs = attrs.join(ev[["ACCESSINET", "SMARTPHONE", "LAPTOP", "COMPOTHX", "TEL", "FS", "LNGI", "HHL",
                           "householder_age", "householder_povpip", "all_adults_dout"]], on="SERIALNO")
    attrs.to_csv(out_dir / "sample_attributes.csv", index=False)

    amap = access_map(run, hh, acc, source)
    (out_dir / "access_map.json").write_text(json.dumps(amap, ensure_ascii=False, separators=(",", ":"), allow_nan=False))
    if map_out:
        map_out.parent.mkdir(parents=True, exist_ok=True)
        map_out.write_text((out_dir / "access_map.json").read_text())
        for name in ("directory_population.json", "snap_cases.csv"):  # one-click "Use PopSim ..." buttons in Nexus17
            (map_out.parent / name).write_text((out_dir / name).read_text(encoding="utf-8"), encoding="utf-8")

    info = dict(run=run, rules=RULES, exported=today, borough=borough or "All NYC", seed=seed,
                households=len(hh), directory_n=n_dir, directory_scale=round(len(hh) / max(n_dir, 1), 2),
                snap_cohort=snap_cohort, snap_cohort_households=len(pool), snap_n=n_snap,
                snap_scale=round(len(pool) / max(n_snap, 1), 2))
    (out_dir / "export.json").write_text(json.dumps(info, indent=1))
    (out_dir / "README.md").write_text(_readme(info, source))
    return info


MAP_CHANNELS = ("Online", "Phone", "In person")  # the only routes access_v2 ever sets
MAP_FACTS = ("English",)  # household facts carried in each profile


def _svg_paths(geoms, width=1000.0):
    """Project NYC polygons to an SVG viewBox. Input in EPSG:2263 (NY Long Island, feet); y flipped."""
    minx, miny, maxx, maxy = geoms.total_bounds
    k = width / (maxx - minx)
    height = round((maxy - miny) * k, 1)

    def ring(coords):
        pts = [f"{(x - minx) * k:.1f} {(maxy - y) * k:.1f}" for x, y in coords]
        return "M" + "L".join(pts) + "Z"

    out = []
    for g in geoms:
        polys = [g] if g.geom_type == "Polygon" else list(g.geoms)
        out.append("".join(ring(p.exterior.coords) + "".join(ring(r.coords) for r in p.interiors) for p in polys))
    return out, [width, height]


def access_map(run: str, hh: pd.DataFrame, acc: pd.DataFrame, source: str) -> dict:
    """Household counts per (tract, access profile) for the whole synthetic population + tract outlines."""
    import geopandas as gpd

    keys_of = MAP_CHANNELS + MAP_FACTS
    prof = acc[list(keys_of)].apply(tuple, axis=1).rename("profile")
    keys = sorted(set(prof))
    pid = {k: i for i, k in enumerate(keys)}
    counts = (hh[["tract", "SERIALNO"]].join(prof.map(pid).rename("p"), on="SERIALNO")
              .groupby(["tract", "p"]).size().unstack(fill_value=0).reindex(columns=range(len(keys)), fill_value=0))

    shp = paths.cb_tracts() if paths.cb_tracts().exists() else paths.tiger("tract")
    g = gpd.read_file(f"zip://{shp}")
    g = g[g.COUNTYFP.isin(paths.NYC_COUNTIES) & (g.ALAND > 0)].to_crs(2263)
    g["geometry"] = g.geometry.simplify(60, preserve_topology=True)
    g = g[~g.geometry.is_empty].sort_values("GEOID")
    d, view = _svg_paths(g.geometry)
    tracts = []
    for geoid, path in zip(g.GEOID, d):
        n = counts.loc[geoid].tolist() if geoid in counts.index else [0] * len(keys)
        tracts.append({"id": geoid, "b": paths.BOROUGHS[geoid[2:5]], "n": [int(x) for x in n], "d": path})
    missing = set(counts.index) - set(g.GEOID)
    if missing:
        log.warning("%d tracts with households have no outline (%d households)", len(missing),
                    int(counts.loc[sorted(missing)].to_numpy().sum()))
    return {
        "meta": {"run": run, "rules": RULES, "source": source, "geography": "2020 census tracts",
                 "boundaries": shp.name, "households": int(counts.to_numpy().sum()), "viewBox": view},
        "channels": list(MAP_CHANNELS),
        "facts": list(MAP_FACTS),
        "profiles": [{ch: v for ch, v in zip(keys_of, k) if v != "Unknown"} for k in keys],
        "tracts": tracts,
    }


def _readme(i: dict, source: str) -> str:
    return f"""# PopSim → Nexus17 export

- Run `{i['run']}` · {i['borough']} · rules `{i['rules']}` · exported {i['exported']} · seed {i['seed']}
- Synthetic households in scope: {i['households']:,}
- Case `source` field: "{source}"

## Files
| file | load in Nexus17 | sample |
|---|---|---|
| `directory_population.json` | Directory → choose a program → **Import population JSON** | {i['directory_n']:,} households, simple random sample; each stands for {i['directory_scale']:,} households |
| `snap_cases.csv` | `?view=snap` → **Import CSV / JSON** | {i['snap_n']:,} households from cohort `{i['snap_cohort']}` ({i['snap_cohort_households']:,} households: {COHORTS[i['snap_cohort']]}); each stands for {i['snap_scale']:,} |
| `sample_attributes.csv` | — (analyst reference, join on `id`) | both samples |
| `profile_summary.csv` | — | the full synthetic population, by borough |

## What the values mean
Only routes that ACS PUMS speaks to are set; everything else is omitted (Directory) or blank (SNAP), which
Nexus17 reads as **Unknown**. See the rule table in `popsim/export_nexus17.py`. In short: Online and Phone
come from household internet/device and telephone items; In person / center are Blocked only when every
member 15+ reports an independent-living difficulty; Mail, documents, interview, fax, CBO, time budgets
and decision receipt are never inferred. English is Blocked for limited-English households (ACS LNGI 2); Nexus17
uses it only when the English-language barrier is switched on.

These are synthetic households: copies of real ACS respondents placed in block groups by IPU. Counts are
model results with ACS sampling error, not administrative records. Income-based cohorts are screening
proxies, not eligibility determinations (HRA determines eligibility).
"""


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--run", default="baseline")
    ap.add_argument("--out", help="output dir (default: $POPSIM_DATA_DIR/exports/nexus17/<run>[_<borough>])")
    ap.add_argument("--directory-n", type=int, default=2000, help="Directory sample size (evaluated in the browser)")
    ap.add_argument("--snap-n", type=int, default=300, help="SNAP case sample size")
    ap.add_argument("--snap-cohort", choices=list(COHORTS), default="snap_or_income200")
    ap.add_argument("--borough", choices=list(paths.BOROUGHS.values()))
    ap.add_argument("--seed", type=int, default=17)
    ap.add_argument("--map-out", default=str(paths.REPO / "nexus17" / "public" / "popsim" / "access_map.json"),
                    help="where to publish the counterfactual map data for Nexus17 ('' to skip)")
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    from pathlib import Path
    suffix = "_" + a.borough.lower().replace(" ", "_") if a.borough else ""
    out = Path(a.out) if a.out else paths.data_dir() / "exports" / "nexus17" / f"{a.run}{suffix}"
    map_out = Path(a.map_out) if a.map_out and not a.borough else None  # the map is always citywide
    info = export(a.run, out, a.directory_n, a.snap_n, a.snap_cohort, a.borough, a.seed, map_out)
    print(json.dumps(info, indent=1))
    print(f"-> {out}")


if __name__ == "__main__":
    main()

"""SNAP (SDG 2) gap: synthetic households income-screened for SNAP but not receiving it, and their access barriers.

    python -m popsim.snap --run baseline        # -> nexus17/public/popsim/snap_gap.json (+ snap_summary.json)

Per 2020 tract, counts of synthetic households by
  income screen   householder income-to-poverty ratio (PUMS POVPIP): <=130%, 130-150%, 150-200%
                  (New York's SNAP gross-income test is 130%, 150% or 200% of poverty depending on the household;
                   ACS poverty thresholds approximate the federal guidelines; this is a screen, not eligibility)
  SNAP receipt    PUMS FS (received SNAP in the past 12 months)
  barriers        bit 0 online blocked (no home internet and no smartphone/computer; export_nexus17 rule access_v1)
                  bit 1 limited-English household (LNGI 2)
                  bit 2 in-person blocked (every member 15+ has an independent-living difficulty)
The site combines cells for any screen and any set of removed barriers. SNAP receipt is not an IPU control, so
the export also carries a validation of synthetic SNAP households against ACS B22010 (tract and borough).
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
from pathlib import Path

import numpy as np
import pandas as pd

from . import paths
from .export_nexus17 import directory_access, pums_access

SCREENS = (130, 150, 200)


def validation(hh: pd.DataFrame) -> dict:
    acs = pd.read_csv(paths.acs_table("B22010"), dtype={"GEO_ID": str})
    acs = acs[acs.GEO_ID.str.startswith("1400000")].assign(tract=lambda d: d.GEO_ID.str[9:]).set_index("tract")
    syn = hh.groupby("tract").agg(hh=("snap", "size"), snap=("snap", "sum"))
    j = syn.join(acs[["B22010_E001", "B22010_E002", "B22010_M002"]], how="inner")
    boro = j.groupby(j.index.str[2:5]).sum()
    return {
        "source": "ACS 2020-24 B22010 (households receiving SNAP in the past 12 months)",
        "synthetic": int(j.snap.sum()), "acs": int(j.B22010_E002.sum()),
        "tracts_within_moe_pct": round(float(100 * ((j.snap - j.B22010_E002).abs() <= j.B22010_M002).mean()), 1),
        "tract_share_correlation": round(float(np.corrcoef(j.snap / j.hh.clip(lower=1),
                                                           j.B22010_E002 / j.B22010_E001.clip(lower=1))[0, 1]), 3),
        "boroughs": [{"borough": paths.BOROUGHS[c], "synthetic": int(r.snap), "acs": int(r.B22010_E002),
                      "synthetic_pct": round(float(100 * r.snap / r.hh), 1),
                      "acs_pct": round(float(100 * r.B22010_E002 / r.B22010_E001), 1)} for c, r in boro.iterrows()],
    }


def build(run: str) -> dict:
    hh = pd.read_parquet(paths.runs() / run / "households.parquet", columns=["tract", "county", "is_gq", "SERIALNO"])
    hh = hh[~hh.is_gq]
    ev = pums_access(set(hh.SERIALNO.unique())).set_index("SERIALNO")
    online_blocked = directory_access(ev).Online == "Blocked"
    unit = pd.DataFrame({
        "snap": ev.FS == 1,
        "band": pd.cut(ev.householder_povpip, [-1, 130, 150, 200], labels=False),  # 0,1,2 or NaN (above 200% / unknown)
        "bits": online_blocked.astype(int) + 2 * (ev.LNGI == 2) + 4 * ev.all_adults_dout.astype(int),
    })
    hh = hh.join(unit, on="SERIALNO")
    low = hh[hh.band.notna()]
    cell = (low.band.astype(int) * 16 + low.snap.astype(int) * 8 + low.bits.astype(int))  # [band][snap][bits]
    counts = pd.crosstab(low.tract, cell).reindex(columns=range(48), fill_value=0)
    tot = hh.groupby("tract").agg(hh=("snap", "size"), snap=("snap", "sum"))
    tracts = {t: {"hh": int(r.hh), "snap": int(r.snap),
                  "c": counts.loc[t].astype(int).tolist() if t in counts.index else [0] * 48}
              for t, r in tot.iterrows()}
    return {
        "meta": {"run": run, "built": dt.date.today().isoformat(), "screens": list(SCREENS),
                 "cell_index": "band*16 + snap*8 + barrier_bits; band 0 <=130%, 1 130-150%, 2 150-200% of poverty",
                 "barriers": ["Online (no internet and no device)", "Limited English", "In person (independent-living difficulty)"],
                 "rules": "access_v1", "households": int(tot.hh.sum())},
        "validation": validation(hh),
        "tracts": tracts,
    }


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--run", default="baseline")
    ap.add_argument("--out", default=str(paths.REPO / "nexus17" / "public" / "popsim" / "snap_gap.json"))
    a = ap.parse_args(argv)
    res = build(a.run)
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(res, separators=(",", ":"), allow_nan=False))
    c = np.array([t["c"] for t in res["tracts"].values()]).sum(0).reshape(3, 2, 8)
    gap = {s: int(c[: i + 1, 0].sum()) for i, s in enumerate(SCREENS)}
    summary = {"snap_households": res["validation"]["synthetic"], "acs_snap_households": res["validation"]["acs"],
               "gap": gap, "gap_with_barrier_130": int(c[:1, 0, 1:].sum()), "built": res["meta"]["built"]}
    out.with_name("snap_summary.json").write_text(json.dumps(summary))
    print(json.dumps(summary, indent=1))
    print(json.dumps({k: v for k, v in res["validation"].items() if k != "boroughs"}, indent=1))
    print(f"-> {out} ({out.stat().st_size / 1e3:.0f} KB)")


if __name__ == "__main__":
    main()

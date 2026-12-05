"""Fare-free buses: backtest our method on MTA's 2023-24 pilot, then project citywide vs IBO.

    python -m popsim.farefree --run baseline     # -> nexus17/public/popsim/farefree.json

Observed (the "actual"): MTA Fare-Free Bus Pilot 1-Year Evaluation (June 2025), school months Sep-May,
weekday average ridership pre-pilot (Sep 2022-May 2023) vs pilot (Sep 2023-May 2024), measured with
passenger counters; systemwide weekday growth +6%, so each route's net effect = (1 + route) / 1.06 - 1.

Our method: ridership change = beta x (fare saved per boarding) [x bus dependence].
  fare saved per boarding: the route's pre-pilot fare mix (MTA open data kv7t-n8in, Sep 2022-May 2023) priced at
    the pilot-period fare: full fare $2.90; seniors/disability and Fair Fares $1.45; students, unlimited passes and
    "other" $0 at the margin.
  bus dependence: share of households with no vehicle in the route's 1/4-mile catchment (PopSim synthetic
    households; catchment = 2020 blocks within 1,320 ft of any current GTFS stop of the route).
  M0 ex ante:  beta = 0.4 / $2.90 (bus fare elasticity -0.4, a common planning value), no fitting to the pilot.
  M1:          beta fitted to the 5 routes (ridership-weighted, through the origin); errors are leave-one-out.
  M2:          as M1 with bus dependence; errors leave-one-out.
Citywide: the same formulas with the systemwide fare mix and citywide bus dependence, next to IBO's June 2026
estimate (+25%, range 15-35%). Who saves: PopSim bus commuters (2 trips x 250 days) at their per-ride fare.
Five routes is a tiny sample: treat fitted parameters and errors as illustrative.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.spatial import cKDTree

from . import paths
from .export_nexus17 import pums_access
from .ibx import _xy, blocks, person_extras

QUARTER_MILE_FT = 1320
FULL, HALF = 2.90, 1.45
MARGINAL = {"Full Fare": FULL, "Seniors & Disability": HALF, "Fair Fare": HALF}  # everything else $0 at the margin

# MTA 1-Year Evaluation (June 2025), p.5: school months, weekday average riders, pre-pilot and increase
OBSERVED = {"B60": (10081, 3464), "Bx18A/B": (4703, 1369), "M116": (10424, 3011), "Q4": (10762, 3744), "S46/S96": (8228, 1846)}
SYSTEM_GROWTH = 0.06
ROUTE_IDS = {"B60": ["B60"], "Bx18A/B": ["BX18A", "BX18B"], "M116": ["M116"], "Q4": ["Q4"], "S46/S96": ["S46", "S96"]}
IBO = {"primary": 25.0, "low": 15.0, "high": 35.0, "annual_cost_billion": 1.1,
       "source": "IBO, Next Stop: An Updated Cost Estimate for Fare-Free Bus Service (June 2026)"}
LIT_BETA = 0.4 / FULL


def fare_saving(mix: dict[str, float]) -> tuple[float, dict]:
    tot = sum(mix.values())
    shares = {}
    for cat, n in mix.items():
        kind = cat.split(" - ", 1)[-1]
        key = next((k for k in MARGINAL if kind.startswith(k)), "other / pass / student")
        shares[key] = shares.get(key, 0) + n / tot
    return sum(MARGINAL.get(k, 0.0) * v for k, v in shares.items()), shares


def catchment_weights(b: pd.DataFrame, stops: np.ndarray) -> pd.DataFrame:
    """Per block group: share of occupied units / persons whose block is within 1/4 mile of a stop."""
    d, _ = cKDTree(stops).query(b[["x", "y"]].to_numpy())
    near = d <= QUARTER_MILE_FT
    g = b.assign(occ_n=b.occ * near, pop_n=b["pop"] * near).groupby("bg")[["occ", "occ_n", "pop", "pop_n"]].sum()
    return pd.DataFrame({"hh": np.where(g.occ > 0, g.occ_n / g.occ.where(g.occ > 0, 1), 0),
                         "p": np.where(g["pop"] > 0, g.pop_n / g["pop"].where(g["pop"] > 0, 1), 0)}, index=g.index)


def profile(hh: pd.DataFrame, pp: pd.DataFrame, w_hh: pd.Series, w_p: pd.Series) -> dict:
    def share(mask, w):
        return float(100 * (w * mask).sum() / w.sum()) if w.sum() else 0.0
    comm = pp.JWTRNS.notna() & (pp.JWTRNS != 11)
    return {"households": float(w_hh.sum()), "residents": float(w_p.sum()),
            "no_vehicle_pct": share(hh.VEH == 0, w_hh), "income_lt50k_pct": share(hh.HINC < 50_000, w_hh),
            "low_income_150_pct": share(hh.householder_povpip <= 150, w_hh),
            "age65_pct": share(pp.AGEP >= 65, w_p), "under18_pct": share(pp.AGEP < 18, w_p),
            "bus_commute_pct": share(pp.JWTRNS == 2, w_p * comm), "car_commute_pct": share(pp.JWTRNS == 1, w_p * comm)}


def fit_through_origin(x: np.ndarray, y: np.ndarray, w: np.ndarray) -> float:
    return float((w * x * y).sum() / (w * x * x).sum())


def build(run: str, fare_mix: dict, stops: dict) -> dict:
    b = blocks()
    rdir = paths.runs() / run
    hh = pd.read_parquet(rdir / "households.parquet", columns=["hh_id", "bg", "county", "is_gq", "SERIALNO", "HINC", "VEH", "TEN"])
    hh = hh[~hh.is_gq]
    acc = pums_access(set(hh.SERIALNO.unique())).set_index("SERIALNO")
    hh = hh.join(acc[["householder_povpip"]], on="SERIALNO")
    pp = pd.read_parquet(rdir / "persons.parquet", columns=["hh_id", "bg", "SPORDER", "AGEP", "JWTRNS"])
    pp = pp.merge(hh[["hh_id", "SERIALNO", "householder_povpip", "HINC", "county"]], on="hh_id")

    routes = []
    for name, ids in ROUTE_IDS.items():
        pts = [(lat, lon) for rid in ids for _, lat, lon in stops[rid]]
        xy = _xy([p[1] for p in pts], [p[0] for p in pts])
        w = catchment_weights(b, xy)
        prof = profile(hh, pp, hh.bg.map(w.hh).fillna(0), pp.bg.map(w.p).fillna(0))
        s, shares = fare_saving(fare_mix[name])
        pre, inc = OBSERVED[name]
        routes.append({"route": name, "pre_weekday": pre, "observed_pct": 100 * inc / pre,
                       "observed_net_pct": 100 * ((1 + inc / pre) / (1 + SYSTEM_GROWTH) - 1),
                       "fare_saved": s, "fare_mix_pct": {k: round(100 * v, 1) for k, v in shares.items()},
                       "catchment": prof, "stops": len(pts)})
    r = pd.DataFrame(routes)
    s, dep = r.fare_saved.to_numpy(), r.catchment.map(lambda c: c["no_vehicle_pct"] / 100).to_numpy()
    y, w = r.observed_net_pct.to_numpy(), r.pre_weekday.to_numpy(float)

    def loo(xvals):
        out = []
        for i in range(len(y)):
            m = np.arange(len(y)) != i
            out.append(fit_through_origin(xvals[m], y[m], w[m]) * xvals[i])
        return np.array(out)

    models = {
        "M0": {"label": "Ex-ante: elasticity −0.4 × fare saved (no pilot data)", "beta": LIT_BETA * 100, "pred": LIT_BETA * 100 * s, "x": s},
        "M1": {"label": "Fare saved, calibrated on the pilot (leave-one-out)", "beta": fit_through_origin(s, y, w), "pred": loo(s), "x": s},
        "M2": {"label": "Fare saved × PopSim car-free share (leave-one-out)", "beta": fit_through_origin(s * dep, y, w), "pred": loo(s * dep), "x": s * dep},
    }
    obs_w = float((w * y).sum() / w.sum())
    for k, m in models.items():
        err = m["pred"] - y
        m.update(mae_pp=float(np.abs(err).mean()), pilot_weighted_pct=float((w * m["pred"]).sum() / w.sum()),
                 per_route=[round(float(v), 1) for v in m["pred"]])
        del m["x"]
        m["pred"] = None

    # ------------------------------------------------ citywide projection
    s_sys, sys_shares = fare_saving(fare_mix["System (Oct 2022)"])
    city = profile(hh, pp, pd.Series(1.0, index=hh.index), pd.Series(1.0, index=pp.index))
    dep_city = city["no_vehicle_pct"] / 100
    citywide = {"fare_saved": s_sys, "fare_mix_pct": {k: round(100 * v, 1) for k, v in sys_shares.items()},
                "no_vehicle_pct": city["no_vehicle_pct"],
                "M0": LIT_BETA * 100 * s_sys, "M1": models["M1"]["beta"] * s_sys, "M2": models["M2"]["beta"] * s_sys * dep_city,
                "IBO": IBO}

    # ------------------------------------------------ who saves (PopSim bus commuters, commute trips only)
    bus = pp[pp.JWTRNS == 2].copy()
    reduced = (bus.AGEP >= 65) | ((bus.AGEP < 65) & (bus.householder_povpip <= 150))  # reduced fare or Fair Fares-eligible
    bus["saving"] = np.where(reduced, HALF, FULL) * 2 * 250
    hh_inc = hh.set_index("hh_id").HINC
    q = pd.qcut(hh_inc.rank(method="first"), 5, labels=["Lowest 20%", "2nd", "Middle", "4th", "Highest 20%"])
    bus["quintile"] = bus.hh_id.map(q)
    by_q = bus.groupby("quintile", observed=True).agg(commuters=("saving", "size"), total=("saving", "sum"))
    boro = bus.groupby(bus.county.map(paths.BOROUGHS)).agg(commuters=("saving", "size"), total=("saving", "sum"))
    benefits = {
        "bus_commuters": int(len(bus)), "annual_saving_total": float(bus.saving.sum()),
        "reduced_share_pct": float(100 * reduced.mean()),
        "by_income_quintile": [{"group": str(i), "commuters": int(v.commuters), "total": float(v.total),
                                "share_pct": float(100 * v.total / bus.saving.sum())} for i, v in by_q.iterrows()],
        "by_borough": [{"group": i, "commuters": int(v.commuters), "total": float(v.total),
                        "per_commuter": float(v.total / v.commuters)} for i, v in boro.iterrows()],
    }
    return {
        "meta": {"run": run, "built": dt.date.today().isoformat(), "catchment_ft": QUARTER_MILE_FT,
                 "observed_source": "MTA Fare-Free Bus Pilot 1-Year Evaluation, June 2025 (school months, weekday)",
                 "system_growth_pct": 100 * SYSTEM_GROWTH, "fares": {"full": FULL, "reduced": HALF},
                 "fare_mix_source": "MTA Bus Hourly Ridership 2020-2024 (data.ny.gov kv7t-n8in), Sep 2022 - May 2023"},
        "routes": [{**x, "pred": {k: models[k]["per_route"][i] for k in models}} for i, x in enumerate(routes)],
        "observed_pilot_weighted_net_pct": obs_w,
        "models": {k: {kk: vv for kk, vv in m.items() if kk not in ("pred", "per_route")} for k, m in models.items()},
        "citywide": citywide,
        "benefits": benefits,
    }


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--run", default="baseline")
    ap.add_argument("--fare-mix", type=Path, default=paths.REFERENCE / "farefree_fare_mix.json")
    ap.add_argument("--stops", type=Path, default=paths.REFERENCE / "farefree_pilot_stops.json")
    ap.add_argument("--out", default=str(paths.REPO / "nexus17" / "public" / "popsim" / "farefree.json"))
    a = ap.parse_args(argv)
    res = build(a.run, json.loads(a.fare_mix.read_text()), json.loads(a.stops.read_text()))
    out = Path(a.out)
    out.write_text(json.dumps(res, separators=(",", ":"), allow_nan=False))
    print(f"observed pilot (ridership-weighted, net of system growth): {res['observed_pilot_weighted_net_pct']:.1f}%")
    rows = [{"route": x["route"], "observed_net": round(x["observed_net_pct"], 1), **x["pred"], "fare_saved": round(x["fare_saved"], 2),
             "no_vehicle_pct": round(x["catchment"]["no_vehicle_pct"], 1)} for x in res["routes"]]
    print(pd.DataFrame(rows).to_string(index=False))
    print(pd.DataFrame({k: {"beta_pct_per_$": round(v["beta"], 2), "MAE_pp": round(v["mae_pp"], 1),
                            "pilot_weighted": round(v["pilot_weighted_pct"], 1)} for k, v in res["models"].items()}).T.to_string())
    c = res["citywide"]
    print(f"citywide: fare saved ${c['fare_saved']:.2f}/boarding, car-free {c['no_vehicle_pct']:.1f}% -> "
          f"M0 {c['M0']:.1f}%  M1 {c['M1']:.1f}%  M2 {c['M2']:.1f}%  vs IBO {c['IBO']['primary']}% ({c['IBO']['low']}-{c['IBO']['high']})")
    bft = res["benefits"]
    print(f"bus commuters {bft['bus_commuters']:,}; commute fare savings ${bft['annual_saving_total']/1e6:,.0f}M/yr; "
          + ", ".join(f"{q['group']} {q['share_pct']:.0f}%" for q in bft["by_income_quintile"]))
    print(f"-> {out}")


if __name__ == "__main__":
    main()

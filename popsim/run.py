"""IPU baseline for NYC: PUMS seed -> tract IPU -> block-group sub-balancing -> integer households.

    python -m popsim.run --run-id baseline --workers 16
    python -m popsim.run --run-id smoke --pumas 04103 04104      # quick test on two PUMAs

Per PUMA (in parallel):
  1. multi-level IPU with weights per block group: BG-published tables are balanced per BG,
     tract-only tables (B08202, B23001) per tract across that tract's BGs; tract GQ (B26001)
     is split to BGs with 2020 PL P5 shares
  2. integerize per block group (TRS)
  3. report fit at BG and tract (tract = sum of its BGs) for controls + validation tables
Writes to $POPSIM_DATA_DIR/runs/<run-id>/:
  progress.json        live status (dashboard polls this)
  pumas/<puma>.*.parquet  per-PUMA fit + synthetic unit counts (resumable)
  fit.parquet, summary.json, households.parquet, persons.parquet
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import logging
import os
import sys
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

import numpy as np
import pandas as pd
import scipy.sparse as sp

from . import paths
from .controls import VALIDATION, control_set
from .ipu import aggregate, build_incidence, integerize, ipu
from .seed import load_seed, tract_puma
from .targets import bg_gq_from_pl, control_targets

log = logging.getLogger("popsim")

HH_COLS = ["SERIALNO", "is_gq", "NP", "HHT", "TEN", "VEH", "BLD", "HINC", "n_workers", "has_child", "hh_age"]
P_COLS = ["SERIALNO", "SPORDER", "RELSHIPP", "AGEP", "SEX", "HISP", "RAC1P", "ESR", "SCHL", "SCH", "SCHG",
          "OCCP", "JWTRNS"]


def _now():
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


class Progress:
    def __init__(self, path: Path, state: dict):
        self.path, self.state = path, state
        self.write()

    def update(self, **kw):
        self.state.update(kw)
        self.write()

    def write(self):
        self.state["updated"] = _now()
        tmp = self.path.with_suffix(".part")
        tmp.write_text(json.dumps(self.state, indent=1, default=float))
        tmp.replace(self.path)


# --------------------------------------------------------------------------- per-PUMA worker

def solve_puma(job: dict) -> dict:
    t0 = time.time()
    A, Ab, Au, Av = job["A"], job["Ab"], job["Au"], job["Av"]
    T, Tb, Tu, cp = job["T"], job["Tb"], job["Tu"], job["child_parent"]
    W, info = ipu(Ab, Tb, job["W0"], job["max_iter"], job["tol"], A_up=Au, T_up=Tu, child_parent=cp)
    counts = integerize(W, np.random.default_rng([job["seed"], int(job["puma"])]))
    P = T.shape[0]
    W_t, C_t = aggregate(W, cp, P), aggregate(counts.astype(float), cp, P)
    est_t_w = (A.T @ W_t).T
    tae_t = np.abs(est_t_w - T).sum() / max(T.sum(), 1.0)
    nz_u, nz_z = np.nonzero(counts)
    return {
        "puma": job["puma"],
        "est_t_w": est_t_w, "est_t_int": (A.T @ C_t).T,
        "est_b_w": (Ab.T @ W).T, "est_b_int": (Ab.T @ counts).T,
        "val_t": (Av.T @ C_t).T, "val_b": (Av.T @ counts).T,
        "synth": pd.DataFrame({"bg": np.asarray(job["bgs"])[nz_z], "unit_idx": job["unit_idx"][nz_u],
                               "count": counts[nz_u, nz_z]}),
        "stats": {
            "iterations": info.iterations, "converged": bool(info.converged),
            "tae_tract_weighted": float(tae_t),
            "tae_bg_weighted": float(np.abs((Ab.T @ W).T - Tb).sum() / max(Tb.sum(), 1.0)),
            "history": info.history[-100:],
            "unsupported_bg_columns": [job["bcols"][k] for k in info.unsupported],
            "seconds": round(time.time() - t0, 1),
        },
    }


# --------------------------------------------------------------------------- orchestration

def _long(level, zones, cols, target, moe, weighted, synthetic, role):
    Z, K = target.shape
    return pd.DataFrame({
        "level": level, "role": role,
        "geoid": np.repeat(np.asarray(zones), K),
        "table": np.tile([c.split(":")[0] for c in cols], Z),
        "column": np.tile(cols, Z),
        "target": target.ravel(), "moe": moe.ravel(),
        "weighted": weighted.ravel() if weighted is not None else np.nan,
        "synthetic": synthetic.ravel(),
    })


def prepare(args):
    units, persons = load_seed(rebuild=args.rebuild_seed)
    controls = control_set(match_persons=args.match_persons)
    A_all, cols, unmapped = build_incidence(units, persons, controls)
    Av_all, vcols, _ = build_incidence(units, persons, VALIDATION)
    for t, n in unmapped.items():
        if n:
            log.info("%s: %d seed records fall outside the listed categories (ignored)", t, n)

    Tt, Mt = control_targets(controls, "tract")
    Tb, Mb = control_targets(controls, "bg")
    Tb["B26001:gq"] = bg_gq_from_pl(Tt["B26001:gq"], Tb.index)
    Mb["B26001:gq"] = np.nan
    for T_, M_ in ((Tt, Mt), (Tb, Mb)):  # household population = total population - GQ
        pop = T_[[c for c in T_.columns if c.startswith("B01001:")]].sum(axis=1)
        T_["HHPOP:persons"] = (pop - T_["B26001:gq"]).clip(lower=0)
        M_["HHPOP:persons"] = np.nan
    Vt, VMt = control_targets(VALIDATION, "tract")
    Vb, VMb = control_targets(VALIDATION, "bg")
    missing = [c for c in cols if c not in Tt.columns]
    if missing:
        raise ValueError(f"controls missing at tract level: {missing[:5]}...")
    bcols = [c for c in cols if c in Tb.columns]
    log.info("controls: %d tract columns, %d block-group columns, %d validation columns", len(cols), len(bcols), len(vcols))
    return dict(units=units, persons=persons, A_all=A_all, Av_all=Av_all, cols=cols, bcols=bcols, vcols=vcols,
                Tt=Tt[cols], Mt=Mt.reindex(columns=cols), Tb=Tb[bcols], Mb=Mb.reindex(columns=bcols),
                Vt=Vt[vcols], VMt=VMt[vcols], Vb=Vb[vcols], VMb=VMb[vcols], tp=tract_puma())


def make_job(puma: str, P: dict, args) -> dict:
    units, cols, bcols = P["units"], P["cols"], P["bcols"]
    rows = np.flatnonzero(units.puma.to_numpy() == puma)
    tracts = sorted(set(P["tp"].tract[P["tp"].puma == puma]) & set(P["Tt"].index))
    bgs = P["Tb"].index[P["Tb"].index.str[:11].isin(tracts)].tolist()
    T = P["Tt"].loc[tracts].to_numpy()
    Tb = P["Tb"].loc[bgs].to_numpy()
    bidx = [cols.index(c) for c in bcols]
    uidx = [i for i, c in enumerate(cols) if c not in bcols]  # tract-only tables
    A_rows = P["A_all"][rows]

    # initial weights: PUMS weights scaled to each block group's household + GQ total
    bh = [bcols.index(c) for c in bcols if c.startswith("B11016:")]
    btot = Tb[:, bh].sum(1) + Tb[:, bcols.index("B26001:gq")]
    w0 = units.w0.to_numpy()[rows]
    W0 = w0[:, None] * (btot / max(w0.sum(), 1e-9))[None, :]

    tpos = {t: i for i, t in enumerate(tracts)}
    return dict(puma=puma, tracts=tracts, bgs=bgs, bcols=bcols, unit_idx=units.unit_idx.to_numpy()[rows],
                A=A_rows.tocsc(), Ab=A_rows[:, bidx].tocsc(), Au=A_rows[:, uidx].tocsc(), Av=P["Av_all"][rows].tocsc(),
                T=T, Tb=Tb, Tu=T[:, uidx], W0=W0,
                child_parent=np.array([tpos[b[:11]] for b in bgs], dtype=int),
                max_iter=args.max_iter, tol=args.tol, seed=args.seed)


def write_puma(res: dict, job: dict, P: dict, out: Path):
    tr, bg = job["tracts"], job["bgs"]
    fit = pd.concat([
        _long("tract", tr, P["cols"], job["T"], P["Mt"].loc[tr].to_numpy(), res["est_t_w"], res["est_t_int"], "control"),
        _long("bg", bg, P["bcols"], job["Tb"], P["Mb"].loc[bg].to_numpy(), res["est_b_w"], res["est_b_int"], "control"),
        _long("tract", tr, P["vcols"], P["Vt"].loc[tr].to_numpy(), P["VMt"].loc[tr].to_numpy(), None, res["val_t"], "validation"),
        _long("bg", bg, P["vcols"], P["Vb"].loc[bg].to_numpy(), P["VMb"].loc[bg].to_numpy(), None, res["val_b"], "validation"),
    ], ignore_index=True)
    fit["puma"] = job["puma"]
    fit.to_parquet(out / f"{job['puma']}.fit.parquet")
    res["synth"].to_parquet(out / f"{job['puma']}.synth.parquet")


def metrics(fit: pd.DataFrame) -> pd.DataFrame:
    f = fit.assign(err=(fit.synthetic - fit.target).abs())
    f["in_moe"] = np.where(f.moe.notna(), (f.err <= f.moe).astype(float), np.nan)
    g = f.groupby(["role", "level", "table"])
    m = pd.DataFrame({
        "target_total": g.target.sum(),
        "synthetic_total": g.synthetic.sum(),
        "tae_pct": 100 * g.err.sum() / g.target.sum().clip(lower=1),
        "srmse": g.apply(lambda d: np.sqrt((d.err ** 2).mean()) / max(d.target.mean(), 1e-9), include_groups=False),
        "pct_cells_within_moe": 100 * g.in_moe.mean(),
        "cells": g.size(),
    })
    return m.reset_index()


def assemble(run: Path, P: dict):
    synth = pd.concat([pd.read_parquet(f) for f in sorted((run / "pumas").glob("*.synth.parquet"))], ignore_index=True)
    units = P["units"].set_index("unit_idx")
    hh = synth.loc[synth.index.repeat(synth["count"]), ["bg", "unit_idx"]].reset_index(drop=True)
    hh.insert(0, "hh_id", np.arange(len(hh), dtype=np.int64))
    hh["tract"] = hh.bg.str[:11]
    hh["county"] = hh.bg.str[2:5]
    hh["puma"] = units.puma.reindex(hh.unit_idx).to_numpy()
    hh = hh.join(units[HH_COLS], on="unit_idx")
    pp = hh[["hh_id", "bg", "unit_idx"]].merge(P["persons"][["unit_idx"] + P_COLS[1:]], on="unit_idx")
    pp = pp.sort_values(["hh_id", "SPORDER"]).reset_index(drop=True)
    pp.insert(0, "person_id", np.arange(len(pp), dtype=np.int64))
    hh.to_parquet(run / "households.parquet", index=False)
    pp.to_parquet(run / "persons.parquet", index=False)
    return len(hh), int((~hh.is_gq).sum()), len(pp)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--run-id", default=dt.datetime.now().strftime("ipu_%Y%m%d_%H%M%S"))
    ap.add_argument("--workers", type=int, default=min(8, os.cpu_count() or 1))
    ap.add_argument("--pumas", nargs="+", help="subset of PUMA codes (default: all 55 NYC PUMAs)")
    ap.add_argument("--max-iter", type=int, default=300)
    ap.add_argument("--tol", type=float, default=1e-6, help="stop when mean TAE changes less than this per sweep")
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--fresh", action="store_true", help="ignore finished PUMAs from a previous attempt of this run")
    ap.add_argument("--match-persons", action="store_true",
                    help="also control household population (total pop - GQ); matches persons, inflates households")
    ap.add_argument("--rebuild-seed", action="store_true")
    ap.add_argument("--skip-assemble", action="store_true")
    a = ap.parse_args(argv)

    run = paths.runs() / a.run_id
    (run / "pumas").mkdir(parents=True, exist_ok=True)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
                        handlers=[logging.StreamHandler(sys.stdout), logging.FileHandler(run / "run.log")])
    (run / "config.json").write_text(json.dumps(vars(a), indent=1))
    t0 = time.time()
    prog = Progress(run / "progress.json", {"run_id": a.run_id, "status": "preparing", "started": _now(), "pumas": {}})

    try:
        P = prepare(a)
        pumas = a.pumas or sorted(P["tp"].puma.unique())
        jobs = {p: make_job(p, P, a) for p in pumas}
        for p, j in jobs.items():
            done = (run / "pumas" / f"{p}.fit.parquet").exists() and (run / "pumas" / f"{p}.synth.parquet").exists()
            prog.state["pumas"][p] = {"status": "done (resumed)" if done and not a.fresh else "queued",
                                      "borough": paths.BOROUGHS[j["tracts"][0][2:5]] if j["tracts"] else "",
                                      "tracts": len(j["tracts"]), "bgs": len(j["bgs"]), "units": len(j["unit_idx"])}
        todo = [p for p in pumas if not prog.state["pumas"][p]["status"].startswith("done")]
        total_tracts = sum(len(jobs[p]["tracts"]) for p in todo) or 1
        prog.update(status="running", stage="ipu", n_pumas=len(pumas), n_todo=len(todo), workers=a.workers)
        log.info("%d PUMAs to solve (%d already done), %d workers", len(todo), len(pumas) - len(todo), a.workers)

        tracts_done, t_ipu = 0, time.time()
        with ProcessPoolExecutor(max_workers=a.workers) as ex:
            futs = {ex.submit(solve_puma, jobs[p]): p for p in todo}
            for p in todo:
                prog.state["pumas"][p]["status"] = "running"
            prog.write()
            for fut in as_completed(futs):
                p = futs[fut]
                res = fut.result()
                write_puma(res, jobs[p], P, run / "pumas")
                tracts_done += len(jobs[p]["tracts"])
                el = time.time() - t_ipu
                prog.state["pumas"][p].update(status="done", **res["stats"])
                prog.update(tracts_done=tracts_done, tracts_total=total_tracts,
                            eta_seconds=round(el / tracts_done * (total_tracts - tracts_done)))
                s = res["stats"]
                log.info("PUMA %s done in %.1fs: %d iters, TAE tract %.2f%% bg %.2f%%", p, s["seconds"],
                         s["iterations"], 100 * s["tae_tract_weighted"], 100 * s["tae_bg_weighted"])

        prog.update(stage="metrics")
        fit = pd.concat([pd.read_parquet(run / "pumas" / f"{p}.fit.parquet") for p in pumas], ignore_index=True)
        fit.to_parquet(run / "fit.parquet", index=False)
        m = metrics(fit)
        m.to_csv(run / "metrics.csv", index=False)
        summary = {"run_id": a.run_id, "pumas": len(pumas), "metrics": m.to_dict(orient="records")}
        if not a.skip_assemble:
            prog.update(stage="assemble")
            n_units, n_hh, n_p = assemble(run, P)
            summary.update(units=n_units, households=n_hh, gq_persons=n_units - n_hh, persons=n_p)
            log.info("synthetic population: %s households, %s GQ persons, %s persons", f"{n_hh:,}", f"{n_units - n_hh:,}", f"{n_p:,}")
        summary["seconds"] = round(time.time() - t0, 1)
        (run / "summary.json").write_text(json.dumps(summary, indent=1, default=float))
        prog.update(status="done", stage="done", seconds=summary["seconds"])
        log.info("done in %.0fs -> %s", summary["seconds"], run)
        print(m[m.role == "control"].pivot_table(index="table", columns="level", values="tae_pct").round(2).to_string())
        return 0
    except Exception as e:
        prog.update(status="failed", error=repr(e))
        log.exception("run failed")
        return 1


if __name__ == "__main__":
    sys.exit(main())

"""PUMS seed for NYC: one row per *unit* (housing-unit household or GQ person) + persons.

GQ persons each have their own SERIALNO in PUMS, so they are units of size 1 here; household
controls ignore them (their HHT/TEN are NA) and B26001 counts them.
"""
from __future__ import annotations

import logging
import zipfile

import numpy as np
import pandas as pd

from . import paths

log = logging.getLogger(__name__)

H_COLS = ["SERIALNO", "PUMA", "ADJINC", "WGTP", "NP", "TYPEHUGQ", "BLD", "TEN", "VEH", "HHT", "HINCP"]
P_COLS = ["SERIALNO", "SPORDER", "PUMA", "PWGTP", "AGEP", "RELSHIPP", "SCH", "SCHG", "SCHL", "SEX", "ESR",
          "HISP", "OCCP", "RAC1P", "JWTRNS"]


def tract_puma() -> pd.DataFrame:
    """NYC tract (11-digit GEOID) -> 2020 PUMA (5-char)."""
    rel = pd.read_csv(paths.tract_puma_rel(), dtype=str, encoding="utf-8-sig")
    rel = rel[(rel.STATEFP == paths.STATE) & rel.COUNTYFP.isin(paths.NYC_COUNTIES)]
    rel["tract"] = rel.STATEFP + rel.COUNTYFP + rel.TRACTCE
    return rel[["tract", "PUMA5CE"]].rename(columns={"PUMA5CE": "puma"}).reset_index(drop=True)


def _read(kind: str, cols: list[str], pumas: set[str]) -> pd.DataFrame:
    z = paths.pums_zip(kind)
    with zipfile.ZipFile(z) as zf:
        name = next(n for n in zf.namelist() if n.endswith(".csv"))
        chunks = []
        for ch in pd.read_csv(zf.open(name), usecols=cols, dtype={"SERIALNO": str, "PUMA": str}, chunksize=500_000):
            chunks.append(ch[ch.PUMA.isin(pumas)])
    return pd.concat(chunks, ignore_index=True)


def load_seed(rebuild: bool = False) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Returns (units, persons). Cached as parquet under data/interim/."""
    cu, cp = paths.interim() / "seed_units.parquet", paths.interim() / "seed_persons.parquet"
    if cu.exists() and cp.exists() and not rebuild:
        return pd.read_parquet(cu), pd.read_parquet(cp)

    pumas = set(tract_puma().puma)
    log.info("reading PUMS for %d NYC PUMAs", len(pumas))
    h = _read("h", H_COLS, pumas)
    p = _read("p", P_COLS, pumas)

    h = h[h.NP > 0].copy()  # drop vacant units
    h["is_gq"] = h.TYPEHUGQ > 1
    h["HINC"] = h.HINCP * h.ADJINC / 1e6
    h = h.sort_values(["PUMA", "SERIALNO"]).reset_index(drop=True)
    h["unit_idx"] = np.arange(len(h))

    p = p.merge(h[["SERIALNO", "unit_idx", "is_gq"]], on="SERIALNO", how="inner")
    p["worker"] = p.ESR.isin([1, 4]).astype(int)  # at work in reference week (journey-to-work universe)
    agg = p.groupby("unit_idx").agg(
        n_workers=("worker", "sum"),
        has_child=("AGEP", lambda a: int((a < 18).any())),
        n_persons=("SPORDER", "size"),
        gq_pwgtp=("PWGTP", "first"),
    )
    hh_age = p.loc[p.RELSHIPP == 20].groupby("unit_idx").AGEP.first().rename("hh_age")
    h = h.join(agg, on="unit_idx").join(hh_age, on="unit_idx")

    bad = (h.n_persons != h.NP).sum()
    if bad:
        log.warning("%d units whose person count != NP", bad)
    # initial weight: household weight, or the person weight for GQ units (WGTP is 0 there)
    h["w0"] = np.where(h.is_gq, h.gq_pwgtp, h.WGTP).astype(float)
    h = h.rename(columns={"PUMA": "puma"}).drop(columns=["gq_pwgtp"])
    p = p.rename(columns={"PUMA": "puma"}).sort_values(["unit_idx", "SPORDER"]).reset_index(drop=True)

    h.to_parquet(cu)
    p.to_parquet(cp)
    log.info("seed: %d units (%d GQ), %d persons", len(h), h.is_gq.sum(), len(p))
    return h, p

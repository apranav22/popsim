"""ACS control targets (estimates + MOEs) for NYC tracts and block groups."""
from __future__ import annotations

import functools
import logging

import numpy as np
import pandas as pd

from . import paths
from .controls import Control

log = logging.getLogger(__name__)

LEVEL_PREFIX = {"tract": "1400000US", "bg": "1500000US"}


@functools.lru_cache(maxsize=None)
def load_table(table: str) -> pd.DataFrame:
    """Raw NYC extract: index = (level, geoid), float columns E001.., M001.. (ACS sentinels -> NaN)."""
    df = pd.read_csv(paths.acs_table(table), dtype={"GEO_ID": str}).copy()
    df["level"] = np.where(df.GEO_ID.str.startswith(LEVEL_PREFIX["bg"]), "bg", "tract")
    df["geoid"] = df.GEO_ID.str.split("US").str[1]
    df = df.set_index(["level", "geoid"]).drop(columns="GEO_ID")
    df.columns = [c.split("_")[1] for c in df.columns]  # B01001_E001 -> E001
    df = df.apply(pd.to_numeric, errors="coerce")
    return df.where(df >= 0)  # negative values are ACS annotation codes


def has_level(table: str, level: str) -> bool:
    return level in load_table(table).index.get_level_values(0)


def control_targets(controls: list[Control], level: str) -> tuple[pd.DataFrame, pd.DataFrame]:
    """(estimates, moes): zones x '<table>:<cat>' for every control published at this level.

    MOEs of summed lines are combined as sqrt(sum MOE^2) (Census approximation)."""
    est, moe = {}, {}
    for c in controls:
        if c.derived or not has_level(c.table, level):
            continue
        t = load_table(c.table).xs(level)
        for cat, lines in c.cats.items():
            col = f"{c.table}:{cat}"
            est[col] = t[[f"E{ln:03d}" for ln in lines]].sum(axis=1, min_count=1)
            moe[col] = np.sqrt((t[[f"M{ln:03d}" for ln in lines]] ** 2).sum(axis=1, min_count=1))
    E, M = pd.concat(est, axis=1).fillna(0.0).copy(), pd.concat(moe, axis=1).copy()  # consolidated blocks
    E.index.name = M.index.name = "geoid"
    return E.sort_index(), M.sort_index()


def bg_gq_from_pl(tract_gq: pd.Series, bg_index: pd.Index) -> pd.Series:
    """Split ACS tract GQ population (B26001) to block groups using 2020 PL P5 GQ shares.

    Falls back to an even split inside a tract with GQ in ACS but none in 2020."""
    pl = pd.read_csv(paths.pl("blockgroup"), dtype={"GEOID": str}, usecols=["GEOID", "P0050001"])
    pl = pl.set_index("GEOID").P0050001.reindex(bg_index).fillna(0.0)
    tract = bg_index.str[:11]
    tot = pl.groupby(tract).transform("sum")
    n = pd.Series(1.0, index=bg_index).groupby(tract).transform("sum")
    share = np.where(tot > 0, pl / tot.where(tot > 0, 1), 1.0 / n)
    out = pd.Series(share, index=bg_index) * tract_gq.reindex(tract).fillna(0.0).to_numpy()
    return out.rename("B26001:gq")

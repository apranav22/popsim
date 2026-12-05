"""IPU control definitions: ACS table lines <-> PUMS recodes.

Each Control maps categories to (a) the ACS summary-file line numbers summed to get the
target and (b) a recode on the PUMS seed that puts every record in one category (or NA if
outside the table's universe). Line numbers are checked against the ACS table shells in
tests/test_controls.py.

Unit types
  hh      one count per housing-unit household (recode runs on the units frame)
  person  persons counted per unit, GQ persons included (recode runs on the persons frame)
  gq      one count per group-quarters person; each GQ person is its own unit in PUMS

Several tables are collapsed relative to the published detail, which cuts block-group
noise. Change the dicts below to go finer.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

import numpy as np
import pandas as pd


@dataclass(frozen=True)
class Control:
    table: str
    unit: str  # hh | person | gq
    cats: dict[str, tuple[int, ...]]
    recode: Callable[[pd.DataFrame], pd.Series] = field(repr=False)
    note: str = ""
    count: str | None = None   # incidence = this column (e.g. NP) instead of 1
    derived: bool = False      # targets built in run.prepare, not read from an ACS table

    def columns(self) -> list[str]:
        return [f"{self.table}:{c}" for c in self.cats]


def _label(conds: list[pd.Series], labels: list[str], index) -> pd.Series:
    out = np.select([c.fillna(False).to_numpy(bool) for c in conds], labels, default="")
    s = pd.Series(out, index=index, dtype=object)
    return s.where(s != "", None)


def _bin(x: pd.Series, bins: list[tuple[float, float, str]]) -> pd.Series:
    return _label([(x >= lo) & (x < hi) for lo, hi, _ in bins], [b for *_, b in bins], x.index)


def _s(x: pd.Series) -> pd.Series:
    """int-valued numeric -> str, keeping NA as NA (str.cat then propagates it)."""
    return x.astype("Int64").astype(str).where(x.notna())


# --------------------------------------------------------------------------- household controls

def _r_b11016(u):
    fam = _label([u.HHT.isin([1, 2, 3]), u.HHT.isin([4, 5, 6, 7])], ["f", "n"], u.index)
    return fam.str.cat(_s(u.NP.clip(upper=7)))


B11016 = Control(
    "B11016", "hh",
    {**{f"f{s}": (s + 1,) for s in range(2, 8)}, **{f"n{s}": (9 + s,) for s in range(1, 8)}},
    _r_b11016, "household type x size (family 2..7+, nonfamily 1..7+)")


def _tenure(u):
    return _label([u.TEN.isin([1, 2]), u.TEN.isin([3, 4])], ["o", "r"], u.index)


def _r_b25009(u):
    return _tenure(u).str.cat(_s(u.NP.clip(upper=7)))


B25009 = Control(
    "B25009", "hh",
    {**{f"o{s}": (2 + s,) for s in range(1, 8)}, **{f"r{s}": (10 + s,) for s in range(1, 8)}},
    _r_b25009, "tenure x household size")

_INC = [(-np.inf, 10e3, "lt10k"), (10e3, 25e3, "10_25k"), (25e3, 35e3, "25_35k"), (35e3, 50e3, "35_50k"),
        (50e3, 75e3, "50_75k"), (75e3, 100e3, "75_100k"), (100e3, 150e3, "100_150k"),
        (150e3, 200e3, "150_200k"), (200e3, np.inf, "200k_plus")]
B19001 = Control(
    "B19001", "hh",
    {"lt10k": (2,), "10_25k": (3, 4, 5), "25_35k": (6, 7), "35_50k": (8, 9, 10), "50_75k": (11, 12),
     "75_100k": (13,), "100_150k": (14, 15), "150_200k": (16,), "200k_plus": (17,)},
    lambda u: _bin(u.HINC, _INC).where(u.HHT.notna()),
    "household income, 2024 dollars (HINCP*ADJINC), collapsed to 9 bins")

B25044 = Control(
    "B25044", "hh",
    {**{f"o{v}": (3 + v,) for v in range(6)}, **{f"r{v}": (10 + v,) for v in range(6)}},
    lambda u: _tenure(u).str.cat(_s(u.VEH.clip(upper=5))),
    "tenure x vehicles (0..5+)")

# PUMS BLD -> B25032 category; mobile home / boat folded into 1-detached (negligible in NYC)
_BLD = {2: "1det", 1: "1det", 10: "1det", 3: "1att", 4: "2", 5: "3_4", 6: "5_9", 7: "10_19", 8: "20_49", 9: "50p"}
_BLD_LINES = {"1det": (3, 11, 12), "1att": (4,), "2": (5,), "3_4": (6,), "5_9": (7,), "10_19": (8,),
              "20_49": (9,), "50p": (10,)}
B25032 = Control(
    "B25032", "hh",
    {**{f"o{k}": v for k, v in _BLD_LINES.items()}, **{f"r{k}": tuple(x + 11 for x in v) for k, v in _BLD_LINES.items()}},
    lambda u: _tenure(u).str.cat(u.BLD.map(_BLD)),
    "tenure x units in structure (mobile/boat folded into 1-detached)")

B11005 = Control(
    "B11005", "hh", {"kids": (2,), "no_kids": (11,)},
    lambda u: _label([u.has_child == 1, u.has_child == 0], ["kids", "no_kids"], u.index).where(u.HHT.notna()),
    "households with / without anyone under 18")

_HHAGE = [(15, 25, "15_24"), (25, 35, "25_34"), (35, 45, "35_44"), (45, 55, "45_54"), (55, 60, "55_59"),
          (60, 65, "60_64"), (65, 75, "65_74"), (75, 85, "75_84"), (85, 200, "85p")]
B25007 = Control(
    "B25007", "hh",
    {**{f"o{b}": (3 + i,) for i, (*_, b) in enumerate(_HHAGE)},
     **{f"r{b}": (13 + i,) for i, (*_, b) in enumerate(_HHAGE)}},
    lambda u: _tenure(u).str.cat(_bin(u.hh_age, _HHAGE)),
    "tenure x householder age")

_B08202 = {"s1w0": 7, "s1w1": 8, "s2w0": 10, "s2w1": 11, "s2w2": 12, "s3w0": 14, "s3w1": 15, "s3w2": 16,
           "s3w3": 17, "s4w0": 19, "s4w1": 20, "s4w2": 21, "s4w3": 22}


def _r_b08202(u):
    s = _s(u.NP.clip(upper=4))
    w = _s(np.minimum(u.n_workers, u.NP.clip(upper=4)).clip(upper=3))
    out = s.str.cat(w, sep="w")  # NA in either -> NA
    return ("s" + out.fillna("")).where(out.notna() & u.HHT.notna())


B08202 = Control("B08202", "hh", {k: (v,) for k, v in _B08202.items()}, _r_b08202,
                 "household size x workers (workers = at work in ref. week, ESR 1/4); tract only")

# --------------------------------------------------------------------------- person controls

_AGE01 = [(0, 5, (3,)), (5, 10, (4,)), (10, 15, (5,)), (15, 18, (6,)), (18, 25, (7, 8, 9, 10)), (25, 30, (11,)),
          (30, 35, (12,)), (35, 45, (13, 14)), (45, 55, (15, 16)), (55, 60, (17,)), (60, 65, (18, 19)),
          (65, 75, (20, 21, 22)), (75, 85, (23, 24)), (85, 200, (25,))]


def _sex(p):
    return _label([p.SEX == 1, p.SEX == 2], ["m", "f"], p.index)


B01001 = Control(
    "B01001", "person",
    {f"{sx}{lo}_{hi - 1 if hi < 200 else 'p'}": tuple(x + off for x in lines)
     for sx, off in (("m", 0), ("f", 24)) for lo, hi, lines in _AGE01},
    lambda p: _sex(p).str.cat(_bin(p.AGEP, [(lo, hi, f"{lo}_{hi - 1 if hi < 200 else 'p'}") for lo, hi, _ in _AGE01])),
    "sex x age, collapsed to 14 age groups")

B03002 = Control(
    "B03002", "person",
    {"nh_white": (3,), "nh_black": (4,), "nh_asian": (6,), "nh_other": (5, 7, 8), "nh_two": (9,), "hisp": (12,)},
    lambda p: _label([p.HISP > 1, p.RAC1P == 1, p.RAC1P == 2, p.RAC1P == 6, p.RAC1P.isin([3, 4, 5, 7, 8]), p.RAC1P == 9],
                     ["hisp", "nh_white", "nh_black", "nh_asian", "nh_other", "nh_two"], p.index),
    "race / Hispanic origin (AIAN, NHPI, other collapsed)")


def _emp(p):  # armed forces folded into employed (B23025 line 6, B23001 AF lines)
    return _label([p.ESR.isin([1, 2, 4, 5]), p.ESR == 3, p.ESR == 6], ["emp", "unemp", "nilf"], p.index)


B23025 = Control("B23025", "person", {"emp": (4, 6), "unemp": (5,), "nilf": (7,)}, _emp,
                 "employment status, pop 16+ (armed forces counted as employed)")

_AGE23 = [(16, 20), (20, 22), (22, 25), (25, 30), (30, 35), (35, 45), (45, 55), (55, 60), (60, 62), (62, 65),
          (65, 70), (70, 75), (75, 200)]


def _b23001_cats():
    cats = {}
    for sx, s in (("m", 3), ("f", 89)):  # first age-group header line for each sex
        for lo, hi in _AGE23:
            tag = f"{sx}{lo}_{hi - 1 if hi < 200 else 'p'}"
            if lo < 65:  # header, in LF, armed forces, civilian, employed, unemployed, NILF
                cats[f"{tag}_emp"], cats[f"{tag}_unemp"], cats[f"{tag}_nilf"] = (s + 2, s + 4), (s + 5,), (s + 6,)
                s += 7
            else:  # header, in LF, employed, unemployed, NILF
                cats[f"{tag}_emp"], cats[f"{tag}_unemp"], cats[f"{tag}_nilf"] = (s + 2,), (s + 3,), (s + 4,)
                s += 5
    return cats


B23001 = Control(
    "B23001", "person", _b23001_cats(),
    lambda p: _sex(p).str.cat(_bin(p.AGEP, [(lo, hi, f"{lo}_{hi - 1 if hi < 200 else 'p'}") for lo, hi in _AGE23]))
    .str.cat(_emp(p), sep="_"),
    "sex x age x employment, pop 16+; tract only")

B15003 = Control(
    "B15003", "person",
    {"lt_hs": tuple(range(2, 17)), "hs": (17, 18), "some_col": (19, 20), "assoc": (21,), "ba": (22,), "grad": (23, 24, 25)},
    lambda p: _bin(p.SCHL, [(1, 16, "lt_hs"), (16, 18, "hs"), (18, 20, "some_col"), (20, 21, "assoc"),
                            (21, 22, "ba"), (22, 25, "grad")]).where(p.AGEP >= 25),
    "educational attainment, pop 25+ (collapsed)")

B14007 = Control(
    "B14007", "person",
    {"nursery_k": (3, 4), "g1_4": (5, 6, 7, 8), "g5_8": (9, 10, 11, 12), "g9_12": (13, 14, 15, 16),
     "undergrad": (17,), "grad": (18,), "not_enrolled": (19,)},
    lambda p: _label([p.SCH == 1, p.SCHG.between(1, 2), p.SCHG.between(3, 6), p.SCHG.between(7, 10),
                      p.SCHG.between(11, 14), p.SCHG == 15, p.SCHG == 16],
                     ["not_enrolled", "nursery_k", "g1_4", "g5_8", "g9_12", "undergrad", "grad"], p.index)
    .where(p.AGEP >= 3),
    "school enrollment, pop 3+ (grades collapsed)")

_OCC = [(10, 3551, "mbsa"), (3601, 4656, "service"), (4700, 5941, "sales_office"), (6005, 7641, "nrcm"),
        (7700, 9761, "prod_trans")]
C24010 = Control(
    "C24010", "person",
    {f"{sx}_{o}": (ln + off,) for sx, off in (("m", 0), ("f", 36))
     for o, ln in (("mbsa", 3), ("service", 19), ("sales_office", 27), ("nrcm", 30), ("prod_trans", 34))},
    lambda p: _sex(p).str.cat(_bin(p.OCCP, _OCC), sep="_").where(p.ESR.isin([1, 2])),
    "sex x major occupation group, civilian employed 16+")

B26001 = Control("B26001", "gq", {"gq": (1,)}, lambda u: pd.Series("gq", index=u.index).where(u.is_gq),
                 "group-quarters population; tract only (BG split via 2020 PL P5)")

HHPOP = Control(
    "HHPOP", "hh", {"persons": ()}, lambda u: pd.Series("persons", index=u.index).where(~u.is_gq),
    "household population = B01001 total - GQ (derived); each household counts NP persons",
    count="NP", derived=True)

# household-size tables last: other household tables otherwise drift the size mix and lose persons
HOUSEHOLD_CONTROLS = [B19001, B25044, B25032, B11005, B25007, B08202, B25009, B11016]
PERSON_CONTROLS = [B01001, B03002, B23025, B23001, B15003, B14007, C24010]
GQ_CONTROLS = [B26001]
# Order matters: IPU fits the last-applied controls best. Households then GQ go last so unit counts
# (households per BG, GQ persons per BG) are pinned; person tables absorb the residual within ACS MOEs.
#
# ACS person weights and household weights are calibrated separately, so total population - GQ is
# usually a few % above what the household-size tables imply (e.g. -3% in Manhattan PUMA 04103).
# Default: trust household tables, persons land a few % low. control_set(match_persons=True) adds
# HHPOP to force person totals instead, at the cost of inflating household counts by a similar amount.
CONTROLS = PERSON_CONTROLS + HOUSEHOLD_CONTROLS + GQ_CONTROLS


def control_set(match_persons: bool = False) -> list[Control]:
    hh = HOUSEHOLD_CONTROLS + ([HHPOP] if match_persons else [])
    return PERSON_CONTROLS + hh + GQ_CONTROLS

# --------------------------------------------------------------------------- validation only (never fit)

B08301 = Control(
    "B08301", "person",
    {"car": (2,), "transit": (10,), "taxi": (16,), "bike": (18,), "walk": (19,), "other": (17, 20), "wfh": (21,)},
    lambda p: _label([p.JWTRNS == 1, p.JWTRNS.between(2, 6), p.JWTRNS == 7, p.JWTRNS == 9, p.JWTRNS == 10,
                      p.JWTRNS.isin([8, 12]), p.JWTRNS == 11],
                     ["car", "transit", "taxi", "bike", "walk", "other", "wfh"], p.index),
    "means of transportation to work, workers 16+")

VALIDATION = [B08301]

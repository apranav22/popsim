"""Human-readable names for control tables and their category codes (see controls.py for the codes)."""
from __future__ import annotations

TABLE_TITLES = {
    "B01001": "Sex × age",
    "B03002": "Race / Hispanic origin",
    "B08202": "Household size × workers",
    "B08301": "Commute mode (validation)",
    "B11005": "Children in household",
    "B11016": "Household type × size",
    "B14007": "School enrollment (age 3+)",
    "B15003": "Education (age 25+)",
    "B19001": "Household income",
    "B23001": "Sex × age × employment",
    "B23025": "Employment status (age 16+)",
    "B25007": "Tenure × householder age",
    "B25009": "Tenure × household size",
    "B25032": "Tenure × units in building",
    "B25044": "Tenure × vehicles",
    "B26001": "Group quarters population",
    "C24010": "Sex × occupation",
    "HHPOP": "Household population (derived)",
}

_SEX = {"m": "Male", "f": "Female"}
_TEN = {"o": "Owner", "r": "Renter"}
_FIXED = {
    "B03002": {"nh_white": "White (non-Hispanic)", "nh_black": "Black (non-Hispanic)", "nh_asian": "Asian (non-Hispanic)",
               "nh_other": "Other race (non-Hispanic)", "nh_two": "Two or more races (non-Hispanic)", "hisp": "Hispanic / Latino"},
    "B08301": {"car": "Car, truck or van", "transit": "Public transit", "taxi": "Taxi / ride-hail", "bike": "Bicycle",
               "walk": "Walked", "other": "Motorcycle / other", "wfh": "Worked from home"},
    "B11005": {"kids": "With children under 18", "no_kids": "No children under 18"},
    "B14007": {"nursery_k": "Nursery / kindergarten", "g1_4": "Grades 1–4", "g5_8": "Grades 5–8", "g9_12": "Grades 9–12",
               "undergrad": "College undergraduate", "grad": "Graduate / professional school", "not_enrolled": "Not enrolled"},
    "B15003": {"lt_hs": "Less than high school", "hs": "High school / GED", "some_col": "Some college, no degree",
               "assoc": "Associate's degree", "ba": "Bachelor's degree", "grad": "Graduate / professional degree"},
    "B19001": {"lt10k": "Under $10k", "10_25k": "$10k–25k", "25_35k": "$25k–35k", "35_50k": "$35k–50k",
               "50_75k": "$50k–75k", "75_100k": "$75k–100k", "100_150k": "$100k–150k", "150_200k": "$150k–200k",
               "200k_plus": "$200k+"},
    "B23025": {"emp": "Employed", "unemp": "Unemployed", "nilf": "Not in labor force"},
    "B26001": {"gq": "Group quarters residents"},
    "HHPOP": {"persons": "Persons in households"},
}
_STATUS = {"emp": "employed", "unemp": "unemployed", "nilf": "not in labor force"}
_UNITS = {"1det": "1-unit detached", "1att": "1-unit attached", "2": "2 units", "3_4": "3–4 units", "5_9": "5–9 units",
          "10_19": "10–19 units", "20_49": "20–49 units", "50p": "50+ units"}
_OCC = {"mbsa": "management, business, science & arts", "service": "service",
        "sales_office": "sales & office", "nrcm": "natural resources, construction & maintenance",
        "prod_trans": "production, transportation & moving"}


def _ages(code: str) -> str:
    """'25_29' -> '25–29', '85_p' / '85p' -> '85+'."""
    code = code.replace("_p", "p")
    if code.endswith("p"):
        return code[:-1] + "+"
    lo, hi = code.split("_")
    return f"{lo}–{hi}"


def _people(n: str, top: int) -> str:
    return f"{n}+ people" if int(n) >= top else ("1 person" if n == "1" else f"{n} people")


def category_label(table: str, cat: str) -> str:
    if table in _FIXED:
        return _FIXED[table].get(cat, cat)
    try:
        if table == "B01001":
            return f"{_SEX[cat[0]]} · {_ages(cat[1:])}"
        if table == "B23001":
            body, status = cat[1:].rsplit("_", 1)
            return f"{_SEX[cat[0]]} · {_ages(body)} · {_STATUS[status]}"
        if table == "C24010":
            sex, occ = cat.split("_", 1)
            return f"{_SEX[sex]} · {_OCC[occ]}"
        if table == "B11016":
            return f"{'Family' if cat[0] == 'f' else 'Non-family'} · {_people(cat[1:], 7)}"
        if table == "B25009":
            return f"{_TEN[cat[0]]} · {_people(cat[1:], 7)}"
        if table == "B25007":
            return f"{_TEN[cat[0]]} · householder {_ages(cat[1:])}"
        if table == "B25032":
            return f"{_TEN[cat[0]]} · {_UNITS[cat[1:]]}"
        if table == "B25044":
            v = int(cat[1:])
            return f"{_TEN[cat[0]]} · " + ("no vehicle" if v == 0 else "1 vehicle" if v == 1 else f"{v}+ vehicles" if v >= 5 else f"{v} vehicles")
        if table == "B08202":
            s, w = cat[1:].split("w")
            workers = "no workers" if w == "0" else "1 worker" if w == "1" else (f"{w}+ workers" if (w == "3" and s == "4") else f"{w} workers")
            return f"{_people(s, 4)} · {workers}"
    except (KeyError, ValueError, IndexError):
        pass
    return cat


def column_label(column: str) -> str:
    """'B25044:r0' -> 'Renter · no vehicle'."""
    table, cat = column.split(":", 1)
    return category_label(table, cat)


def table_label(table: str) -> str:
    """'B25044' -> 'B25044 · Tenure × vehicles'."""
    return f"{table} · {TABLE_TITLES[table]}" if table in TABLE_TITLES else table

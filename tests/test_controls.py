"""Check controls.py line numbers against the ACS table shells (skipped if data not fetched)."""
import pandas as pd
import pytest

from popsim import paths
from popsim.controls import CONTROLS, VALIDATION

SHELLS = paths.table_shells()
needs_shells = pytest.mark.skipif(not SHELLS.exists(), reason="run scripts/fetch_data.py --only acs first")

# (table, line) -> substring the published label must contain
SENTINELS = {
    ("B11016", 3): "2-person", ("B11016", 10): "1-person", ("B11016", 16): "7-or-more",
    ("B25009", 3): "1-person", ("B25009", 11): "1-person", ("B25009", 17): "7-or-more",
    ("B19001", 2): "Less than $10,000", ("B19001", 13): "$75,000 to $99,999", ("B19001", 17): "$200,000 or more",
    ("B25044", 3): "No vehicle", ("B25044", 10): "No vehicle", ("B25044", 15): "5 or more",
    ("B08202", 7): "No workers", ("B08202", 17): "3 workers", ("B08202", 22): "3 or more workers",
    ("B25032", 3): "1, detached", ("B25032", 10): "50 or more", ("B25032", 14): "1, detached", ("B25032", 23): "Boat",
    ("B11005", 2): "one or more people under 18", ("B11005", 11): "no people under 18",
    ("B25007", 3): "15 to 24", ("B25007", 11): "85 years", ("B25007", 13): "15 to 24", ("B25007", 21): "85 years",
    ("B01001", 3): "Under 5", ("B01001", 25): "85 years", ("B01001", 27): "Under 5", ("B01001", 49): "85 years",
    ("B03002", 3): "White alone", ("B03002", 9): "Two or more", ("B03002", 12): "Hispanic or Latino",
    ("B23025", 4): "Employed", ("B23025", 6): "Armed Forces", ("B23025", 7): "Not in labor force",
    ("B15003", 16): "12th grade", ("B15003", 17): "Regular high school", ("B15003", 25): "Doctorate",
    ("B14007", 3): "nursery", ("B14007", 16): "grade 12", ("B14007", 18): "Graduate", ("B14007", 19): "Not enrolled",
    ("C24010", 3): "Management, business, science", ("C24010", 34): "Production", ("C24010", 39): "Management, business, science",
    ("C24010", 70): "Production",
    ("B08301", 10): "Public transportation", ("B08301", 16): "Taxi", ("B08301", 21): "Worked from home",
}


@pytest.fixture(scope="module")
def shells():
    s = pd.read_csv(SHELLS, sep="|", dtype=str)
    s = s[s["Unique ID"].notna()].copy()
    s["line"] = s["Unique ID"].str.split("_").str[1].astype(int)
    return s.set_index(["Table ID", "line"]).Label


@needs_shells
def test_every_line_exists(shells):
    for c in CONTROLS + VALIDATION:
        for cat, lines in c.cats.items():
            for ln in lines:
                assert (c.table, ln) in shells.index, f"{c.table} line {ln} ({cat}) not in shells"


@needs_shells
def test_sentinel_labels(shells):
    for (t, ln), sub in SENTINELS.items():
        assert sub.lower() in shells[(t, ln)].lower(), f"{t}:{ln} is '{shells[(t, ln)]}', expected '{sub}'"


@needs_shells
def test_b23001_structure(shells):
    c = next(c for c in CONTROLS if c.table == "B23001")
    for cat, lines in c.cats.items():
        labels = [shells[("B23001", ln)] for ln in lines]
        want = {"emp": ("Employed", "Armed Forces"), "unemp": ("Unemployed",), "nilf": ("Not in labor force",)}[cat.rsplit("_", 1)[1]]
        assert all(any(w in lab for w in want) for lab in labels), (cat, labels)
        # walk up to the age-group header and check it matches the category's age band
        ln = lines[0] - 1
        while not shells[("B23001", ln)].strip().endswith(("years:", "over:")):
            ln -= 1
        lo = cat[1:].split("_")[0]
        assert shells[("B23001", ln)].strip().startswith(lo), (cat, shells[("B23001", ln)])
        sex_hdr = "Male:" if cat[0] == "m" else "Female:"
        assert shells[("B23001", 2 if cat[0] == "m" else 88)].strip() == sex_hdr
    assert len(c.cats) == 2 * 13 * 3


@needs_shells
def test_categories_do_not_overlap(shells):
    for c in CONTROLS + VALIDATION:
        seen = [ln for lines in c.cats.values() for ln in lines]
        assert len(seen) == len(set(seen)), f"{c.table} reuses a line across categories"


def test_every_category_has_a_readable_label():
    from popsim.controls import HHPOP
    from popsim.labels import TABLE_TITLES, category_label

    for c in CONTROLS + VALIDATION + [HHPOP]:
        assert c.table in TABLE_TITLES, c.table
        labels = [category_label(c.table, cat) for cat in c.cats]
        for cat, lab in zip(c.cats, labels):
            assert lab != cat and "_" not in lab, (c.table, cat, lab)
        assert len(set(labels)) == len(labels), f"{c.table} has duplicate labels"

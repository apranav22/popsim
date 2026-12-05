"""Where things live. Everything hangs off $POPSIM_DATA_DIR (default: <repo>/data)."""
from __future__ import annotations

import os
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]

STATE = "36"
NYC_COUNTIES = ("005", "047", "061", "081", "085")
BOROUGHS = {"005": "Bronx", "047": "Brooklyn", "061": "Manhattan", "081": "Queens", "085": "Staten Island"}
ACS_YEAR = 2024


def data_dir() -> Path:
    return Path(os.environ.get("POPSIM_DATA_DIR", REPO / "data"))


def raw() -> Path:
    return data_dir() / "raw"


def interim() -> Path:
    p = data_dir() / "interim"
    p.mkdir(parents=True, exist_ok=True)
    return p


def runs() -> Path:
    return data_dir() / "runs"


def acs_table(table: str) -> Path:
    return raw() / f"acs5_{ACS_YEAR}_tables" / f"{table}.csv"


def table_shells() -> Path:
    return raw() / f"acs5_{ACS_YEAR}_tables" / "_table_shells.txt"


def pums_zip(kind: str) -> Path:  # kind: "h" | "p"
    return raw() / "pums" / f"acs5_{ACS_YEAR}" / f"csv_{kind}ny.zip"


def tract_puma_rel() -> Path:
    return raw() / "geo" / "rel" / "2020_Census_Tract_to_2020_PUMA.txt"


def pl(level: str) -> Path:  # level: block | blockgroup | tract
    return raw() / "census2020_pl" / f"pl_{level}.csv"


def tiger(name: str) -> Path:  # name: bg | tract | puma20 | tabblock20
    return raw() / "geo" / "tiger2024" / f"tl_2024_{STATE}_{name}.zip"


def cb_tracts() -> Path:
    """Shoreline-clipped cartographic boundary tracts (for maps)."""
    return raw() / "geo" / "cb2024" / f"cb_2024_{STATE}_tract_500k.zip"


def subway_stations() -> Path:
    return raw() / "transit" / "mta_subway_stations.csv"


def lodes(name: str) -> Path:  # e.g. "ny_od_main_JT01_2024.csv.gz", "ny_xwalk.csv.gz"
    return raw() / "lodes8_2024" / name


REFERENCE = Path(__file__).resolve().parent / "reference"

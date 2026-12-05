#!/usr/bin/env python3
"""Fetch the raw inputs for the NYC synthetic population (tabDDPM seed + IPU controls).

Stdlib only -- runs on any Python >= 3.9 with no installs.

    python scripts/fetch_data.py                    # everything
    python scripts/fetch_data.py --only acs pl      # a subset of steps
    python scripts/fetch_data.py --dry-run          # check every URL resolves, print sizes
    python scripts/fetch_data.py --list             # show steps

Data goes to $POPSIM_DATA_DIR (default: ./data). Every file is written atomically
(.part -> rename) and recorded in data/raw/manifest.json with its source URL, sha256,
size and fetch time; files already in the manifest are skipped unless --force.

Optional env vars:
    SOCRATA_APP_TOKEN   NYC Open Data app token (avoids throttling; not required)

Notes on what is *derived* rather than mirrored byte-for-byte:
  * ACS tables come from the national table-based summary files (no API key needed,
    MOEs included). Those are 50-300 MB each, so they are streamed and filtered to
    NYC tracts + block groups on the fly; the manifest keeps the sha256 of the full
    national file so the extract is reproducible.
  * 2020 PL 94-171 is downloaded as the raw NY zip (kept) and P1/H1/P5 are parsed out
    to block / block group / tract CSVs for the five boroughs.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import hashlib
import io
import json
import os
import sys
import threading
import time
import urllib.error
import urllib.request
import zipfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

# --------------------------------------------------------------------------- config

STATE = "36"
NYC_COUNTIES = ("005", "047", "061", "081", "085")  # Bronx, Kings, New York, Queens, Richmond
NYC_POP_2020 = 8_804_190  # sanity check for the PL parse

ACS_YEAR = 2024          # ACS 2020-2024 5-year
LODES_YEAR = 2024        # LODES8; 2024 is published (2023 also available)
LODES_JOB_TYPES = ("JT00", "JT01")  # all jobs, primary jobs (JT01 = one job per worker -> better for persons)
TIGER_YEAR = 2024

ACS_TABLES = {
    # household controls
    "B11016": "household type x size",
    "B25009": "tenure x household size",
    "B19001": "household income",
    "B25044": "tenure x vehicles available",
    "B08202": "household size x workers (tract only)",
    "B25032": "tenure x units in structure",
    "B11005": "households with children",
    "B25007": "tenure x householder age",
    # person controls
    "B01001": "sex x age",
    "B03002": "race / Hispanic origin",
    "B23025": "employment status",
    "B23001": "sex x age x employment (tract only)",
    "B15003": "educational attainment",
    "B14007": "school enrollment",
    "C24010": "sex x occupation",
    "B26001": "group quarters population (tract only)",
    # validation only
    "B08301": "commute mode",
    "B08303": "commute time",
    "B08302": "departure time",
    "B08008": "works in/out of county of residence",
}

CMS_2024 = {  # NYC DOT Citywide Mobility Survey 2024, NYC Open Data ids
    "household": "5mb3-padx",
    "person": "i2im-iqtt",
    "day": "naav-ygga",
    "trip": "wgnh-qwsg",
    "vehicle": "qhkz-4dqm",
    "survey_zones": "sx7h-iavd",  # CMS zone geometries (home/trip ends are coded to these)
}

HOUSING_DB = {  # DCP Housing Database aggregates, NYC Open Data ids
    "by_tract2020": "nahe-je7c",
    "by_block2020": "8zyi-kxay",
}

CENSUS = "https://www2.census.gov"
LODES = "https://lehd.ces.census.gov/data/lodes/LODES8"
SOCRATA = "https://data.cityofnewyork.us/api/views/{id}/rows.csv?accessType=DOWNLOAD"
UA = "popsim-fetch/0.1 (python-urllib)"

# --------------------------------------------------------------------------- plumbing

_manifest_lock = threading.Lock()
_print_lock = threading.Lock()


def log(*a):
    with _print_lock:
        print(*a, flush=True)


class Manifest:
    def __init__(self, path: Path):
        self.path = path
        self.entries = json.loads(path.read_text()) if path.exists() else {}

    def has(self, rel: str, root: Path) -> bool:
        return rel in self.entries and (root / rel).exists()

    def record(self, rel: str, **info):
        with _manifest_lock:
            self.entries[rel] = {**info, "fetched_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")}
            tmp = self.path.with_suffix(".json.part")
            tmp.write_text(json.dumps(self.entries, indent=2, sort_keys=True))
            tmp.replace(self.path)


def _headers():
    h = {"User-Agent": UA}
    tok = os.environ.get("SOCRATA_APP_TOKEN")
    if tok:
        h["X-App-Token"] = tok
    return h


def open_url(url: str, method: str = "GET", tries: int = 4):
    """urlopen with exponential backoff on network errors / 5xx / 429."""
    for attempt in range(tries):
        try:
            req = urllib.request.Request(url, headers=_headers(), method=method)
            return urllib.request.urlopen(req, timeout=120)
        except urllib.error.HTTPError as e:
            if e.code not in (429, 500, 502, 503, 504) or attempt == tries - 1:
                raise
        except (urllib.error.URLError, TimeoutError, ConnectionError):
            if attempt == tries - 1:
                raise
        time.sleep(2 ** attempt * 3)


class HashingReader(io.RawIOBase):
    """Wraps a response so bytes are hashed/counted as they are consumed."""

    def __init__(self, resp):
        self.resp, self.sha, self.n = resp, hashlib.sha256(), 0

    def readable(self):
        return True

    def readinto(self, b):
        chunk = self.resp.read(len(b))
        self.sha.update(chunk)
        self.n += len(chunk)
        b[: len(chunk)] = chunk
        return len(chunk)


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


class Fetcher:
    def __init__(self, data_dir: Path, force: bool, dry_run: bool):
        self.raw = data_dir / "raw"
        self.raw.mkdir(parents=True, exist_ok=True)
        self.manifest = Manifest(self.raw / "manifest.json")
        self.force, self.dry_run = force, dry_run
        self.dry_bytes = 0

    def skip(self, rel: str) -> bool:
        if not self.force and self.manifest.has(rel, self.raw):
            log(f"  = {rel} (already fetched)")
            return True
        return False

    def probe(self, url: str, rel: str):
        try:
            with open_url(url, method="HEAD") as r:
                n = int(r.headers.get("Content-Length") or 0)
            self.dry_bytes += n
            log(f"  ok {n / 1e6:9.1f} MB  {rel}")
        except Exception as e:  # noqa: BLE001
            log(f"  !! FAILED {rel}: {e}  <- {url}")

    def download(self, url: str, rel: str, step: str, **extra) -> Path | None:
        """Mirror url to raw/rel byte-for-byte."""
        dest = self.raw / rel
        if self.dry_run:
            self.probe(url, rel)
            return None
        if self.skip(rel):
            return dest
        dest.parent.mkdir(parents=True, exist_ok=True)
        part = dest.with_name(dest.name + ".part")
        for attempt in range(3):
            try:
                with open_url(url) as r, part.open("wb") as f:
                    expected = r.headers.get("Content-Length")
                    src = HashingReader(r)
                    while chunk := src.read(1 << 20):
                        f.write(chunk)
                if expected and int(expected) != src.n:
                    raise IOError(f"truncated: got {src.n} of {expected} bytes")
                break
            except Exception as e:  # noqa: BLE001
                if attempt == 2:
                    part.unlink(missing_ok=True)
                    raise
                log(f"  ~ retry {rel}: {e}")
                time.sleep(5 * (attempt + 1))
        part.replace(dest)
        self.manifest.record(rel, step=step, url=url, sha256=src.sha.hexdigest(), bytes=src.n, **extra)
        log(f"  + {rel} ({src.n / 1e6:.1f} MB)")
        return dest


# --------------------------------------------------------------------------- steps

def step_pums(f: Fetcher):
    """ACS 2020-2024 5-year PUMS, NY household + person files (seed for tabDDPM / IPU).

    PUMA codes in this release are all 2020-vintage (single PUMA column)."""
    base = f"{CENSUS}/programs-surveys/acs/data/pums/{ACS_YEAR}/5-Year"
    d = f"pums/acs5_{ACS_YEAR}"
    for kind in ("h", "p"):
        f.download(f"{base}/csv_{kind}ny.zip", f"{d}/csv_{kind}ny.zip", "pums")
    dd = f"{CENSUS}/programs-surveys/acs/tech_docs/pums/data_dict"
    for ext in ("csv", "txt"):
        name = f"PUMS_Data_Dictionary_{ACS_YEAR - 4}-{ACS_YEAR}.{ext}"
        f.download(f"{dd}/{name}", f"{d}/{name}", "pums")


def _acs_one(f: Fetcher, table: str, desc: str):
    url = (f"{CENSUS}/programs-surveys/acs/summary_file/{ACS_YEAR}/table-based-SF/"
           f"data/5YRData/acsdt5y{ACS_YEAR}-{table.lower()}.dat")
    rel = f"acs5_{ACS_YEAR}_tables/{table}.csv"
    if f.dry_run:
        return f.probe(url, rel + "  (national; filtered on the fly)")
    if f.skip(rel):
        return
    prefixes = tuple(f"{sl}US{STATE}{c}" for sl in ("1400000", "1500000") for c in NYC_COUNTIES)
    dest = f.raw / rel
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    for attempt in range(3):
        try:
            counts = {"tract": 0, "block_group": 0}
            with open_url(url) as r, part.open("w", newline="") as out:
                src = HashingReader(r)
                text = io.TextIOWrapper(io.BufferedReader(src, 1 << 20), encoding="utf-8", newline="")
                rdr, w = csv.reader(text, delimiter="|"), csv.writer(out)
                w.writerow(next(rdr))
                for row in rdr:
                    if row[0].startswith(prefixes):
                        w.writerow(row)
                        counts["tract" if row[0][0:3] == "140" else "block_group"] += 1
            break
        except Exception as e:  # noqa: BLE001
            if attempt == 2:
                part.unlink(missing_ok=True)
                raise
            log(f"  ~ retry {table}: {e}")
            time.sleep(5 * (attempt + 1))
    part.replace(dest)
    levels = [k for k, v in counts.items() if v]
    f.manifest.record(rel, step="acs", url=url, source_sha256=src.sha.hexdigest(), source_bytes=src.n,
                      sha256=sha256_file(dest), table=table, description=desc, rows=counts, levels=levels,
                      note="NYC tracts (1400000) + block groups (1500000) filtered from national file")
    log(f"  + {rel}  tracts={counts['tract']} bgs={counts['block_group']}  ({desc})")


def step_acs(f: Fetcher, tables: dict[str, str] | None = None):
    """ACS 5-year detailed tables -> NYC tract + block-group CSVs (estimates + MOEs)."""
    tables = tables or ACS_TABLES
    doc = f"{CENSUS}/programs-surveys/acs/summary_file/{ACS_YEAR}/table-based-SF/documentation"
    f.download(f"{doc}/ACS{ACS_YEAR}5YR_Table_Shells.txt", f"acs5_{ACS_YEAR}_tables/_table_shells.txt", "acs")
    with ThreadPoolExecutor(max_workers=4) as ex:
        futs = {ex.submit(_acs_one, f, t, d): t for t, d in tables.items()}
        errors = []
        for fut in as_completed(futs):
            try:
                fut.result()
            except Exception as e:  # noqa: BLE001
                errors.append(futs[fut])
                log(f"  !! {futs[fut]} failed: {e}")
    if errors:
        raise RuntimeError(f"ACS tables failed: {errors}")


def step_pl(f: Fetcher):
    """2020 Census redistricting (PL 94-171) P1, H1, P5 for NYC blocks / block groups / tracts."""
    url = f"{CENSUS}/programs-surveys/decennial/2020/data/01-Redistricting_File--PL_94-171/New_York/ny2020.pl.zip"
    d = "census2020_pl"
    zpath = f.download(url, f"{d}/ny2020.pl.zip", "pl")
    if f.dry_run:
        return
    outs = {"750": "pl_block.csv", "150": "pl_blockgroup.csv", "140": "pl_tract.csv"}
    if not f.force and all(f.manifest.has(f"{d}/{o}", f.raw) for o in outs.values()):
        log("  = PL extracts (already parsed)")
        return

    def cols(prefix, n):
        return [f"{prefix}{i:04d}" for i in range(1, n + 1)]

    p1, h1, p5 = cols("P001", 71), cols("H001", 3), cols("P005", 10)
    header = ["GEOID", "SUMLEV", *p1, *h1, *p5]
    nyc = tuple(STATE + c for c in NYC_COUNTIES)

    with zipfile.ZipFile(zpath) as z:
        def lines(name):  # geo header contains latin-1 place names
            return csv.reader(io.TextIOWrapper(z.open(name), encoding="latin-1", newline=""), delimiter="|")

        # geo header: [2]=SUMLEV, [7]=LOGRECNO, [9]=GEOCODE (state+county+...)
        keep = {}
        for g in lines("nygeo2020.pl"):
            if g[2] in outs and g[9].startswith(nyc):
                keep[g[7]] = (g[2], g[9])

        writers, files = {}, {}
        for sl, name in outs.items():
            files[sl] = (f.raw / d / name).with_suffix(".csv.part").open("w", newline="")
            writers[sl] = csv.writer(files[sl])
            writers[sl].writerow(header)
        block_pop = 0
        # segment files share row order; header = FILEID,STUSAB,CHARITER,CIFSN,LOGRECNO
        for s1, s2, s3 in zip(lines("ny000012020.pl"), lines("ny000022020.pl"), lines("ny000032020.pl")):
            if not (s1[4] == s2[4] == s3[4]):
                raise ValueError(f"LOGRECNO mismatch across PL segments: {s1[4]} {s2[4]} {s3[4]}")
            if s1[4] not in keep:
                continue
            sl, geoid = keep[s1[4]]
            # seg1: 5 hdr + P1(71) + P2(73); seg2: 5 hdr + P3(71) + P4(73) + H1(3); seg3: 5 hdr + P5(10)
            writers[sl].writerow([geoid, sl, *s1[5:76], *s2[149:152], *s3[5:15]])
            if sl == "750":
                block_pop += int(s1[5])
        for fh in files.values():
            fh.close()

    if block_pop != NYC_POP_2020:
        raise ValueError(f"PL parse sanity check failed: NYC block pop {block_pop} != {NYC_POP_2020}")
    for sl, name in outs.items():
        p = f.raw / d / name
        p.with_suffix(".csv.part").replace(p)
        f.manifest.record(f"{d}/{name}", step="pl", url=url, sha256=sha256_file(p),
                          note=f"SUMLEV {sl}, NYC only; P1/H1/P5 parsed from ny2020.pl.zip")
    log(f"  + PL extracts (block pop sum {block_pop:,} matches 2020 NYC total)")


def step_geo(f: Fetcher):
    """Relationship files + TIGER shapefiles (block, block group, tract, 2020 PUMA) for NY."""
    rel = f"{CENSUS}/geo/docs/maps-data/data/rel2020"
    f.download(f"{rel}/2020_Census_Tract_to_2020_PUMA.txt", "geo/rel/2020_Census_Tract_to_2020_PUMA.txt", "geo")
    t = f"{CENSUS}/geo/tiger/TIGER{TIGER_YEAR}"
    for sub, name in [("BG", "bg"), ("TRACT", "tract"), ("PUMA20", "puma20"), ("TABBLOCK20", "tabblock20")]:
        fn = f"tl_{TIGER_YEAR}_{STATE}_{name}.zip"
        f.download(f"{t}/{sub}/{fn}", f"geo/tiger{TIGER_YEAR}/{fn}", "geo")
    # cartographic boundary tracts: clipped to the shoreline, for maps (TIGER tracts extend into the water)
    fn = f"cb_{TIGER_YEAR}_{STATE}_tract_500k.zip"
    f.download(f"{CENSUS}/geo/tiger/GENZ{TIGER_YEAR}/shp/{fn}", f"geo/cb{TIGER_YEAR}/{fn}", "geo")


def step_lodes(f: Fetcher):
    """LODES8: RAC (home block), WAC (work block), OD main (NY->NY), OD aux (out-of-state -> NY), xwalk."""
    st, y, d = "ny", LODES_YEAR, f"lodes8_{LODES_YEAR}"
    for jt in LODES_JOB_TYPES:
        for part in ("main", "aux"):
            fn = f"{st}_od_{part}_{jt}_{y}.csv.gz"
            f.download(f"{LODES}/{st}/od/{fn}", f"{d}/{fn}", "lodes", job_type=jt)
        for kind in ("rac", "wac"):
            fn = f"{st}_{kind}_S000_{jt}_{y}.csv.gz"
            f.download(f"{LODES}/{st}/{kind}/{fn}", f"{d}/{fn}", "lodes", job_type=jt)
    f.download(f"{LODES}/{st}/{st}_xwalk.csv.gz", f"{d}/{st}_xwalk.csv.gz", "lodes")


def step_cms(f: Fetcher):
    """NYC DOT Citywide Mobility Survey 2024 (household/person/day/trip/vehicle + zone geometries)."""
    for name, ds in CMS_2024.items():
        f.download(SOCRATA.format(id=ds), f"cms2024/{name}.csv", "cms", dataset_id=ds)


def step_housing(f: Fetcher):
    """DCP Housing Database: net unit change since 2020, by 2020 tract and 2020 block."""
    for name, ds in HOUSING_DB.items():
        f.download(SOCRATA.format(id=ds), f"housing_db/{name}.csv", "housing", dataset_id=ds)


def step_transit(f: Fetcher):
    """MTA subway + Staten Island Railway stations (data.ny.gov 39hk-dx4f), for transit-access counterfactuals."""
    url = "https://data.ny.gov/api/views/39hk-dx4f/rows.csv?accessType=DOWNLOAD"
    f.download(url, "transit/mta_subway_stations.csv", "transit", dataset_id="39hk-dx4f")


STEPS = {
    "pums": step_pums,
    "acs": step_acs,
    "pl": step_pl,
    "geo": step_geo,
    "lodes": step_lodes,
    "cms": step_cms,
    "housing": step_housing,
    "transit": step_transit,
}

# --------------------------------------------------------------------------- main


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data-dir", type=Path, default=Path(os.environ.get("POPSIM_DATA_DIR", "data")))
    ap.add_argument("--only", nargs="+", choices=list(STEPS), help="run only these steps")
    ap.add_argument("--acs-tables", help="comma-separated subset of ACS tables (default: all configured)")
    ap.add_argument("--force", action="store_true", help="re-download even if in manifest")
    ap.add_argument("--dry-run", action="store_true", help="HEAD every URL and report sizes; download nothing")
    ap.add_argument("--list", action="store_true", help="list steps and exit")
    a = ap.parse_args(argv)

    if a.list:
        for k, fn in STEPS.items():
            print(f"{k:8s} {fn.__doc__.splitlines()[0]}")
        return 0

    f = Fetcher(a.data_dir, a.force, a.dry_run)
    failed = []
    for name in a.only or STEPS:
        log(f"[{name}] {STEPS[name].__doc__.splitlines()[0]}")
        try:
            if name == "acs" and a.acs_tables:
                sel = [t.strip().upper() for t in a.acs_tables.split(",")]
                STEPS[name](f, {t: ACS_TABLES.get(t, "") for t in sel})
            else:
                STEPS[name](f)
        except Exception as e:  # noqa: BLE001  keep going; report at end
            failed.append(name)
            log(f"  !! step {name} failed: {e}")
    if a.dry_run:
        log(f"\nTotal transfer: {f.dry_bytes / 1e9:.2f} GB (ACS counted at national size; only NYC rows are stored)")
    if failed:
        log(f"\nFAILED steps: {failed}  (re-run; finished files are skipped)")
        return 1
    log(f"\nDone. Manifest: {f.manifest.path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

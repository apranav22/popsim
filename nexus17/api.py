import csv
import io
import json
import math
from typing import Optional
from urllib.parse import urlencode
from urllib.request import urlopen

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

app = FastAPI(title="Nexus17")
from policy_catalog import router as policies_router

app.include_router(policies_router)
ROUTES = ("mobile", "fax", "center", "cbo", "mail")
FLAGS = ("application", "interview", "docs_required", "proof_ready", *ROUTES, "decision_received")
MINUTES = ("available_minutes", "visit_minutes")
TEXT = ("id", "borough", "age_band", "source")
FEED = "https://data.cityofnewyork.us/resource/erm2-nwe9.json"


def combine(values, alternative=False):
    if alternative in values:
        return alternative
    return None if None in values else not alternative


class GraphExample(BaseModel):
    values: tuple[Optional[bool], Optional[bool], Optional[bool]]
    alternative: bool


@app.post("/api/graph-example")
def graph_example(example: GraphExample):
    application, check_a, check_b = example.values
    route = combine([check_a, check_b], example.alternative)
    return {"route": route, "status": combine([application, route])}


def trace(row):
    available, required = (row.get(key) for key in MINUTES)
    time_ok = None if None in (available, required) else available >= required
    routes = {key: row.get(key) for key in ROUTES}
    routes["center"] = combine([routes["center"], time_ok])
    proof = combine([row.get("proof_ready"), combine(list(routes.values()), True)])
    required_docs = row.get("docs_required")
    documents = True if required_docs is False else proof if required_docs is True or proof is True else None
    steps = {"Application filed": row.get("application"), "Interview completed": row.get("interview"),
             "Requested proof deliverable": documents, "Agency notice received": row.get("decision_received")}
    blockers = [key for key, value in steps.items() if value is False]
    earliest_open = next((key for key, value in steps.items() if value is not True), None)
    exact_first = earliest_open if earliest_open in blockers else None
    return dict(status=combine(list(steps.values())), steps=steps, routes=routes, time_ok=time_ok,
                exact_first=exact_first, first=next(iter(blockers), None), blockers=blockers)


def validate(row, csv_mode=False):
    if not isinstance(row, dict) or set(row) - set(TEXT + FLAGS + MINUTES):
        raise ValueError("Unexpected field. See the import contract.")
    if not all(isinstance(row.get(key), str) and row[key].strip() for key in ("id", "source")):
        raise ValueError("id and source must be nonempty text.")
    clean = {}
    for key, value in row.items():
        if value is None or value == "":
            continue
        if key in FLAGS:
            if csv_mode:
                value = {"true": True, "false": False, "unknown": None}.get(value.lower(), "invalid")
            if value is not None and type(value) is not bool:
                raise ValueError(f"{key} requires true, false or null.")
        elif key in MINUTES:
            if csv_mode:
                value = float(value)
            if type(value) not in (float, int) or not math.isfinite(value) or value < 0:
                raise ValueError(f"{key} requires nonnegative finite minutes.")
        elif not isinstance(value, str):
            raise ValueError(f"{key} requires text.")
        clean[key] = value
    return clean


class Upload(BaseModel):
    format: str
    content: str


@app.post("/api/import")
def ingest(upload: Upload):
    try:
        if upload.format == "csv":
            reader = csv.DictReader(io.StringIO(upload.content.lstrip("\ufeff")), strict=True)
            if not reader.fieldnames or len(set(reader.fieldnames)) != len(reader.fieldnames):
                raise ValueError("Missing or duplicate CSV headers.")
            rows = list(reader)
        elif upload.format == "json":
            rows = json.loads(upload.content)
        else:
            raise ValueError("Select a CSV or JSON file.")
        if not isinstance(rows, list) or not rows:
            raise ValueError("Expected a nonempty array of records.")
        result = [validate(row, upload.format == "csv") for row in rows]
        if len({row["id"] for row in result}) != len(rows):
            raise ValueError("Duplicate case ID.")
        return result
    except (ValueError, csv.Error, AttributeError) as error:
        raise HTTPException(422, str(error))


class Scenario(BaseModel):
    record: dict
    patch: dict = {}


@app.post("/api/simulate")
def simulate(data: Scenario):
    try:
        if set(data.patch) - set(FLAGS + MINUTES):
            raise ValueError("Unsupported scenario change.")
        baseline = validate(data.record)
        changed = validate({**baseline, **data.patch})
        return dict(baseline=trace(baseline), scenario=trace(changed), patch=data.patch)
    except ValueError as error:
        raise HTTPException(422, str(error))


@app.get("/api/reports")
def reports():
    query = urlencode({"$select": "unique_key,created_date,complaint_type,borough,agency",
                       "$order": "created_date DESC,unique_key DESC", "$limit": 8})
    try:
        with urlopen(FEED + "?" + query, timeout=5) as response:
            rows = json.load(response)
        if not isinstance(rows, list) or any("unique_key" not in row for row in rows):
            raise ValueError("Unexpected response")
        return {"mode": "Latest API response", "rows": rows}
    except (OSError, ValueError):
        return {"mode": "Offline • verified sample retrieved 5 Dec 2026", "rows": [
            dict(unique_key="71351700", created_date="2026-12-04T02:05:08", complaint_type="Heat/Hot Water", borough="MANHATTAN", agency="HPD"),
            dict(unique_key="71347307", created_date="2026-12-04T02:04:35", complaint_type="Water Leak", borough="BRONX", agency="HPD")]}


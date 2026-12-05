import hashlib
import html
import json
import re
from urllib.parse import urlencode
from urllib.request import urlopen

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from typing import Literal

router = APIRouter()
SOURCE = "https://data.cityofnewyork.us/resource/kvhd-5fmu.json"
CHANNELS = {"Online": "online", "Mail": "by_mail", "In person": "in_person", "Phone": "by_phone"}
# A route counts as language-supported only when its own instructions say so. Mirrored in policyGraph.ts.
LANGUAGE_SUPPORT = re.compile(r"\b(?:\d+\s+languages|interpret\w*|translat\w*|(?:other|multiple|many) languages|"
                              r"in your (?:preferred |own )?language)\b", re.I)
ENGLISH = "English"  # household fact; Blocked = limited-English household (PopSim access_v2, ACS LNGI 2)


def plain(value):
    if not value or value == "NULL":
        return ""
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", value)).split())


def compile_program(row):
    program_id = row["unique_id_number"]
    nodes = []
    channels = {}
    for name, suffix in CHANNELS.items():
        field = "how_to_apply_or_enroll_" + suffix
        instructions = plain(row.get(field))
        if instructions:
            channels[name] = instructions
            nodes.append(dict(key=name, field=field, evidence=instructions,
                              language=bool(LANGUAGE_SUPPORT.search(instructions))))
    proof = plain(row.get("required_documents_summary"))
    mandatory = re.search(r"\b(?:you (?:must|need to) (?:provide|submit|bring)|you (?:will need|need) (?:to provide |to submit )?(?:proof|documents))\b", proof, re.I)
    checks = []
    if mandatory:
        checks.append(dict(key="Documents ready", field="required_documents_summary", evidence=proof))
    graph = dict(op="all", checks=checks, routes=dict(op="any", checks=nodes),
                 unresolved=bool(proof and not mandatory))
    revision = hashlib.sha256(json.dumps(row, sort_keys=True).encode()).hexdigest()[:16]
    return dict(id=program_id, name=plain(row["program_name"]), alias=plain(row.get("program_acronym")),
                category=plain(row.get("program_category")), agency=plain(row.get("government_agency")),
                summary=plain(row.get("plain_language_program_name")), updated=row.get("updated_at", "")[:10],
                channels=channels, graph=graph, revision=revision, proof=proof)


@router.get("/api/policies")
def fetch_policies():
    rows = []
    try:
        while True:
            query = urlencode({"$order": "unique_id_number", "$limit": 500, "$offset": len(rows)})
            with urlopen(SOURCE + "?" + query, timeout=12) as response:
                page = json.load(response)
            if not isinstance(page, list):
                raise ValueError("Unexpected response")
            rows.extend(page)
            if len(page) < 500:
                break
        if not rows or len({row["unique_id_number"] for row in rows}) != len(rows):
            raise ValueError("Invalid program identifiers")
        return [compile_program(row) for row in rows]
    except (OSError, TypeError, ValueError, KeyError) as error:
        raise HTTPException(503, "NYC directory unavailable") from error


class Inspection(BaseModel):
    record: dict
    facts: dict[str, Literal["Available", "Blocked", "Unknown"]]
    language: bool = False  # English-only routes need facts["English"] (same rule as policyGraph.evaluate)


@router.post("/api/inspect-policy")
def inspect_policy(request: Inspection):
    if not all(isinstance(request.record.get(key), str) and request.record[key].strip()
               for key in ("unique_id_number", "program_name")):
        raise HTTPException(422, "The NYC record needs unique_id_number and program_name.")
    try:
        program = compile_program(request.record)
    except (TypeError, AttributeError, ValueError) as error:
        raise HTTPException(422, "Invalid NYC source fields") from error
    graph = program["graph"]
    english = request.facts.get(ENGLISH, "Unknown")
    branches = {}
    for node in graph["routes"]["checks"]:
        reach = request.facts.get(node["key"], "Unknown")
        if request.language and not node["language"]:
            reach = "Blocked" if "Blocked" in (reach, english) else "Unknown" if "Unknown" in (reach, english) else "Available"
        branches[node["key"]] = reach
    routes = list(branches.values())
    route = "Available" if "Available" in routes else "Blocked" if routes and all(value == "Blocked" for value in routes) else "Unknown"
    stages = {node["key"]: request.facts.get(node["key"], "Unknown") for node in graph["checks"]}
    if graph["unresolved"]:
        stages["Document requirement needs review"] = "Unknown"
    stages["Reach an application route"] = route
    blockers = [name for name, value in stages.items() if value == "Blocked"]
    first_open = next((key for key in stages if stages[key] != "Available"), None)
    return dict(program=program, branches=branches, stages=stages, blockers=blockers,
                first=first_open if first_open in blockers else None,
                status="Blocked" if blockers else "Unknown" if first_open else "Available")

#!/usr/bin/env python3
"""Build popsim/reference/ibx_stations.csv + ibx_alignment.geojson (run once; outputs are committed).

Station list, order, entrances and connections: MTA IBX site https://ibx.mta.info/map (18 stations,
read 2026-12-05). Exact coordinates are not published, so each station is placed where the IBX
right-of-way (OpenStreetMap: LIRR Bay Ridge Branch + Fremont track) crosses the street MTA names
for its entrance. Expect ~100-200 m precision; entrances are "subject to change" per MTA.

    python scripts/build_ibx_reference.py --rail rail.json --streets streets.json
    (rail.json / streets.json: Overpass API responses; queries in OVERPASS_* below)
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import geopandas as gpd
import pandas as pd
from shapely.geometry import LineString, MultiPoint, Point
from shapely.ops import nearest_points, unary_union

REF = Path(__file__).resolve().parents[1] / "popsim" / "reference"
BBOX = "40.60,-74.05,40.76,-73.84"
OVERPASS_RAIL = f'[out:json][timeout:90];way["railway"~"rail|disused|abandoned"]["name"~"Bay Ridge|Fremont"]({BBOX});out geom;'
OVERPASS_STREETS = (f'[out:json][timeout:120];way["railway"="rail"]["name"~"Bay Ridge Branch|Fremont"]({BBOX})->.r;'
                    'way(around.r:60)["highway"]["name"~"^(<street names below>)$"];out geom;')

# (MTA station name, OSM street it is placed on, borough, connections listed by MTA)
STATIONS = [
    ("Brooklyn Army Terminal", "west end of line", "Brooklyn", "59 St (N R)"),
    ("4 Av", "4th Avenue", "Brooklyn", "59 St (N R), Bay Ridge Av (R)"),
    ("8 Av", "8th Avenue", "Brooklyn", "8 Av (N), Fort Hamilton Pkwy (N)"),
    ("New Utrecht Av", "New Utrecht Avenue", "Brooklyn", "62 St/New Utrecht Av (D N)"),
    ("McDonald Av", "McDonald Avenue", "Brooklyn", "Avenue I (F), 18 Av (F)"),
    ("E 16 St", "East 16th Street", "Brooklyn", "Avenue H (Q), Avenue J (Q), Newkirk Plaza (B Q)"),
    ("Flatbush-Nostrand Avs", "Nostrand Avenue", "Brooklyn", "Flatbush Av-Brooklyn College (2 5)"),
    ("Utica Av", "Utica Avenue", "Brooklyn", ""),
    ("Remsen Av", "Remsen Avenue", "Brooklyn", ""),
    ("Linden Blvd", "New Lots Avenue", "Brooklyn", "New Lots Av (L)"),  # MTA: entrance near Van Sinderen & New Lots Avs
    ("Livonia Av", "Livonia Avenue", "Brooklyn", "Livonia Av (L), Junius St (3)"),
    ("Atlantic Av", "Atlantic Avenue", "Brooklyn", "Atlantic Av (L), Broadway Junction (A C J Z L), LIRR East New York"),
    ("Wilson Av", "Wilson Avenue", "Brooklyn", "Wilson Av (L)"),
    ("Myrtle Av", "Myrtle Avenue", "Queens", ""),
    ("Metropolitan Av", "Metropolitan Avenue", "Queens", "Middle Village-Metropolitan Av (M)"),
    ("Eliot Av", "Eliot Avenue", "Queens", ""),
    ("Grand Av", "Grand Avenue", "Queens", ""),
    ("Roosevelt Av", "Roosevelt Avenue", "Queens", "Jackson Hts-Roosevelt Av (E F M R), 74 St-Broadway (7), 69 St (7), LIRR Woodside"),
]


def lines(path: Path, keep) -> gpd.GeoDataFrame:
    els = [e for e in json.loads(path.read_text())["elements"] if e.get("geometry") and keep(e.get("tags", {}))]
    return gpd.GeoDataFrame([{**e["tags"], "osm_id": e["id"]} for e in els],
                            geometry=[LineString([(p["lon"], p["lat"]) for p in e["geometry"]]) for e in els],
                            crs=4326).to_crs(2263)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--rail", type=Path, required=True)
    ap.add_argument("--streets", type=Path, required=True)
    ap.add_argument("--subway", type=Path, help="MTA subway stations CSV (data.ny.gov 39hk-dx4f) for a sanity check")
    a = ap.parse_args()

    rail = lines(a.rail, lambda t: t.get("railway") == "rail" and t.get("service") != "yard")
    track = unary_union(rail.geometry)
    streets = lines(a.streets, lambda t: "highway" in t)
    rows = []
    for order, (name, street, boro, conn) in enumerate(STATIONS, 1):
        s = unary_union(streets[streets.name == street].geometry)
        hit = track.intersection(s)
        pts = [g for g in getattr(hit, "geoms", [hit]) if not g.is_empty]
        if name == "Brooklyn Army Terminal":
            # western terminus: the mainline ends where the waterfront yard begins (yard tracks excluded above)
            coords = [c for g in getattr(track, "geoms", [track]) for c in g.coords]
            p = Point(min(coords, key=lambda c: c[0]))
        elif not pts:  # street meets the line without crossing it (e.g. under/over-pass): nearest track point
            p = nearest_points(track, s)[0]
        else:
            p = MultiPoint([q.centroid for q in pts]).centroid
        ll = gpd.GeoSeries([p], crs=2263).to_crs(4326).iloc[0]
        rows.append(dict(order=order, station=name, borough=boro, placed_on=street, connections=conn,
                         lat=round(ll.y, 6), lon=round(ll.x, 6), crossings=len(pts)))
    st = pd.DataFrame(rows)

    if a.subway:  # how far is each placed station from the nearest existing subway station?
        sub = pd.read_csv(a.subway)
        sg = gpd.GeoSeries(gpd.points_from_xy(sub.gtfs_longitude, sub.gtfs_latitude), crs=4326).to_crs(2263)
        ig = gpd.GeoSeries(gpd.points_from_xy(st.lon, st.lat), crs=4326).to_crs(2263)
        d = [sg.distance(g) for g in ig]
        st["nearest_subway"] = [sub.stop_name.iloc[x.idxmin()] for x in d]
        st["nearest_subway_m"] = [round(x.min() * 0.3048) for x in d]
        print(st[["order", "station", "placed_on", "crossings", "connections", "nearest_subway", "nearest_subway_m"]].to_string(index=False))

    REF.mkdir(parents=True, exist_ok=True)
    st.drop(columns=[c for c in ("nearest_subway", "nearest_subway_m") if c in st]).to_csv(REF / "ibx_stations.csv", index=False)
    align = gpd.GeoDataFrame({"name": ["IBX right-of-way (OSM Bay Ridge Branch + Fremont track)"]},
                             geometry=[track.simplify(20)], crs=2263).to_crs(4326)
    (REF / "ibx_alignment.geojson").write_text(align.to_json(drop_id=True))
    print(f"-> {REF}")


if __name__ == "__main__":
    main()

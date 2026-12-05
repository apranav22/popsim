# popsim
NYC based synthetic population sim for downstream inference

## Fetching data

Stdlib-only Python (3.9+), no installs needed:

```bash
python scripts/fetch_data.py --dry-run          # check all sources resolve (~2.6 GB transfer)
python scripts/fetch_data.py                    # fetch everything into ./data/raw
POPSIM_DATA_DIR=/mnt/big/popsim python scripts/fetch_data.py --only acs pl
```

Re-runs skip anything already in `data/raw/manifest.json` (source URL, sha256, size, fetch time).
Optional: `SOCRATA_APP_TOKEN` for NYC Open Data.

## IPU baseline

```bash
pip install -r requirements.txt
python -m popsim.run --run-id baseline --workers 16            # all 55 NYC PUMAs (~40s on 6 cores)
python -m popsim.run --run-id smoke --pumas 04103 04204        # quick check
pytest -q                                                       # IPU math + ACS line-number checks
```

Multi-level IPU per PUMA: weights live at block group; BG-published ACS tables are balanced per
BG, tract-only tables (B08202, B23001) per tract, tract GQ (B26001) is split to BGs with 2020 PL
P5 shares. Then truncate-replicate-sample integerization. Control definitions (ACS lines <-> PUMS
recodes, collapsed categories, order) are in `popsim/controls.py`.

Outputs in `$POPSIM_DATA_DIR/runs/<run-id>/`: `households.parquet`, `persons.parquet`
(join back to full PUMS on `SERIALNO` + `SPORDER`), `fit.parquet` (every zone × category: ACS
estimate, MOE, weighted, synthetic), `metrics.csv`, `summary.json`, `progress.json`, `run.log`.
Re-running the same `--run-id` resumes from finished PUMAs.

ACS person and household weights are calibrated separately, so total population − GQ runs ~2–3%
above what the household-size tables imply. Default keeps household tables exact (persons land
~2% low); `--match-persons` forces person totals instead and inflates household counts.

## Dashboard

```bash
streamlit run dashboard/app.py                                  # on the server
ssh -L 8501:localhost:8501 <server>                             # on your laptop, then open http://localhost:8501
```

Progress (live while a run is going), fit by table / level with % of cells inside the ACS 90% MOE,
BG/tract maps (population, fit error, category shares, synthetic − ACS), and the synthetic population.

## Feeding Nexus17

```bash
python -m popsim.export_nexus17 --run baseline                    # -> data/exports/nexus17/baseline/
python -m popsim.export_nexus17 --run baseline --borough Bronx --directory-n 5000 --snap-n 500
```

- `directory_population.json` -> Nexus17 Directory, pick a program, **Import population JSON**
- `snap_cases.csv` -> `?view=snap`, **Import CSV / JSON** (same columns as `nexus17/public/fixture.csv`)
- `profile_summary.csv` -> access profile over the whole synthetic population by borough; `sample_attributes.csv` -> PUMS attributes per exported id

Routes are set only where ACS PUMS gives direct evidence (internet/devices -> Online, telephone -> Phone,
independent-living difficulty -> In person/center blocked); everything else stays Unknown. Rules (`access_v1`)
are documented in `popsim/export_nexus17.py`. Samples are simple random samples, so each row stands for a
fixed number of households (stated in the export's README).

## IBX counterfactual

```bash
python scripts/fetch_data.py --only transit geo                 # MTA subway stations, shoreline-clipped tracts
python -m popsim.ibx --run baseline                             # -> nexus17/public/popsim/ibx_benefits.json, data/exports/ibx/
```

Adds MTA's 18 planned IBX stations (`popsim/reference/ibx_stations.csv`, placed on the right-of-way at each
station's street; `scripts/build_ibx_reference.py`) to today's subway/SIR stations and measures which synthetic
households gain a station within walking distance and who they are. Straight-line catchments, 2020 block shares
within block groups; an accessibility counterfactual, not a ridership forecast.

## SNAP gap (SDG 2)

```bash
python scripts/fetch_data.py --only acs --acs-tables B22010     # ACS SNAP receipt, for validation
python -m popsim.snap --run baseline                            # -> nexus17/public/popsim/snap_gap.json
```

Synthetic households income-screened for SNAP but not receiving it, by tract, with access barriers. SNAP receipt
is not an IPU control; it validates against ACS B22010 at -1.3% citywide, r = 0.94 across tracts.

## Draw your own route

```bash
python -m popsim.route --run baseline                           # -> nexus17/public/popsim/route_builder.json (~2.3 MB, ~0.8 MB gzipped)
```

Citywide version of the IBX ingredients for Nexus17's route builder (`/?view=route`): every populated or employed 2020
block with its centroid in the map frame, its distance to today's subway/SIR, and block-group PopSim attribute totals.
The browser measures walk distance to stations the analyst places (or the IBX preset), so any alignment can be tested.
Same method and limits as the IBX counterfactual; `tests/test_route.py` checks that the IBX preset reproduces `popsim.ibx`.

## Nexus17

Explore how NYC program rules and application routes interact with synthetic household evidence. Start with the [agent and architecture guide](nexus17/AGENTS.md) or the [local setup and SNAP import contract](nexus17/README.md).

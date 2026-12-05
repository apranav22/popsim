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

## Nexus17

Explore how NYC program rules and application routes interact with synthetic household evidence. Start with the [agent and architecture guide](nexus17/AGENTS.md) or the [local setup and SNAP import contract](nexus17/README.md).

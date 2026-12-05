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

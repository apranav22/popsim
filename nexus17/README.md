# Nexus17
From this directory run the following in separate terminals:
```sh
python3 -m venv venv
./venv/bin/pip install -r requirements.txt
./venv/bin/python -m uvicorn api:app --port 8017
```
```sh
npm ci
npm run start
```
Open http://127.0.0.1:5187. Run `./venv/bin/python -m unittest -v` and `npm run build` for checks.

## Import contract
POST /api/import accepts format (csv or json) and content (file text). JSON contains a flat array. See public/fixture.csv for every supported column. Supply unique string id and descriptive source per case, such as a dated interview or labeled fixture. Optional borough and age_band group records. JSON flags use booleans/null; CSV uses true/false/unknown or blank. Missing fields are unknown. Numeric available_minutes and visit_minutes describe a single center visit including travel. Both must be finite and nonnegative.

## Reading the graph
POST /api/simulate accepts record and optional patch. Model order is filing, interview, requested proof delivery, and agency decision notice. This is an analysis order; documents can arrive before interview. A feasible route measures ability to deliver ready evidence, not confirmed agency receipt. False indicates a modeled blocker in that case. All mandatory stages must pass. A single working proof route suffices, and a household with no requested proof skips delivery. Unknown requirements remain unknown unless delivery could pass either way. Center budget and required visit duration come from case inputs, with no assumed citywide waiting time.

first is the earliest known blocked stage. exact_first is populated only when every preceding stage passes. blockers includes every failed mandatory stage, including later constraints. routes gives each alternative's status. Decision receipt includes both approval and denial. Counterfactuals replace explicit fields for one run while preserving the baseline.

## Sources checked 2026-12-05
[HRA application FAQ](https://www.nyc.gov/site/hra/help/snap-application-frequently-asked-questions.page) documents filing, interview, requested proof channels and agency response. [ACCESS NYC screening](https://access.nyc.gov/eligibility/) identifies potential programs. HRA determines eligibility. Only SDG 2 has a service graph.

[311 metadata](https://data.cityofnewyork.us/api/views/erm2-nwe9) identifies the 2020-to-present dataset. The app queries its resource endpoint ordered by creation date and key. Retrieval succeeded on 2026-12-05 with eight rows dated 2026-12-04. A network failure displays two dated, verified sample records. These are reported service requests; the simulation does not use them to assign individual barriers.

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

## PopSim counterfactual map
After **Run access scenario** in the Directory, a map section evaluates every PopSim synthetic household
(3.33M, by 2020 census tract) against the selected program graph, enabled routes and counterfactual, using
the same `evaluate()` as the population test. Data: `public/popsim/access_map.json`, regenerated from the
popsim repo with `python -m popsim.export_nexus17 --run baseline`. PopSim only sets Online, Phone and In
person (rules `access_v1`); other routes stay Unknown, so untick them to see modeled barriers.

## PopSim policy demos
- **Program list:** each program shows a PopSim demo result: synthetic households (of 3.33M) blocked from
  every published route, using the same evaluator. Sort by "Most households blocked" to rank access gaps.
- **IBX (`/?view=ibx`):** infrastructure counterfactual for the Interborough Express. Before/after maps of
  households within walk of rapid transit, who is newly served (PopSim attributes), jobs and LODES commutes
  near stations. Walk radius and station set are adjustable; click a station to remove it. Data:
  `public/popsim/ibx_benefits.json` from `python -m popsim.ibx --run baseline` in the popsim repo.
- **SNAP gap (`/?view=snap`, SDG 2):** households income-screened for SNAP (130/150/200% of poverty) but not
  receiving it, by tract, with their modeled access barriers (no internet/device, limited English, in-person).
  Counterfactual checkboxes remove a barrier for everyone. SNAP receipt is validated against ACS B22010. Data:
  `public/popsim/snap_gap.json` from `python -m popsim.snap --run baseline`. **Use PopSim cases** / **Use PopSim
  sample** load PopSim households into the SNAP pathway and the Directory population test in one click.
- **Fare-free bus backtest (`/?view=farefree`):** MTA's measured 2023–24 pilot results vs our method
  (fare saved per boarding from each route's real fare mix × elasticity; variants calibrated on the pilot and
  adjusted by PopSim car ownership), then citywide fare-free buses vs IBO's +25% and who would save (PopSim).
  Data: `public/popsim/farefree.json` from `python -m popsim.farefree --run baseline`.

## Route builder (`/?view=route`)
Click the map to place stations (joined in placement order), drag to move, right-click or **Remove** to delete, or start
from the IBX preset. Shows households, residents and jobs within walk of your stations, who is newly served (no
subway/SIR within the same distance today), and the IBX indicator table. The route is stored in the URL hash, so the page
URL shares it. Data: `public/popsim/route_builder.json` from `python -m popsim.route --run baseline` in the popsim repo.

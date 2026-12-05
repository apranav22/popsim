# Nexus17 agent guide

Nexus17 helps NYC service-delivery analysts find where a household could encounter a barrier when accessing a public program. PopSim supplies the population. Nexus17 supplies the policy graph and evaluates household evidence against it.

## Start here

From this folder, install Python dependencies and start FastAPI and Vite as described in README.md. The analyst workspace opens at http://127.0.0.1:5187/. For the backend walkthrough, run these in two additional terminals from the same folder:

    ./venv/bin/python -m uvicorn api:app --port 8018
    npm run start -- --mode lab --port 5188

Open http://127.0.0.1:5188/graph.html. Both backends run the same Python application. Run `npm run build` and `./venv/bin/python -m unittest -v` before handing off changes.

## Follow one record

1. **Fetch.** The React/TypeScript directory calls FastAPI's GET /api/policies. policy_catalog.py pages through NYC Open Data dataset kvhd-5fmu. usePolicies.ts falls back to directory.json when a live refresh fails.
2. **Compile.** compile_program reads structured channel instructions into alternative routes, recognizes a limited set of explicit document requirements, and attaches source fields, excerpts, and a revision hash. Missing or ambiguous evidence can leave a stage unknown. Refresh picks up new records in this schema.
3. **Simulate.** Directory.tsx accepts a JSON array of households. Example: `[{"id":"demo-1","access":{"Online":"Blocked","In person":"Available","Documents ready":"Unknown"}}]`. policyGraph.ts evaluates the selected routes and checks locally across the cohort. A patch tests granting everyone access to one route.
4. **Inspect.** Inspector.tsx sends one record and facts to POST /api/inspect-policy. The backend returns the graph, branch outcomes, all blocked stages, and the first failure when earlier stages are known to pass. Keep the TypeScript cohort and Python inspection semantics aligned.

## Detailed SNAP model

Open /?view=snap for the separately authored HRA workflow. main.tsx calls /api/import and /api/simulate in api.py. Its CSV/JSON contract includes proof readiness, interview, available minutes and notice receipt. See public/fixture.csv and README.md. graph.tsx also demonstrates this route and three-valued logic.

## Evidence boundaries

The catalog compiler models potential application access. Complex eligibility rules, exceptions, sequential dependencies, and outcomes need explicit modeling and review. Preserve unknown inputs, dated source links, and fixture labels. Citywide 311 reports are contextual observations. Treat a scenario change as a model result. Test new extraction rules against unfamiliar records and incomplete evidence in test_catalog.py; detailed SNAP invariants live in test_model.py.

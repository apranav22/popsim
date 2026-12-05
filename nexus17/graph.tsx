import React, {useEffect, useState} from 'react'
import {createRoot} from 'react-dom/client'
import './style.css'
import './graph.css'
import {Inspector} from './Inspector'

type Outcome = boolean | null
type Trace = {steps: Record<string, Outcome>, routes: Record<string, Outcome>, status: Outcome, exact_first: string | null, time_ok: Outcome}
type Run = {scenario: Trace}
const label = (value: Outcome) => value === null ? 'Unknown' : value ? 'Pass' : 'Blocked'

async function send(path: string, body: object) {
  const response = await fetch('/api/' + path, {method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify(body)})
  if (!response.ok) throw Error('The backend request failed (' + response.status + ').')
  return response.json()
}

function Node({name, value}: {name: string, value: Outcome}) {
  return <article className={label(value).toLowerCase()}><small>{label(value)}</small><b>{name}</b></article>
}

function Lab() {
  const [mode, setMode] = useState('snap')
  const [budget, setBudget] = useState(20)
  const [inputs, setInputs] = useState<Outcome[]>([true, false, null])
  const [trace, setTrace] = useState<Trace>()
  const [example, setExample] = useState<{route: Outcome, status: Outcome}>()
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  useEffect(() => {
    let active = true
    setBusy(true)
    setError('')
    async function run() {
      try {
        if (mode === 'snap') {
          const content = await (await fetch('/fixture.csv')).text()
          const [record] = await send('import', {format:'csv', content})
          const result: Run = await send('simulate', {record, patch:{available_minutes:budget}})
          if (active) setTrace(result.scenario)
        } else {
          const result = await send('graph-example', {values:inputs, alternative:mode === 'or'})
          if (active) setExample(result)
        }
      } catch (failure) {
        if (active) setError(String(failure))
      } finally {
        if (active) setBusy(false)
      }
    }
    void run()
    return () => {active = false}
  }, [mode, budget, inputs])
  return <><header><strong><i/> Nexus<span>17</span></strong><small>BACKEND GRAPH LAB</small></header><main>
    <p className="eyebrow">LIVE EVALUATOR</p><h1>How policies run</h1>
    <p className="intro">Change a case input and follow the backend decision from individual checks to the final result.</p>
    <Inspector/>
    <details><summary>Explore the SNAP and logic examples</summary><section><label>Graph<select value={mode} onChange={event=>setMode(event.target.value)}>
      <option value="snap">NYC SNAP · documented model</option>
      <option value="or">Illustrative program · either submission route</option>
      <option value="and">Illustrative program · both checks required</option>
    </select></label>
    {mode === 'snap' ? <label>Available time for center visit · {budget} minutes
      <input type="range" min="0" max="90" value={budget} onChange={event=>setBudget(Number(event.target.value))}/>
    </label> : <div className="bar">{inputs.map((value,index)=><label key={index}>{['Application filed','Check A','Check B'][index]}
      <select value={String(value)} onChange={event=>setInputs(inputs.map((prior,position)=>position===index ? JSON.parse(event.target.value) : prior))}>
      <option value="true">Pass</option><option value="false">Blocked</option><option value="null">Unknown</option></select></label>)}</div>}
    {busy && <p role="status">Evaluating…</p>}{error && <p role="alert">{error}</p>}
    {!busy && !error && (mode === 'snap' ? trace && <>
      <h3>Submission routes · OR</h3><div className="flow">{Object.entries(trace.routes).map(([key,value])=><Node key={key} name={key} value={value}/>)}</div>
      <p>Center access and a budget of at least 45 minutes must both pass. When HRA requests proof, the case needs ready documents and one feasible route.</p>
      <h3>Mandatory stages · AND</h3><div className="flow">{Object.entries(trace.steps).map(([key,value])=><Node key={key} name={key} value={value}/>)}</div>
      <p>Case outcome · <b>{label(trace.status)}</b>. First confirmed failure in model order · {trace.exact_first ?? 'None located'}.</p>
    </> : example && <>
      <h3>Check A {mode.toUpperCase()} Check B → {label(example.route)}</h3>
      <h3>Application AND combined checks → {label(example.status)}</h3>
      <p>These illustrative graphs use the same three-valued evaluator as SNAP.</p>
    </>)}</section></details>
    <section><h2>From one service to a statewide catalog</h2>
    <p>Today the production evaluator has one coded service and runs one case per request. The example graphs demonstrate reusable operators. Statewide coverage would use a registry of versioned graphs keyed by jurisdiction, administering agency, program and effective date.</p>
    <div className="flow"><article><b>Inventory</b>Track published programs and mark each as unmodeled, draft, or reviewed.</article><article><b>Author</b>Define typed inputs, units, AND/OR groups, conditions and citations. Validate references and reject cycles.</article><article><b>Review</b>Assign a policy owner, test edge cases against official rules, and publish an immutable version.</article><article><b>Run</b>Evaluate only the selected policy and cases. Pin the policy version and inputs for reproducibility.</article></div>
    <h3>Capacity and bottlenecks</h3><p>A dependency graph with N nodes and E edges takes O(N + E) work per case if each node is evaluated once. A 60-node graph across 100,000 households implies up to six million node evaluations, plus edge traversal and output. This is a sizing example. Throughput requires a load test.</p>
    <p>For large imports, batch cases and partition work across workers. Keep aggregate pass, blocked and unknown counts, and generate individual traces on demand. Policy coverage also depends on how quickly owners can verify and update rules across agencies.</p>
    </section></main></>
}
createRoot(document.getElementById('root')!).render(<Lab/>)

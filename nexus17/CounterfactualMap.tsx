import React, {useEffect, useMemo, useState} from 'react'
import {evaluate, LANGUAGE_PATCH, type Answer, type Graph} from './policyGraph'
import './map.css'

// PopSim export (python -m popsim.export_nexus17): every synthetic household's access profile, counted by tract.
type Tract = {id:string, b:string, n:number[], d:string}
export type MapData = {meta:{run:string, rules:string, source:string, households:number, viewBox:[number,number], boundaries:string},
  channels:string[], facts?:string[], profiles:Record<string,Answer>[], tracts:Tract[]}
type Row = {total:number, before:number, after:number, removed:number}
const URL = '/popsim/access_map.json'
let cached:Promise<MapData>|undefined
// one fetch shared by the program list badges and the map
export function loadAccessMap(){
  cached ??= fetch(URL).then(r => { if (!r.ok) throw Error(); return r.json() as Promise<MapData> })
  cached.catch(() => { cached = undefined })
  return cached
}
// citywide PopSim households blocked from every enabled route of a program graph (same evaluator as the Directory)
export function blockedHouseholds(data:MapData, graph:Graph, routes:string[], language=false) {
  let blocked = 0, total = 0
  const totals = data.profiles.map((_, i) => data.tracts.reduce((s, t) => s + t.n[i], 0))
  data.profiles.forEach((p, i) => { total += totals[i]; if (evaluate(graph, p, routes, '', language).status === 'Blocked') blocked += totals[i] })
  return {blocked, total}
}
const BOROUGHS = ['Bronx', 'Brooklyn', 'Manhattan', 'Queens', 'Staten Island']
const RED = ['#fbefed', '#f2c9c2', '#e49c90', '#d2705f', '#bd4c3d', '#8f3327']   // blocked share, light -> dark
const GREEN = ['#e8f3ec', '#c3e0cc', '#93c7a5', '#5ea67d', '#2f7f5a', '#155d4d'] // barrier removed, light -> dark
const EMPTY = '#e3e9e6'
const pct = (part:number, whole:number) => whole ? (100 * part / whole) : 0
const fmt = (value:number) => Math.round(value).toLocaleString()

function color(scale:string[], value:number, max:number) {
  if (!max || value <= 0) return scale[0]
  return scale[Math.min(scale.length - 1, 1 + Math.floor((scale.length - 1) * Math.min(value / max, 0.9999)))]
}

export function Panel({title, data, values, scale, max, hover, setHover, unit}:{title:string, data:MapData, values:Map<string,number>,
    scale:string[], max:number, hover:string, setHover:(id:string)=>void, unit:string}) {
  const [w, h] = data.meta.viewBox
  return <figure className="cfmap">
    <figcaption>{title}</figcaption>
    <svg viewBox={`0 0 ${w} ${h}`} role="img" aria-label={title} onMouseLeave={() => setHover('')}>
      {data.tracts.map(t => {
        const total = t.n.reduce((a, b) => a + b, 0)
        const v = values.get(t.id) ?? 0
        return <path key={t.id} d={t.d} fill={total ? color(scale, v, max) : EMPTY}
          className={t.id === hover ? 'hover' : ''} onMouseEnter={() => setHover(t.id)}/>
      })}
    </svg>
    <div className="legend"><span>0{unit}</span>{scale.map(c => <span className="sw" key={c} style={{background:c}}/>)}<span>{max.toFixed(1)}{unit}+</span></div>
  </figure>
}

export function CounterfactualMap({graph, enabled, patch, program, language=false}:{graph:Graph, enabled:string[], patch:string, program:string, language?:boolean}) {
  const [data, setData] = useState<MapData>(), [error, setError] = useState(''), [hover, setHover] = useState('')
  const [view, setView] = useState<'after'|'removed'>('after')  // default: same measure and scale as today
  useEffect(() => {
    loadAccessMap().then(setData)
      .catch(() => setError('PopSim map data not found. Run `python -m popsim.export_nexus17 --run baseline` in the popsim repo.'))
  }, [])

  const result = useMemo(() => {
    if (!data) return undefined
    // one evaluation per access profile, with exactly the Directory's semantics, then weight by household counts
    const before = data.profiles.map(p => evaluate(graph, p, enabled, '', language).status)
    const after = data.profiles.map(p => evaluate(graph, p, enabled, patch, language).status)
    const rows = new Map<string, Row>()
    const add = (into:Row, n:number[]) => n.forEach((count, i) => {
      into.total += count
      if (before[i] === 'Blocked') into.before += count
      if (after[i] === 'Blocked') into.after += count
      if (before[i] === 'Blocked' && after[i] !== 'Blocked') into.removed += count
    })
    const zero = () => ({total:0, before:0, after:0, removed:0})
    const boroughs = new Map(BOROUGHS.map(b => [b, zero()])), city = zero()
    for (const t of data.tracts) {
      const row = zero(); add(row, t.n); rows.set(t.id, row)
      add(boroughs.get(t.b)!, t.n); add(city, t.n)
    }
    const share = (key:keyof Row) => new Map([...rows].map(([id, r]) => [id, pct(r[key], r.total)]))
    const p98 = (m:Map<string,number>) => { const v = [...m.values()].filter(x => x > 0).sort((a, b) => a - b); return v.length ? v[Math.floor(0.98 * (v.length - 1))] : 0 }
    const beforeShare = share('before'), afterShare = share('after'), removedShare = share('removed')
    return {rows, boroughs, city, beforeShare, afterShare, removedShare,
            blockedMax: Math.max(p98(beforeShare), 0.1), removedMax: Math.max(p98(removedShare), 0.1)}
  }, [data, graph, enabled, patch, language])

  if (error) return <section><h2>Counterfactual map</h2><p role="alert">{error}</p></section>
  if (!data || !result) return <section><h2>Counterfactual map</h2><p role="status">Loading PopSim population…</p></section>
  const {city, boroughs, rows} = result
  const hovered = data.tracts.find(t => t.id === hover), hr = hovered && rows.get(hovered.id)
  const change = !patch ? 'no change selected' : patch.startsWith(LANGUAGE_PATCH) ? `“add language support to ${patch.slice(LANGUAGE_PATCH.length)}”` : `“${patch} available to every household”`
  return <section aria-live="polite">
    <p className="eyebrow">POPSIM / {fmt(data.meta.households)} SYNTHETIC HOUSEHOLDS / CENSUS TRACTS</p>
    <h2>Where the counterfactual removes barriers</h2>
    <p>{program} · routes: {enabled.join(' or ') || 'none'} · counterfactual: {change}{language ? ' · English-language barrier modeled' : ''}</p>
    <div className="flow">
      <article><b>{fmt(city.before)}</b>households blocked today ({pct(city.before, city.total).toFixed(1)}%)</article>
      <article><b>{fmt(city.after)}</b>blocked under the counterfactual ({pct(city.after, city.total).toFixed(1)}%)</article>
      <article><b>{fmt(city.removed)}</b>households with a modeled barrier removed</article>
    </div>
    {city.before === 0 && <p className="note">No household is confirmed blocked: at least one enabled route has no PopSim evidence
      (PopSim only speaks to {data.channels.join(', ')}), so those households stay Unknown. Untick routes above to focus on the evidence PopSim has.</p>}
    {language && !data.facts?.includes('English') && <p className="note">This PopSim export predates rules access_v2 and has no English evidence, so the language barrier changes nothing here. Re-run python -m popsim.export_nexus17.</p>}
    {!patch && city.before > 0 && <p className="note">Choose a change in “Test one change” to see the counterfactual.</p>}
    <div className="cfmaps">
      <Panel title="Today · share of households blocked" data={data} values={result.beforeShare} scale={RED} max={result.blockedMax} hover={hover} setHover={setHover} unit="%"/>
      {view === 'after'
        ? <Panel title={patch ? 'After the change · share blocked (same scale)' : 'After the change (none selected yet) · same scale'} data={data} values={result.afterShare} scale={RED} max={result.blockedMax} hover={hover} setHover={setHover} unit="%"/>
        : <Panel title="Counterfactual · share with barrier removed" data={data} values={result.removedShare} scale={GREEN} max={result.removedMax} hover={hover} setHover={setHover} unit="%"/>}
    </div>
    <div className="bar">
      <label><span><input type="radio" checked={view === 'after'} onChange={() => setView('after')}/> Show blocked after the change (same scale)</span></label>
      <label><span><input type="radio" checked={view === 'removed'} onChange={() => setView('removed')}/> Show where barriers were removed</span></label>
    </div>
    <p className="tract">{hovered && hr ? <><b>Tract {hovered.id}</b> · {hovered.b} · {fmt(hr.total)} households · blocked {fmt(hr.before)} → {fmt(hr.after)} · barrier removed for {fmt(hr.removed)}</>
      : 'Hover a tract for its numbers.'}</p>
    <table><thead><tr><th>Borough</th><th>Households</th><th>Blocked today</th><th>Blocked after</th><th>Barrier removed</th></tr></thead>
      <tbody>{[...boroughs, ['New York City', city] as [string, Row]].map(([name, r]) =>
        <tr key={name}><td>{name}</td><td>{fmt(r.total)}</td><td>{fmt(r.before)} ({pct(r.before, r.total).toFixed(1)}%)</td>
          <td>{fmt(r.after)} ({pct(r.after, r.total).toFixed(1)}%)</td><td>{fmt(r.removed)}</td></tr>)}</tbody></table>
    <details><summary>What this map assumes</summary>
      <p>Every PopSim synthetic household (run {data.meta.run}, rules {data.meta.rules}) is evaluated against this program’s graph with the same
        evaluator as the population test above. PopSim sets Online from home internet and devices, Phone from telephone service, and In person
        to blocked only when every adult reports an independent-living difficulty (ACS PUMS). Mail and document readiness are never inferred and stay Unknown. With the English-language barrier on, a route whose city record states no language support also needs English: limited-English households (ACS LNGI, no member 14+ speaks English very well) count as blocked on it. That is a modeling assumption about English-only routes.
        “Barrier removed” counts households that are blocked today and not blocked under the counterfactual; they may still be Unknown at other stages.
        Synthetic counts carry ACS sampling error. They are model results, not administrative records.</p>
      <small>{data.meta.source} · boundaries {data.meta.boundaries}</small></details>
  </section>
}

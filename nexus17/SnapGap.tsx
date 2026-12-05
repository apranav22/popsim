import React, {useEffect, useMemo, useState} from 'react'
import {Panel, loadAccessMap, type MapData} from './CounterfactualMap'

// PopSim export (python -m popsim.snap): per tract, households by income screen x SNAP receipt x access barriers.
type Tract = {hh:number, snap:number, c:number[]}   // c[band*16 + snap*8 + barrier bits]
type Gap = {meta:{run:string, built:string, screens:number[], barriers:string[], households:number},
  validation:{source:string, synthetic:number, acs:number, tracts_within_moe_pct:number, tract_share_correlation:number,
    boroughs:{borough:string, synthetic:number, acs:number, synthetic_pct:number, acs_pct:number}[]},
  tracts:Record<string, Tract>}
type Row = {hh:number, snap:number, screened:number, gap:number, before:number, after:number, b:number[]}
const SCALE = ['#fdf1e7', '#f9d6b8', '#f2b07f', '#e58848', '#c9631f', '#9a4612']  // one palette, one scale for both maps
const FIXES = ['Universal online access (device + home internet)', 'Language access (interpretation, translated forms)', 'Home visits or remote interviews']
const BOROUGHS = ['Bronx', 'Brooklyn', 'Manhattan', 'Queens', 'Staten Island']
const fmt = (v:number) => Math.round(v).toLocaleString()
const pct = (a:number, b:number) => b ? 100 * a / b : 0
const p98 = (m:Map<string, number>) => { const v = [...m.values()].filter(x => x > 0).sort((a, b) => a - b); return Math.max(v.length ? v[Math.floor(0.98 * (v.length - 1))] : 1, 1) }

export function SnapGap() {
  const [gap, setGap] = useState<Gap>(), [geo, setGeo] = useState<MapData>(), [error, setError] = useState('')
  const [screen, setScreen] = useState(130), [fixes, setFixes] = useState<boolean[]>([false, false, false])
  const [metric, setMetric] = useState<'barrier' | 'gap'>('barrier'), [hover, setHover] = useState('')
  useEffect(() => {
    Promise.all([fetch('/popsim/snap_gap.json').then(r => { if (!r.ok) throw Error(); return r.json() }), loadAccessMap()])
      .then(([g, m]) => { setGap(g); setGeo(m) })
      .catch(() => setError('PopSim SNAP data not found. Run `python -m popsim.snap --run baseline` and `python -m popsim.export_nexus17 --run baseline` in the popsim repo.'))
  }, [])

  const res = useMemo(() => {
    if (!gap || !geo) return undefined
    const bands = gap.meta.screens.indexOf(screen) + 1          // 130% -> band 0; 150% -> 0..1; 200% -> 0..2
    const removed = fixes.reduce((m, on, i) => on ? m | (1 << i) : m, 0)
    const zero = ():Row => ({hh:0, snap:0, screened:0, gap:0, before:0, after:0, b:[0, 0, 0]})
    const rows = new Map<string, Row>(), boro = new Map(BOROUGHS.map(b => [b, zero()])), city = zero()
    for (const t of geo.tracts) {
      const x = gap.tracts[t.id], r = zero()
      if (x) {
        r.hh = x.hh; r.snap = x.snap
        for (let band = 0; band < bands; band++) for (let snap = 0; snap < 2; snap++) for (let bits = 0; bits < 8; bits++) {
          const n = x.c[band * 16 + snap * 8 + bits]
          if (!n) continue
          r.screened += n
          if (snap) continue
          r.gap += n
          if (bits) r.before += n
          if (bits & ~removed) r.after += n
          for (let i = 0; i < 3; i++) if (bits & (1 << i)) r.b[i] += n
        }
      }
      rows.set(t.id, r)
      for (const into of [boro.get(t.b)!, city]) {
        into.hh += r.hh; into.snap += r.snap; into.screened += r.screened; into.gap += r.gap
        into.before += r.before; into.after += r.after; r.b.forEach((v, i) => into.b[i] += v)
      }
    }
    const share = (f:(r:Row) => number) => new Map([...rows].map(([id, r]) => [id, r.hh ? pct(f(r), r.hh) : 0]))
    const gapShare = share(r => r.gap), before = share(r => r.before), after = share(r => r.after)
    const today = metric === 'barrier' ? before : gapShare, changed = metric === 'barrier' ? after : gapShare
    return {rows, boro, city, today, changed, max:p98(today)}  // scale fixed by today, so the right map lightens as barriers are removed
  }, [gap, geo, screen, fixes, metric])

  if (error) return <section id="snap-gap"><h2>SNAP gap</h2><p role="alert">{error}</p></section>
  if (!gap || !geo || !res) return <section id="snap-gap"><p role="status">Loading PopSim SNAP gap…</p></section>
  const {city, boro, rows} = res, v = gap.validation
  const hovered = geo.tracts.find(t => t.id === hover), hr = hovered && rows.get(hovered.id)
  const anyFix = fixes.some(Boolean)
  return <section id="snap-gap" aria-live="polite">
    <p className="eyebrow">SDG 2 · ZERO HUNGER · POPSIM / {fmt(gap.meta.households)} SYNTHETIC HOUSEHOLDS</p>
    <h2>Who is income-screened for SNAP but not receiving it, and what stands in the way?</h2>
    <p>Every PopSim household carries its ACS answers on SNAP receipt and income. The screen uses the householder’s income-to-poverty
      ratio; New York’s gross income test is 130%, 150% or 200% of poverty depending on the household. A screen, not an eligibility determination.</p>
    <div className="bar">
      <label>Income screen<select value={screen} onChange={e => setScreen(+e.target.value)}>
        {gap.meta.screens.map(s => <option key={s} value={s}>At or below {s}% of poverty</option>)}</select></label>
      <label>Maps show<select value={metric} onChange={e => setMetric(e.target.value as 'barrier' | 'gap')}>
        <option value="barrier">Gap households facing a modeled barrier</option><option value="gap">All households in the SNAP gap</option></select></label>
    </div>
    <fieldset className="fixes"><legend>Counterfactual: remove a barrier for every household</legend>
      {FIXES.map((f, i) => <label key={f} className="inline"><input type="checkbox" checked={fixes[i]} onChange={() => setFixes(fixes.map((x, j) => j === i ? !x : x))}/> {f}</label>)}</fieldset>
    <div className="flow">
      <article><b>{fmt(city.snap)}</b>households receive SNAP (ACS: {fmt(v.acs)})</article>
      <article><b>{fmt(city.gap)}</b>households at or below {screen}% of poverty not receiving SNAP ({pct(city.gap, city.screened).toFixed(0)}% of those screened)</article>
      <article><b>{fmt(city.before)}{anyFix ? ` → ${fmt(city.after)}` : ''}</b>of them face at least one modeled access barrier{anyFix ? ' (today → after the changes)' : ''}</article>
      <article><b>{fmt(city.before - city.after)}</b>gap households no longer facing a modeled barrier{anyFix ? '' : ' (tick a change above)'}</article>
      <article><b>{fmt(city.b[0])} · {fmt(city.b[1])} · {fmt(city.b[2])}</b>no internet or device · limited English · in-person barrier</article>
    </div>
    {metric === 'gap' && anyFix && <p className="note">Removing access barriers doesn’t change who is in the gap, so both maps match. Switch “Maps show” to barriers to see the effect.</p>}
    <div className="cfmaps">
      <Panel title={`Today · ${metric === 'barrier' ? 'gap households facing a modeled barrier' : `households at or below ${screen}% not receiving SNAP`} (% of households)`}
        data={geo} values={res.today} scale={SCALE} max={res.max} hover={hover} setHover={setHover} unit="%"/>
      <Panel title={`${anyFix ? 'After the changes' : 'After the changes (none selected yet)'} · same measure, same scale`}
        data={geo} values={res.changed} scale={SCALE} max={res.max} hover={hover} setHover={setHover} unit="%"/>
    </div>
    <p className="tract">{hovered && hr ? <><b>Tract {hovered.id}</b> · {hovered.b} · {fmt(hr.hh)} households · {fmt(hr.snap)} receive SNAP · gap {fmt(hr.gap)} · facing a barrier {fmt(hr.before)} → {fmt(hr.after)} ({fmt(hr.before - hr.after)} removed)</>
      : 'Hover a tract for its numbers.'}</p>
    <table><thead><tr><th>Borough</th><th>Households</th><th>Receive SNAP</th><th>ACS</th><th>Gap</th><th>Facing a barrier today</th><th>After changes</th><th>Removed</th></tr></thead>
      <tbody>{[...boro, ['New York City', city] as [string, Row]].map(([name, r]) => {
        const acs = v.boroughs.find(b => b.borough === name)
        return <tr key={name}><td>{name}</td><td>{fmt(r.hh)}</td><td>{fmt(r.snap)} ({pct(r.snap, r.hh).toFixed(1)}%)</td>
          <td>{acs ? `${fmt(acs.acs)} (${acs.acs_pct}%)` : fmt(v.acs)}</td><td>{fmt(r.gap)}</td><td>{fmt(r.before)}</td><td>{fmt(r.after)}</td><td>{fmt(r.before - r.after)}</td></tr>})}</tbody></table>
    <details><summary>Validation, assumptions and sources</summary>
      <p>SNAP receipt was not used to build PopSim, so it is an independent check: {fmt(v.synthetic)} synthetic SNAP households vs {fmt(v.acs)} in ACS
        ({pct(v.synthetic - v.acs, v.acs).toFixed(1)}%); {v.tracts_within_moe_pct}% of tracts within the ACS 90% margin of error; tract SNAP shares correlate at {v.tract_share_correlation}.
        ACS is known to undercount SNAP receipt compared with administrative caseloads, so the gap is an upper-bound style estimate.</p>
      <p>Barriers use PopSim rules {'access_v1'}: online blocked when the household has no home internet and no smartphone or computer; limited English when no member 14+ speaks
        English very well (HRA offers interpretation, so this marks a risk, not a confirmed block); in-person blocked when every adult reports an independent-living difficulty.
        “Remove a barrier” clears that barrier for every gap household; it estimates who would no longer face a modeled barrier, not who would enroll.</p>
      <p><a href="https://otda.ny.gov/programs/snap/">OTDA SNAP ↗</a> · <a href="https://fns-prod.azureedge.us/sites/default/files/resource-files/BBCE-States-Chart-June2026.pdf">FNS BBCE chart, June 2026 ↗</a> · <a href="https://www.otda.ny.gov/policy/gis/2025/25DC059.pdf">OTDA 25-DC-059 ↗</a> · built {gap.meta.built} from run {gap.meta.run}</p>
    </details>
  </section>
}

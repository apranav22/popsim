import React, {useEffect, useMemo, useState} from 'react'
import './map.css'

// PopSim export (python -m popsim.ibx): corridor blocks, block-group attribute totals, IBX stations and line.
type Station = {order:number, name:string, borough:string, connections:string, x:number, y:number}
type Block = [number, number, number, number, number, number, [number, number][]]  // tract, bg, hh, persons, jobs, ft to subway, [IBX station, ft]
type Group = Record<string, number>
type Data = {meta:{run:string, built:string, viewBox:[number,number], boundaries:string, today:string, ibx:string, bg_fields:string[],
  mta:{daily_riders:string, end_to_end:string, source:string}}, groups:Record<string, Group>, jobs_near_ibx:number,
  commutes:{workers:number, workers_home_newly_served:number, cross_borough:number, by_borough_pair:{home:string, work:string, workers:number}[],
    top_station_pairs:{home:string, work:string, workers:number}[]},
  stations:Station[], line:string, tracts:{id:string, b:string, d:string}[], bgs:number[][], blocks:Block[]}

const RADII = [[1320, '¼ mile · ~5 min walk'], [2640, '½ mile · ~10 min walk'], [5280, '1 mile · ~20 min walk']] as const
const BLUE = ['#e8f1fb', '#cde2fb', '#9ec5f4', '#6da7ec', '#3987e5', '#256abf', '#184f95']   // share within walk of rapid transit
const GREEN = ['#e8f3ec', '#c3e0cc', '#93c7a5', '#5ea67d', '#2f7f5a', '#155d4d']             // newly served
const EMPTY = '#e3e9e6'
const fmt = (v:number) => Math.round(v).toLocaleString()
const pct = (a:number, b:number) => b ? 100 * a / b : 0
const shade = (scale:string[], v:number, max:number) => v <= 0 ? scale[0] : scale[Math.min(scale.length - 1, 1 + Math.floor((scale.length - 1) * Math.min(v / max, 0.9999)))]

// indicator: label, PopSim python key (for the fixed comparison columns), how to compute from bg-weighted totals
export const INDICATORS:[string, string, (h:(k:string)=>number, p:(k:string)=>number)=>number, string][] = [
  ['Households', 'households', h => h('hh'), 'count'],
  ['Residents', 'persons', (h, p) => p('p'), 'count'],
  ['Household income under $50k', 'income_lt50k_pct', h => pct(h('lt50k'), h('hh')), '%'],
  ['No vehicle in household', 'no_vehicle_pct', h => pct(h('noveh'), h('hh')), '%'],
  ['Renters', 'renter_pct', h => pct(h('renter'), h('hh')), '%'],
  ['Limited-English household', 'limited_english_pct', h => pct(h('lep'), h('hh')), '%'],
  ['Age 65+', 'age65_pct', (h, p) => pct(p('age65'), p('p')), '%'],
  ['Black (non-Hispanic)', 'black_nh_pct', (h, p) => pct(p('black'), p('p')), '%'],
  ['Hispanic / Latino', 'hispanic_pct', (h, p) => pct(p('hisp'), p('p')), '%'],
  ['Asian (non-Hispanic)', 'asian_nh_pct', (h, p) => pct(p('asian'), p('p')), '%'],
  ['Commuters who take the bus', 'bus_commute_pct', (h, p) => pct(p('bus'), p('comm')), '%'],
  ['Commuters who drive', 'car_commute_pct', (h, p) => pct(p('car'), p('comm')), '%'],
  ['Average commute (minutes)', 'commute_min_mean', (h, p) => p('comm') ? p('cmin') / p('comm') : 0, 'min'],
  ['Commutes of 60+ minutes', 'commute_60plus_pct', (h, p) => pct(p('c60'), p('comm')), '%'],
]

function MapPanel({title, data, values, scale, max, active, hover, setHover, toggle, unit}:{title:string, data:Data, values:number[],
    scale:string[], max:number, active:boolean[], hover:number, setHover:(i:number)=>void, toggle:(i:number)=>void, unit:string}) {
  const [w, h] = data.meta.viewBox
  return <figure className="cfmap">
    <figcaption>{title}</figcaption>
    <svg viewBox={`0 0 ${w} ${h}`} role="img" aria-label={title}>
      {data.tracts.map((t, i) => <path key={t.id} d={t.d} fill={values[i] < 0 ? EMPTY : shade(scale, values[i], max)}/>)}
      <path d={data.line} className="ibxline casing"/><path d={data.line} className="ibxline"/>
      {data.stations.map((s, i) => <circle key={s.name} cx={s.x} cy={s.y} r={hover === i ? 11 : 8}
        className={'station' + (active[i] ? '' : ' off')} onMouseEnter={() => setHover(i)} onMouseLeave={() => setHover(-1)}
        onClick={() => toggle(i)}><title>{s.name}</title></circle>)}
    </svg>
    <div className="legend"><span>0{unit}</span>{scale.map(c => <span className="sw" key={c} style={{background:c}}/>)}<span>{max.toFixed(0)}{unit}{max < 100 ? '+' : ''}</span></div>
  </figure>
}

export function Ibx() {
  const [data, setData] = useState<Data>(), [error, setError] = useState('')
  const [radius, setRadius] = useState(2640), [active, setActive] = useState<boolean[]>([]), [hover, setHover] = useState(-1)
  const [view, setView] = useState<'newly' | 'with'>('with')
  useEffect(() => {
    fetch('/popsim/ibx_benefits.json').then(r => { if (!r.ok) throw Error(); return r.json() })
      .then((d:Data) => { setData(d); setActive(d.stations.map(() => true)) })
      .catch(() => setError('PopSim IBX data not found. Run `python -m popsim.ibx --run baseline` in the popsim repo.'))
  }, [])

  const r = useMemo(() => {
    if (!data || !active.length) return undefined
    const nT = data.tracts.length, nS = data.stations.length, F = data.meta.bg_fields
    const hh = new Float64Array(nT), today = new Float64Array(nT), withIbx = new Float64Array(nT), newly = new Float64Array(nT)
    const stHH = new Float64Array(nS), stNew = new Float64Array(nS)
    const fh = {newly:new Float64Array(data.bgs.length), near:new Float64Array(data.bgs.length)}
    const fp = {newly:new Float64Array(data.bgs.length), near:new Float64Array(data.bgs.length)}
    let jobs = 0
    const iH = F.indexOf('hh'), iP = F.indexOf('p')
    for (const [t, g, h, p, j, dSub, ibx] of data.blocks) {
      const served = dSub <= radius
      const st = ibx.find(([s, d]) => active[s] && d <= radius)  // nearest active IBX station within the radius
      hh[t] += h
      if (served) today[t] += h
      if (served || st) withIbx[t] += h
      if (!st) continue
      jobs += j
      stHH[st[0]] += h
      if (!served) { newly[t] += h; stNew[st[0]] += h }
      if (g < 0) continue  // block group without synthetic households (jobs only)
      const sh = data.bgs[g][iH] ? h / data.bgs[g][iH] : 0, sp = data.bgs[g][iP] ? p / data.bgs[g][iP] : 0
      fh.near[g] += sh; fp.near[g] += sp
      if (!served) { fh.newly[g] += sh; fp.newly[g] += sp }
    }
    const group = (wH:Float64Array, wP:Float64Array) => {
      const sum = (w:Float64Array, k:string) => { const i = F.indexOf(k); let s = 0; for (let b = 0; b < w.length; b++) s += w[b] * data.bgs[b][i]; return s }
      return INDICATORS.map(([, , f]) => f(k => sum(wH, k), k => sum(wP, k)))
    }
    const share = (a:Float64Array) => Array.from(a, (v, i) => hh[i] > 0 ? pct(v, hh[i]) : -1)
    const newlyShare = share(newly)
    const vals = newlyShare.filter(v => v > 0).sort((a, b) => a - b)
    return {today:share(today), withIbx:share(withIbx), newlyShare, newlyMax:Math.max(vals.length ? vals[Math.floor(0.98 * (vals.length - 1))] : 1, 1),
      newly:group(fh.newly, fp.newly), near:group(fh.near, fp.near), jobs, stHH, stNew,
      totals:{hh:hh.reduce((a, b) => a + b, 0), today:today.reduce((a, b) => a + b, 0), withIbx:withIbx.reduce((a, b) => a + b, 0)}}
  }, [data, radius, active])

  if (error) return <main><section><h1>Interborough Express</h1><p role="alert">{error}</p></section></main>
  if (!data || !r) return <main><section><p role="status">Loading PopSim corridor model…</p></section></main>
  const toggle = (i:number) => setActive(active.map((a, j) => j === i ? !a : a))
  const off = active.filter(a => !a).length
  const hs = hover >= 0 ? data.stations[hover] : undefined
  const show = (v:number, unit:string) => unit === 'count' ? fmt(v) : unit === 'min' ? v.toFixed(1) : v.toFixed(1) + '%'
  const radiusLabel = RADII.find(([v]) => v === radius)![1]
  return <><header><strong><i/> Nexus<span>17</span></strong><small>NYC / INFRASTRUCTURE COUNTERFACTUAL</small></header><main>
    <p className="eyebrow">SDG 11.2 · ACCESS TO PUBLIC TRANSPORT · POPSIM DEMO</p>
    <h1>Who would the Interborough Express reach?</h1>
    <p className="intro">The IBX is MTA’s planned light rail between Sunset Park and Jackson Heights. This counterfactual adds its 18 stations
      to today’s subway network and asks which PopSim households gain a rapid-transit station within walking distance, and who they are.</p>

    <section>
      <div className="bar">
        <label>Walking distance to a station<select value={radius} onChange={e => setRadius(+e.target.value)}>
          {RADII.map(([v, label]) => <option key={v} value={v}>{label}</option>)}</select></label>
        <label>Second map<select value={view} onChange={e => setView(e.target.value as 'newly' | 'with')}>
          <option value="with">With IBX · share within walk (same scale)</option><option value="newly">Newly served by IBX</option></select></label>
        {off > 0 && <button onClick={() => setActive(active.map(() => true))}>Restore all {data.stations.length} stations</button>}
      </div>
      <p>Click a station to remove it from the scenario{off ? ` · ${off} removed` : ''}. Want a different alignment? <a href="?view=route">Draw your own route →</a></p>
      <div className="flow">
        <article><b>{fmt(r.newly[0])}</b>households newly within {radiusLabel.split(' ·')[0]} of rapid transit ({fmt(r.newly[1])} residents)</article>
        <article><b>{fmt(r.near[0])}</b>households within {radiusLabel.split(' ·')[0]} of an IBX station</article>
        <article><b>{fmt(r.jobs)}</b>jobs within {radiusLabel.split(' ·')[0]} of an IBX station (LODES 2024)</article>
        <article><b>{pct(r.totals.today, r.totals.hh).toFixed(1)}% → {pct(r.totals.withIbx, r.totals.hh).toFixed(1)}%</b>Brooklyn + Queens households within walk of rapid transit</article>
      </div>
      <div className="cfmaps">
        <MapPanel title="Today · share of households within walk of subway / SIR" data={data} values={r.today} scale={BLUE} max={100}
          active={active} hover={hover} setHover={setHover} toggle={toggle} unit="%"/>
        {view === 'with'
          ? <MapPanel title="With IBX · share within walk (same scale)" data={data} values={r.withIbx} scale={BLUE} max={100}
              active={active} hover={hover} setHover={setHover} toggle={toggle} unit="%"/>
          : <MapPanel title="Newly served · share of households" data={data} values={r.newlyShare} scale={GREEN} max={r.newlyMax}
              active={active} hover={hover} setHover={setHover} toggle={toggle} unit="%"/>}
      </div>
      <p className="tract">{hs ? <><b>{hs.name}</b> · {hs.borough} · {hs.connections || 'no subway connection today'} · {fmt(r.stHH[hover])} households within walk · {fmt(r.stNew[hover])} newly served{active[hover] ? '' : ' · removed from scenario'}</>
        : 'Hover a station for its catchment. Stations without a subway today (Utica, Remsen, Myrtle, Eliot, Grand) drive most of the new access.'}</p>
    </section>

    <section><h2>Who benefits?</h2>
      <p>Indicators from PopSim synthetic households and residents (ACS 2020–24 PUMS records placed in block groups), weighted by the share of
        each block group within walk of a station. Comparison columns are fixed citywide figures.</p>
      <table><thead><tr><th>Indicator</th><th>Newly served by IBX</th><th>Within walk of IBX</th><th>Brooklyn + Queens</th><th>New York City</th></tr></thead>
        <tbody>{INDICATORS.map(([label, key, , unit], i) => <tr key={key}><td>{label}</td><td><b>{show(r.newly[i], unit)}</b></td><td>{show(r.near[i], unit)}</td>
          <td>{show(data.groups.brooklyn_queens[key], unit)}</td><td>{show(data.groups.nyc[key], unit)}</td></tr>)}</tbody></table>
    </section>

    <div className="columns">
      <section><p className="eyebrow">LODES 2024 · ½ MILE · ALL STATIONS</p><h2>Trips it could carry</h2>
        <p><b>{fmt(data.commutes.workers)}</b> workers live within ½ mile of one IBX station and work within ½ mile of another;
          {' '}<b>{fmt(data.commutes.cross_borough)}</b> of those cross between Brooklyn and Queens, and <b>{fmt(data.commutes.workers_home_newly_served)}</b> live
          where no subway is within ½ mile today. Primary jobs only; this counts station-to-station commutes, not total riders.</p>
        <p>MTA projects {data.meta.mta.daily_riders} and an end-to-end trip of {data.meta.mta.end_to_end}. <a href={data.meta.mta.source}>MTA IBX ↗</a></p>
        <details><summary>Top station pairs</summary>{data.commutes.top_station_pairs.map(p => <p key={p.home + p.work}>{p.home} → {p.work} · {fmt(p.workers)}</p>)}</details>
      </section>
      <section><p className="eyebrow">CURRENT SCENARIO</p><h2>Stations</h2>
        <table><thead><tr><th>Station</th><th>Within walk</th><th>Newly served</th></tr></thead>
          <tbody>{data.stations.map((s, i) => <tr key={s.name} className={active[i] ? '' : 'removed'} onMouseEnter={() => setHover(i)} onMouseLeave={() => setHover(-1)}>
            <td><label className="inline"><input type="checkbox" checked={active[i]} onChange={() => toggle(i)}/> {s.name}</label></td>
            <td>{fmt(r.stHH[i])}</td><td>{fmt(r.stNew[i])}</td></tr>)}</tbody></table>
      </section>
    </div>

    <section><details><summary>Method, sources and limits</summary>
      <p>Today: {data.meta.today}. IBX: {data.meta.ibx}; coordinates are placed where the right-of-way crosses each station’s street,
        accurate to roughly 100–200 m (Brooklyn Army Terminal is approximate, ~500 m). Walk access uses straight-line distance from the station,
        which overstates access slightly compared with a street network. Each 2020 census block is classified by its centroid; the occupied-housing
        and population shares of each block group are applied to that block group’s PopSim synthetic households and residents.</p>
      <p>PopSim households are copies of real ACS respondents placed by IPU; indicators carry ACS sampling error. Commute trips use LODES and are not
        linked to synthetic people. This is an accessibility counterfactual, not a ridership or travel-time forecast. Built {data.meta.built} from run {data.meta.run}.</p>
      <p><a href="https://ibx.mta.info/map">MTA IBX stations ↗</a> · <a href="https://ibx.mta.info/about">MTA IBX about ↗</a> · <a href="https://data.ny.gov/d/39hk-dx4f">MTA subway stations ↗</a> · <a href="https://lehd.ces.census.gov/data/">LODES ↗</a> · <a href="https://www.openstreetmap.org/copyright">© OpenStreetMap contributors</a></p>
    </details></section>
  </main></>
}

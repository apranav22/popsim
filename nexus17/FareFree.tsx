import React, {useEffect, useState} from 'react'
import './map.css'

// PopSim export (python -m popsim.farefree): MTA pilot results vs our method, citywide projection vs IBO.
type Model = {label:string, beta:number, mae_pp:number, pilot_weighted_pct:number}
type Route = {route:string, pre_weekday:number, observed_pct:number, observed_net_pct:number, fare_saved:number, stops:number,
  fare_mix_pct:Record<string, number>, catchment:Record<string, number>, pred:Record<string, number>}
type Group = {group:string, commuters:number, total:number, share_pct?:number, per_commuter?:number}
type Data = {meta:{built:string, run:string, catchment_ft:number, observed_source:string, system_growth_pct:number, fare_mix_source:string, fares:{full:number, reduced:number}},
  routes:Route[], observed_pilot_weighted_net_pct:number, models:Record<'M0'|'M1'|'M2', Model>,
  citywide:{fare_saved:number, fare_mix_pct:Record<string, number>, no_vehicle_pct:number, M0:number, M1:number, M2:number,
    IBO:{primary:number, low:number, high:number, annual_cost_billion:number, source:string}},
  benefits:{bus_commuters:number, annual_saving_total:number, reduced_share_pct:number, by_income_quintile:Group[], by_borough:Group[]}}

// dataviz reference palette: categorical slots 1-3 (validated all-pairs) + a neutral for the observed value
const SERIES = {observed:'#16332f', M0:'#2a78d6', M1:'#eb6834', M2:'#1baf7a'} as const
const NAMES = {observed:'Actual (MTA measured)', M0:'M0 · ex-ante elasticity', M1:'M1 · fare saved, calibrated', M2:'M2 · × PopSim car-free share'} as const
const pct = (v:number, d = 1) => `${v >= 0 ? '+' : ''}${v.toFixed(d)}%`
const fmt = (v:number) => Math.round(v).toLocaleString()

function Bars({routes, m0}:{routes:Route[], m0:(r:Route) => number}) {
  const keys = ['observed', 'M0', 'M1', 'M2'] as const
  const val = (r:Route, k:typeof keys[number]) => k === 'observed' ? r.observed_net_pct : k === 'M0' ? m0(r) : r.pred[k]
  const max = Math.max(35, ...routes.flatMap(r => keys.map(k => val(r, k))))
  const W = 760, H = 260, pad = 36, gw = (W - pad) / routes.length, bw = (gw - 18) / keys.length
  return <figure className="cfmap"><figcaption>Ridership change by route, net of systemwide growth (school months, weekday)</figcaption>
    <div className="legend">{keys.map(k => <span key={k} className="legend-item"><span className="sw" style={{background:SERIES[k]}}/> {NAMES[k]}</span>)}</div>
    <svg viewBox={`0 0 ${W} ${H + 30}`} role="img" aria-label="Observed vs predicted ridership change by route">
      {[0, 10, 20, 30].filter(t => t <= max).map(t => { const y = H - H * t / max
        return <g key={t}><line x1={pad} x2={W} y1={y} y2={y} stroke="#e3e9e6"/><text x={pad - 6} y={y + 4} textAnchor="end" fontSize="11" fill="#51645f">{t}%</text></g> })}
      {routes.map((r, i) => <g key={r.route}>
        {keys.map((k, j) => { const v = Math.max(0, val(r, k)), h = H * v / max, x = pad + i * gw + 9 + j * bw
          return <rect key={k} x={x} y={H - h} width={bw - 2} height={h} rx="3" fill={SERIES[k]}><title>{`${r.route} · ${NAMES[k]}: ${pct(val(r, k))}`}</title></rect> })}
        <text x={pad + i * gw + gw / 2} y={H + 18} textAnchor="middle" fontSize="13" fontWeight="650" fill="#16332f">{r.route}</text></g>)}
    </svg></figure>
}

export function FareFree() {
  const [data, setData] = useState<Data>(), [error, setError] = useState(''), [elasticity, setElasticity] = useState(0.4)
  useEffect(() => {
    fetch('/popsim/farefree.json').then(r => { if (!r.ok) throw Error(); return r.json() }).then(setData)
      .catch(() => setError('PopSim fare-free data not found. Run `python -m popsim.farefree --run baseline` in the popsim repo.'))
  }, [])
  if (error) return <main><section><h1>Fare-free buses</h1><p role="alert">{error}</p></section></main>
  if (!data) return <main><section><p role="status">Loading backtest…</p></section></main>
  const full = data.meta.fares.full, beta0 = 100 * elasticity / full
  const m0 = (r:Route) => beta0 * r.fare_saved
  const w = data.routes.reduce((s, r) => s + r.pre_weekday, 0)
  const m0Pilot = data.routes.reduce((s, r) => s + r.pre_weekday * m0(r), 0) / w
  const m0Mae = data.routes.reduce((s, r) => s + Math.abs(m0(r) - r.observed_net_pct), 0) / data.routes.length
  const m0City = beta0 * data.citywide.fare_saved
  const obs = data.observed_pilot_weighted_net_pct, ibo = data.citywide.IBO, b = data.benefits
  const low40 = b.by_income_quintile.slice(0, 2).reduce((s, q) => s + (q.share_pct ?? 0), 0)
  const rows:[string, number, number, number][] = [
    [`M0 · ex-ante, elasticity −${elasticity.toFixed(2)}`, m0Pilot, m0Mae, m0City],
    [data.models.M1.label, data.models.M1.pilot_weighted_pct, data.models.M1.mae_pp, data.citywide.M1],
    [data.models.M2.label, data.models.M2.pilot_weighted_pct, data.models.M2.mae_pp, data.citywide.M2]]
  return <><header><strong><i/> Nexus<span>17</span></strong><small>NYC / POLICY BACKTEST</small></header><main>
    <p className="eyebrow">SDG 11.2 · SDG 10 · PAST POLICY VS OUR METHOD</p>
    <h1>Would our method have predicted the fare-free bus pilot?</h1>
    <p className="intro">From September 2023 to August 2024 the MTA ran five bus routes fare-free, one per borough. We compare what MTA measured with
      what PopSim’s method predicts, then project citywide fare-free buses next to the Independent Budget Office’s estimate.</p>

    <section>
      <div className="flow">
        <article><b>{pct(obs)}</b>actual pilot ridership change, net of systemwide growth (MTA, ridership-weighted)</article>
        <article><b>{pct(m0Pilot)}</b>our ex-ante prediction with no pilot data (elasticity −{elasticity.toFixed(2)})</article>
        <article><b>{pct(m0City)} · {pct(data.citywide.M1)}</b>our citywide projection (ex-ante · calibrated on the pilot)</article>
        <article><b>{pct(ibo.primary, 0)}</b>IBO citywide assumption (range {ibo.low}–{ibo.high}%), ~${ibo.annual_cost_billion}B a year</article>
      </div>
      <label>Bus fare elasticity for the ex-ante model · −{elasticity.toFixed(2)}
        <input type="range" min="0.1" max="0.8" step="0.05" value={elasticity} onChange={e => setElasticity(+e.target.value)}/></label>
      <p className="note">Ridership change = elasticity ÷ ${full.toFixed(2)} × fare saved per boarding. Fare saved comes from each route’s actual pre-pilot
        fare mix: full fare saves ${full.toFixed(2)}, seniors/disability and Fair Fares save ${data.meta.fares.reduced.toFixed(2)}, while students and
        unlimited-pass holders already ride at no marginal cost. An elasticity near −{(obs / (100 * data.routes.reduce((s, r) => s + r.pre_weekday * r.fare_saved, 0) / w / full)).toFixed(2)} reproduces the pilot exactly.</p>
      <Bars routes={data.routes} m0={m0}/>
    </section>

    <section><h2>Route by route</h2>
      <table><thead><tr><th>Route</th><th>Weekday riders before</th><th>Actual</th><th>Actual net</th><th>Fare saved / boarding</th><th>Full-fare riders</th>
        <th>Car-free households (PopSim, ¼ mi)</th><th>M0</th><th>M1</th><th>M2</th></tr></thead>
        <tbody>{data.routes.map(r => <tr key={r.route}><td>{r.route}</td><td>{fmt(r.pre_weekday)}</td><td>{pct(r.observed_pct)}</td><td><b>{pct(r.observed_net_pct)}</b></td>
          <td>${r.fare_saved.toFixed(2)}</td><td>{(r.fare_mix_pct['Full Fare'] ?? 0).toFixed(0)}%</td><td>{r.catchment.no_vehicle_pct.toFixed(0)}%</td>
          <td>{pct(m0(r))}</td><td>{pct(r.pred.M1)}</td><td>{pct(r.pred.M2)}</td></tr>)}</tbody></table>
      <table><thead><tr><th>Method</th><th>Pilot overall</th><th>Actual</th><th>Avg route error</th><th>Citywide projection</th></tr></thead>
        <tbody>{rows.map(([name, pilot, mae, city]) => <tr key={name}><td>{name}</td><td>{pct(pilot)}</td><td>{pct(obs)}</td><td>±{mae.toFixed(1)} pts</td><td><b>{pct(city)}</b></td></tr>)}
          <tr><td>IBO primary estimate (June 2026)</td><td>uses +24% from the pilot</td><td>{pct(obs)}</td><td>not modeled by route</td><td><b>{pct(ibo.primary, 0)}</b> ({ibo.low}–{ibo.high}%)</td></tr></tbody></table>
      <p><b>What the backtest says.</b> The fare-mix method gets the pilot as a whole within a few points, even before seeing any pilot data, but it misses
        individual routes by about {data.models.M1.mae_pp.toFixed(0)} points: Q4 grew more and S46/S96 less than their fare mix implies. Adding PopSim car ownership
        (M2) does not fix that, so route-level differences come from something else (service, network, trip purposes). Citywide riders save about the same per
        boarding as pilot riders (${data.citywide.fare_saved.toFixed(2)} vs pilot routes ${(data.routes.reduce((s, r) => s + r.pre_weekday * r.fare_saved, 0) / w).toFixed(2)}),
        so on this evidence the pilot does not obviously overstate the citywide effect; our projections sit just under IBO’s 25% and inside its range.</p>
    </section>

    <section><p className="eyebrow">POPSIM · WHO SAVES</p><h2>Who would save money with citywide fare-free buses?</h2>
      <p>{fmt(b.bus_commuters)} PopSim residents commute by bus. At their per-ride fare (half price for 65+ and Fair Fares-eligible residents, {b.reduced_share_pct.toFixed(0)}% of bus commuters),
        commute trips alone come to about <b>${(b.annual_saving_total / 1e6).toFixed(0)}M a year</b>. The lowest-income 40% of households receive {low40.toFixed(0)}% of that.</p>
      <div className="columns">
        <table><thead><tr><th>Household income</th><th>Bus commuters</th><th>Share of savings</th></tr></thead>
          <tbody>{b.by_income_quintile.map(q => <tr key={q.group}><td>{q.group}</td><td>{fmt(q.commuters)}</td><td>{(q.share_pct ?? 0).toFixed(1)}%</td></tr>)}</tbody></table>
        <table><thead><tr><th>Borough</th><th>Bus commuters</th><th>Saving per commuter / year</th></tr></thead>
          <tbody>{b.by_borough.map(g => <tr key={g.group}><td>{g.group}</td><td>{fmt(g.commuters)}</td><td>${fmt(g.per_commuter ?? 0)}</td></tr>)}</tbody></table>
      </div>
      <p className="note">Commute trips only (2 a day, 250 days). Low-income and older New Yorkers make many non-work bus trips, so their share of the total is
        understated here, and lower-income workers are fewer and more often already pay half fare. Pass holders’ savings depend on whether they keep buying passes.</p>
    </section>

    <section><details><summary>Method, sources and limits</summary>
      <p>Actual: {data.meta.observed_source}; systemwide weekday growth +{data.meta.system_growth_pct}% in the same period, so each route’s net effect is
        (1 + route change) ÷ 1.06 − 1. MTA measured pilot ridership with passenger counters; fare-tap data cannot be used because riders did not tap.</p>
      <p>Fare mix: {data.meta.fare_mix_source}. Catchments: 2020 blocks within {data.meta.catchment_ft.toLocaleString()} ft of the route’s current GTFS stops, applied to PopSim synthetic
        households (stops may differ slightly from 2023 after network redesigns). Five routes is a small sample, so fitted parameters and errors are illustrative.</p>
      <p><a href="https://www.mta.info/document/177466">MTA pilot evaluation, June 2025 ↗</a> · <a href="https://www.ibo.nyc.gov/assets/ibo/downloads/pdf/infrastructure/2026/2026-june-next-stop.pdf">IBO, Next Stop (June 2026) ↗</a> · <a href="https://data.ny.gov/d/kv7t-n8in">MTA bus ridership ↗</a> · <a href="https://www.mta.info/guides/riding-the-bus/fare-free-bus-pilot">MTA pilot page ↗</a> · built {data.meta.built} from run {data.meta.run}</p>
    </details></section>
  </main></>
}

import React, {useEffect, useMemo, useRef, useState} from 'react'
import {INDICATORS} from './Ibx'
import './map.css'

// PopSim export (python -m popsim.route): every populated/employed 2020 block with its centroid in the map frame.
type Block = [number, number, number, number, number, number, number, number]  // tract, bg, hh, persons, jobs, x, y, ft to subway/SIR
type Stop = {name:string, x:number, y:number}
type Data = {meta:{run:string, built:string, viewBox:[number,number], ft_per_unit:number, today:string, boundaries:string, bg_fields:string[]},
  tracts:{id:string, b:string, d:string}[], boroughs:{name:string, x:number, y:number}[], subway:[number,number][],
  presets:Record<string, Stop[]>, bgs:number[][], blocks:Block[]}

const RADII = [[1320, '¼ mile · ~5 min walk'], [2640, '½ mile · ~10 min walk'], [5280, '1 mile · ~20 min walk']] as const
const GREEN = ['#e8f3ec', '#c3e0cc', '#93c7a5', '#5ea67d', '#2f7f5a', '#155d4d']
const BLUE = ['#e8f1fb', '#cde2fb', '#9ec5f4', '#6da7ec', '#3987e5', '#256abf', '#184f95']
const EMPTY = '#e3e9e6'
const fmt = (v:number) => Math.round(v).toLocaleString()
const pct = (a:number, b:number) => b ? 100 * a / b : 0
const shade = (scale:string[], v:number, max:number) => v <= 0 ? scale[0] : scale[Math.min(scale.length - 1, 1 + Math.floor((scale.length - 1) * Math.min(v / max, 0.9999)))]
const show = (v:number, unit:string) => unit === 'count' ? fmt(v) : unit === 'min' ? v.toFixed(1) : v.toFixed(1) + '%'

// The route lives in the URL hash so a drawn line can be shared: #route=x,y;x,y;...
function readHash():Stop[] {
  const m = location.hash.match(/route=([\d.,;-]+)/)
  if (!m) return []
  return m[1].split(';').map(pair => pair.split(',').map(Number)).filter(([x, y]) => Number.isFinite(x) && Number.isFinite(y))
    .map(([x, y], i) => ({name:`Station ${i + 1}`, x, y}))
}

export function RouteBuilder() {
  const [data, setData] = useState<Data>(), [error, setError] = useState('')
  const [stops, setStops] = useState<Stop[]>(readHash), [radius, setRadius] = useState(2640)
  const [zoom, setZoom] = useState('New York City'), [mapView, setMapView] = useState<'newly'|'with'|'today'>('newly')
  const [hover, setHover] = useState(-1), [drag, setDrag] = useState(-1)
  const svg = useRef<SVGSVGElement>(null)
  useEffect(() => {
    fetch('/popsim/route_builder.json').then(r => { if (!r.ok) throw Error(); return r.json() }).then(setData)
      .catch(() => setError('PopSim route data not found. Run `python -m popsim.route --run baseline` in the popsim repo.'))
  }, [])
  useEffect(() => {
    history.replaceState(null, '', stops.length ? '#route=' + stops.map(s => `${s.x.toFixed(1)},${s.y.toFixed(1)}`).join(';') : location.pathname + location.search)
  }, [stops])

  // zoom frames: bounding box of each borough's blocks
  const frames = useMemo(() => {
    if (!data) return {}
    const box:Record<string, number[]> = {'New York City': [0, 0, ...data.meta.viewBox]}
    const ext:Record<string, number[]> = {}
    for (const [t, , , , , x, y] of data.blocks) {
      const b = data.tracts[t].b, e = ext[b] ??= [x, y, x, y]
      e[0] = Math.min(e[0], x); e[1] = Math.min(e[1], y); e[2] = Math.max(e[2], x); e[3] = Math.max(e[3], y)
    }
    for (const [b, [x0, y0, x1, y1]] of Object.entries(ext)) {
      const pad = 15, w = x1 - x0 + 2 * pad, h = y1 - y0 + 2 * pad, side = Math.max(w, h)
      box[b] = [x0 - pad - (side - w) / 2, y0 - pad - (side - h) / 2, side, side]
    }
    return box
  }, [data])

  const r = useMemo(() => {
    if (!data) return undefined
    const nT = data.tracts.length, nS = stops.length, F = data.meta.bg_fields, R = radius / data.meta.ft_per_unit  // radius in map units
    const hh = new Float64Array(nT), today = new Float64Array(nT), withRoute = new Float64Array(nT), newly = new Float64Array(nT)
    const stHH = new Float64Array(nS), stNew = new Float64Array(nS), stJobs = new Float64Array(nS)
    const fh = {newly:new Float64Array(data.bgs.length), near:new Float64Array(data.bgs.length)}
    const fp = {newly:new Float64Array(data.bgs.length), near:new Float64Array(data.bgs.length)}
    const iH = F.indexOf('hh'), iP = F.indexOf('p')
    let jobs = 0
    for (const [t, g, h, p, j, x, y, dSub] of data.blocks) {
      const served = dSub <= radius
      let st = -1, best = R
      for (let s = 0; s < nS; s++) {  // nearest placed station within the walk radius
        const dx = x - stops[s].x, dy = y - stops[s].y
        if (Math.abs(dx) > best || Math.abs(dy) > best) continue
        const d = Math.hypot(dx, dy)
        if (d <= best) { best = d; st = s }
      }
      hh[t] += h
      if (served) today[t] += h
      if (served || st >= 0) withRoute[t] += h
      if (st < 0) continue
      jobs += j; stHH[st] += h; stJobs[st] += j
      if (!served) { newly[t] += h; stNew[st] += h }
      if (g < 0) continue  // block group with jobs but no synthetic households
      const sh = data.bgs[g][iH] ? h / data.bgs[g][iH] : 0, sp = data.bgs[g][iP] ? p / data.bgs[g][iP] : 0
      fh.near[g] += sh; fp.near[g] += sp
      if (!served) { fh.newly[g] += sh; fp.newly[g] += sp }
    }
    const group = (wH:ArrayLike<number>, wP:ArrayLike<number>) => {
      const sum = (w:ArrayLike<number>, k:string) => { const i = F.indexOf(k); let s = 0; for (let b = 0; b < data.bgs.length; b++) s += w[b] * data.bgs[b][i]; return s }
      return INDICATORS.map(([, , f]) => f(k => sum(wH, k), k => sum(wP, k)))
    }
    const ones = new Float64Array(data.bgs.length).fill(1)
    const share = (a:Float64Array) => Array.from(a, (v, i) => hh[i] > 0 ? pct(v, hh[i]) : -1)
    const newlyShare = share(newly), vals = newlyShare.filter(v => v > 0).sort((a, b) => a - b)
    let length = 0
    for (let s = 1; s < nS; s++) length += Math.hypot(stops[s].x - stops[s - 1].x, stops[s].y - stops[s - 1].y) * data.meta.ft_per_unit
    const total = (a:Float64Array) => a.reduce((x, y) => x + y, 0)
    return {today:share(today), withRoute:share(withRoute), newlyShare, newlyMax:Math.max(vals.length ? vals[Math.floor(0.98 * (vals.length - 1))] : 1, 1),
      newly:group(fh.newly, fp.newly), near:group(fh.near, fp.near), city:group(ones, ones), jobs, stHH, stNew, stJobs, miles:length / 5280,
      totals:{hh:total(hh), today:total(today), withRoute:total(withRoute)}}
  }, [data, stops, radius])

  if (error) return <main><section><h1>Draw a route</h1><p role="alert">{error}</p></section></main>
  if (!data || !r) return <main><section><p role="status">Loading PopSim city model…</p></section></main>

  const point = (e:React.PointerEvent) => {
    const p = new DOMPoint(e.clientX, e.clientY).matrixTransform(svg.current!.getScreenCTM()!.inverse())
    return {x:Math.round(p.x * 10) / 10, y:Math.round(p.y * 10) / 10}
  }
  const renumber = (list:Stop[]) => list.map((s, i) => s.name.startsWith('Station ') ? {...s, name:`Station ${i + 1}`} : s)
  const add = (e:React.PointerEvent) => { if (drag < 0 && e.button === 0) setStops(renumber([...stops, {name:'Station ', ...point(e)}])) }
  const remove = (i:number) => { setStops(renumber(stops.filter((_, j) => j !== i))); setHover(-1) }
  const frame = frames[zoom] ?? [0, 0, ...data.meta.viewBox], scale = frame[2] / data.meta.viewBox[0]  // keep markers a constant screen size
  const R = radius / data.meta.ft_per_unit
  const values = mapView === 'newly' ? r.newlyShare : mapView === 'with' ? r.withRoute : r.today
  const fill = (v:number) => v < 0 ? EMPTY : mapView === 'newly' ? shade(GREEN, v, r.newlyMax) : shade(BLUE, v, 100)
  const near = radius === 2640 ? '½ mile' : radius === 1320 ? '¼ mile' : '1 mile'
  const hs = hover >= 0 && hover < stops.length ? stops[hover] : undefined

  return <><header><strong><i/> Nexus<span>17</span></strong><small>NYC / ROUTE COUNTERFACTUAL</small></header><main>
    <p className="eyebrow">SDG 11.2 · ACCESS TO PUBLIC TRANSPORT · POPSIM DEMO</p>
    <h1>Draw a route. See who it serves.</h1>
    <p className="intro">Click the map to place stations; they join in the order you place them. Drag a station to move it, right-click to remove it.
      Every PopSim synthetic household within walking distance is counted, and those with no subway or SIR station within that distance today are newly served.</p>

    <section>
      <div className="bar">
        <label>Zoom<select value={zoom} onChange={e => setZoom(e.target.value)}>{Object.keys(frames).map(z => <option key={z}>{z}</option>)}</select></label>
        <label>Walking distance<select value={radius} onChange={e => setRadius(+e.target.value)}>{RADII.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select></label>
        <label>Map shows<select value={mapView} onChange={e => setMapView(e.target.value as typeof mapView)}>
          <option value="newly">Newly served by your route · share of households</option>
          <option value="with">Within walk of rapid transit · with your route</option>
          <option value="today">Within walk of rapid transit · today</option></select></label>
        <label>Start from<select value="" onChange={e => { if (e.target.value) setStops(data.presets[e.target.value]) }}>
          <option value="">Choose a preset…</option>{Object.keys(data.presets).map(p => <option key={p}>{p}</option>)}</select></label>
        <button disabled={!stops.length} onClick={() => remove(stops.length - 1)}>Undo last station</button>
        <button disabled={!stops.length} onClick={() => setStops([])}>Clear route</button>
      </div>
      <div className="flow">
        <article><b>{fmt(r.newly[0])}</b>households newly within {near} of rapid transit ({fmt(r.newly[1])} residents)</article>
        <article><b>{fmt(r.near[0])}</b>households within {near} of your stations</article>
        <article><b>{fmt(r.jobs)}</b>jobs within {near} of your stations (LODES 2024)</article>
        <article><b>{pct(r.totals.today, r.totals.hh).toFixed(1)}% → {pct(r.totals.withRoute, r.totals.hh).toFixed(1)}%</b>NYC households within walk of rapid transit · {stops.length} stations · {r.miles.toFixed(1)} mi</article>
      </div>
      <figure className="cfmap routemap">
        <svg ref={svg} viewBox={frame.join(' ')} role="img" aria-label="Route builder map: click to add a station"
          onPointerUp={add} onPointerMove={e => { if (drag >= 0) setStops(stops.map((s, i) => i === drag ? {...s, ...point(e)} : s)) }}
          onPointerLeave={() => setDrag(-1)}>
          {data.tracts.map((t, i) => <path key={t.id} d={t.d} fill={fill(values[i])}/>)}
          {data.boroughs.map(b => <text key={b.name} x={b.x} y={b.y} className="borolabel" fontSize={16 * scale}>{b.name}</text>)}
          {data.subway.map(([x, y], i) => <circle key={i} cx={x} cy={y} r={1.6 * scale} className="subway"/>)}
          {stops.map((s, i) => <circle key={'c' + i} cx={s.x} cy={s.y} r={R} className={'catchment' + (hover === i ? ' hover' : '')}/>)}
          {stops.length > 1 && <><polyline points={stops.map(s => `${s.x},${s.y}`).join(' ')} className="ibxline casing" style={{strokeWidth:8 * scale}}/>
            <polyline points={stops.map(s => `${s.x},${s.y}`).join(' ')} className="ibxline" style={{strokeWidth:4 * scale}}/></>}
          {stops.map((s, i) => <circle key={'s' + i} cx={s.x} cy={s.y} r={(hover === i ? 8 : 6) * scale} className="station" style={{strokeWidth:3 * scale}}
            onPointerDown={e => { e.stopPropagation(); (e.target as Element).setPointerCapture(e.pointerId); setDrag(i) }}
            onPointerUp={e => { e.stopPropagation(); setDrag(-1) }}
            onContextMenu={e => { e.preventDefault(); remove(i) }}
            onPointerEnter={() => setHover(i)} onPointerLeave={() => setHover(-1)}><title>{s.name}</title></circle>)}
        </svg>
        <div className="legend">{mapView === 'newly'
          ? <><span>0%</span>{GREEN.map(c => <span className="sw" key={c} style={{background:c}}/>)}<span>{r.newlyMax.toFixed(0)}%+ newly served</span></>
          : <><span>0%</span>{BLUE.map(c => <span className="sw" key={c} style={{background:c}}/>)}<span>100% within walk</span></>}
          <span className="subwaykey"/> <span>subway / SIR station today</span></div>
      </figure>
      <p className="tract">{hs ? <><b>{hs.name}</b> · {fmt(r.stHH[hover])} households within walk · {fmt(r.stNew[hover])} newly served · {fmt(r.stJobs[hover])} jobs</>
        : stops.length ? 'Hover a station for its catchment.' : 'Click anywhere on the map to place the first station, or start from a preset.'}</p>
    </section>

    {stops.length > 0 && <>
      <section><h2>Who does your route serve?</h2>
        <p>Indicators from PopSim synthetic households and residents (ACS 2020–24 PUMS records placed in block groups), weighted by the share of
          each block group within walk of a station. A block counts toward its nearest station only.</p>
        <table><thead><tr><th>Indicator</th><th>Newly served</th><th>Within walk of your stations</th><th>New York City</th></tr></thead>
          <tbody>{INDICATORS.map(([label, key, , unit], i) => <tr key={key}><td>{label}</td><td><b>{r.newly[0] > 0 ? show(r.newly[i], unit) : '–'}</b></td>
            <td>{r.near[0] > 0 ? show(r.near[i], unit) : '–'}</td><td>{show(r.city[i], unit)}</td></tr>)}</tbody></table>
      </section>
      <section><h2>Stations</h2>
        <table><thead><tr><th>Station</th><th>Within walk</th><th>Newly served</th><th>Jobs</th><th></th></tr></thead>
          <tbody>{stops.map((s, i) => <tr key={i} onMouseEnter={() => setHover(i)} onMouseLeave={() => setHover(-1)}>
            <td>{s.name}</td><td>{fmt(r.stHH[i])}</td><td>{fmt(r.stNew[i])}</td><td>{fmt(r.stJobs[i])}</td>
            <td><button onClick={() => remove(i)} aria-label={'Remove ' + s.name}>Remove</button></td></tr>)}</tbody></table>
        <p>Share this route: copy the page URL; the stations are stored in it.</p>
      </section>
    </>}

    <section><details><summary>Method, sources and limits</summary>
      <p>Today: {data.meta.today}. Walk access is straight-line distance from each station point to each 2020 census block centroid, which
        overstates access slightly compared with a street network; water and bridges are ignored. Each block’s share of its block group’s
        occupied housing units and residents (2020 PL) is applied to that block group’s PopSim synthetic households and residents.
        Jobs are LODES 2024 workplace counts.</p>
      <p>This measures who is within walking distance of a station, not ridership, travel time, frequency, cost or whether a route is buildable.
        PopSim households are copies of real ACS respondents placed by IPU; indicators carry ACS sampling error. Built {data.meta.built} from run {data.meta.run}.</p>
    </details></section>
  </main></>
}

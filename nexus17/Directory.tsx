import React, {useEffect, useMemo, useState} from 'react'
import {usePolicies} from './usePolicies'
import {evaluate,ENGLISH,LANGUAGE_PATCH} from './policyGraph'
import {CounterfactualMap, blockedHouseholds, loadAccessMap, type MapData} from './CounterfactualMap'
import './directory.css'

type Answer = 'Available' | 'Blocked' | 'Unknown'
type Population = {id:string, access:Record<string,Answer>}[]
const source = 'https://data.cityofnewyork.us/resource/kvhd-5fmu.json'
const channels = ['Online','Mail','In person','Phone','Documents ready',ENGLISH]
const fixture:Population = [
  {id:'Example A', access:{Online:'Blocked', Mail:'Blocked', 'In person':'Blocked', Phone:'Blocked'}},
  {id:'Example B', access:{Online:'Available','In person':'Available'}},
  {id:'Example C', access:{}}
]
export function Directory(){
 const {programs,status,refresh}=usePolicies()
 const [query,search]=useState(''),[category,filter]=useState(''),[id,select]=useState('')
 const [enabled,setEnabled]=useState<string[]>([]),[run,setRun]=useState(false),[patch,setPatch]=useState('')
 const [population,setPopulation]=useState<Population>(fixture),[filename,setFilename]=useState('Illustrative population'),[error,setError]=useState('')
 const [popsim,setPopsim]=useState<MapData>(),[sort,setSort]=useState('directory'),[ibx,setIbx]=useState<Record<string,number>>(),[snap,setSnap]=useState<{gap:Record<string,number>,gap_with_barrier_130:number}>(),[language,setLanguage]=useState(false)
 useEffect(()=>{loadAccessMap().then(setPopsim).catch(()=>{});fetch('/popsim/ibx_summary.json').then(r=>r.ok?r.json():undefined).then(setIbx).catch(()=>{});fetch('/popsim/snap_summary.json').then(r=>r.ok?r.json():undefined).then(setSnap).catch(()=>{})},[])
 const demo=useMemo(()=>new Map(popsim?programs.map(program=>[program.id,blockedHouseholds(popsim,program.graph,Object.keys(program.channels),language)]):[]),[popsim,programs,language])
 const evidence=popsim?.channels??[]
 function badge(program:typeof programs[number]){
  const result=demo.get(program.id),routes=Object.keys(program.channels)
  if(!result)return null
  if(!routes.length)return <small className="popsim none">PopSim demo · no published application route in the record</small>
  if(result.blocked)return <small className="popsim">PopSim demo · {result.blocked.toLocaleString()} households ({(100*result.blocked/result.total).toFixed(1)}%) blocked from every published route</small>
  const gaps=routes.filter(route=>!evidence.includes(route))
  return <small className="popsim none">PopSim demo · no confirmed barrier{gaps.length?` (no PopSim evidence for ${gaps.join(', ')})`:''}</small>
 }
 const selected=programs.find(program=>program.id===id)
 const matches=programs.filter(program=>(!category||category===program.category)&&(program.name+' '+program.alias+' '+program.summary).toLowerCase().includes(query.toLowerCase()))
 if(sort==='blocked')matches.sort((a,b)=>(demo.get(b.id)?.blocked??0)-(demo.get(a.id)?.blocked??0))
 function reset(){setRun(false);setPatch('')}
 async function upload(file:File){
  try{
   const rows:unknown=JSON.parse(await file.text())
   if(!Array.isArray(rows)||!rows.length||rows.some(row=>!row||typeof row.id!=='string'||!row.id.trim()||!row.access||typeof row.access!=='object'||Array.isArray(row.access)||Object.entries(row.access).some(([key,value])=>!channels.includes(key)||!['Available','Blocked','Unknown'].includes(String(value))))||new Set(rows.map(row=>row.id)).size!==rows.length)throw Error()
   setPopulation(rows);setFilename(file.name);setError('');reset()
  }catch{setError('Use the JSON example below. Each household needs a unique text ID and valid channel values.')}
 }
 const results=selected?population.map(row=>{
  const baseline=evaluate(selected.graph,row.access,enabled,'',language)
  return {id:row.id,before:baseline.status,first:baseline.first,blockers:baseline.blockers,after:evaluate(selected.graph,row.access,enabled,patch,language).status}
 }):[]
 return <><header><strong><i/> Nexus<span>17</span></strong><small>NYC / POLICY ANALYSIS</small></header><main>
 <p className="eyebrow">FOR SERVICE DELIVERY TEAMS</p><h1>Where does access break down?</h1>
 <p className="intro">Choose a city program, test how households could reach it, and see who gains access when one route changes.</p>
 {!selected?<section>{ibx&&<a className="demo programlist-demo" href="?view=ibx"><p className="eyebrow">POLICY DEMO · SDG 11.2 · INFRASTRUCTURE COUNTERFACTUAL</p><b>Interborough Express (IBX)</b><small>{ibx.newly_households.toLocaleString()} PopSim households ({ibx.newly_persons.toLocaleString()} residents) newly within a {ibx.catchment} walk of rapid transit · {ibx.near_households.toLocaleString()} households and {ibx.jobs_near.toLocaleString()} jobs near its {ibx.stations} stations. Open the map →</small></a>}<a className="demo programlist-demo" href="?view=route"><p className="eyebrow">POLICY DEMO · SDG 11.2 · DRAW YOUR OWN ROUTE</p><b>Route builder</b><small>Place stations anywhere in the city and see which PopSim households, residents and jobs your line would bring within walking distance of rapid transit →</small></a>{snap&&<a className="demo programlist-demo" href="?view=snap"><p className="eyebrow">POLICY DEMO · SDG 2 · ZERO HUNGER</p><b>SNAP enrollment gap</b><small>{snap.gap['130'].toLocaleString()} PopSim households at or below 130% of poverty not receiving SNAP · {snap.gap_with_barrier_130.toLocaleString()} face a modeled access barrier. Trace a case and test a counterfactual →</small></a>}<a className="demo programlist-demo" href="?view=farefree"><p className="eyebrow">POLICY BACKTEST · FARE-FREE BUSES</p><b>Would our method have predicted the 2023–24 fare-free bus pilot?</b><small>MTA’s measured ridership on the five pilot routes vs PopSim’s method, then citywide fare-free buses next to IBO’s +25% estimate and who would save. Open →</small></a><h2>Choose a program</h2><div className="bar"><label>Find by name or need<input placeholder="Try childcare, SNAP or rent" value={query} onChange={event=>search(event.target.value)}/></label><label>Service area<select value={category} onChange={event=>filter(event.target.value)}><option value="">All services</option>{Array.from(new Set(programs.map(row=>row.category))).sort().map(key=><option key={key}>{key}</option>)}</select></label><label>Sort<select value={sort} onChange={event=>setSort(event.target.value)}><option value="directory">Directory order</option><option value="blocked" disabled={!popsim}>Most households blocked (PopSim demo)</option></select></label><label><span><input type="checkbox" checked={language} onChange={event=>{setLanguage(event.target.checked);reset()}}/> Model English-language barrier</span></label></div>
 <p>{matches.length} of {programs.length} programs · NYC Benefits Platform · {status} <button onClick={refresh}>Refresh policies</button></p>
 <div className="programlist">{matches.map(program=><button key={program.id} onClick={()=>{select(program.id);setEnabled(Object.keys(program.channels));reset();setError('')}}><b>{program.name}</b><small>{program.summary}</small>{badge(program)}{snap&&program.alias.includes('SNAP')&&<small className="popsim">PopSim SNAP gap · {snap.gap['130'].toLocaleString()} households at or below 130% of poverty not receiving SNAP; {snap.gap_with_barrier_130.toLocaleString()} face a modeled access barrier</small>}</button>)}</div>{!matches.length&&<p>Try another name or service area.</p>}</section>:<>
 <button onClick={()=>select('')}>← Program directory</button><section><p className="eyebrow">{selected.category}</p><h2>{selected.name}</h2><p>{selected.summary}</p><small>{selected.agency} · Source updated {selected.updated}</small>
 {selected.alias.includes('SNAP')&&<p><a href="?view=snap">Open the detailed SNAP process simulator →</a> · <a href="?view=snap#snap-gap">Who is screened eligible but not enrolled (PopSim) →</a></p>}
 <h3>Generated access graph</h3><p>The graph groups published channels as potential alternatives. Review the evidence and adjust routes for your scenario.</p>
 <p>{selected.graph.checks.map(node=>node.key+' → ')}Any enabled route → Access result</p>{selected.proof&&<details><summary>Document evidence {selected.graph.unresolved?'· interpretation unknown':''}</summary><p>{selected.proof}</p></details>}
 {Object.entries(selected.channels).map(([key,excerpt])=><details key={key}><summary>{key} instructions{selected.graph.routes.checks.find(node=>node.key===key)?.language?' · language support stated':' · no language support stated'}</summary><p>{excerpt}…</p></details>)}
 <div className="bar">{Object.keys(selected.channels).map(key=><label key={key}><span><input type="checkbox" checked={enabled.includes(key)} onChange={()=>{setEnabled(enabled.includes(key)?enabled.filter(item=>item!==key):[...enabled,key]);reset()}}/> {key}</span></label>)}<label><span><input type="checkbox" checked={language} onChange={event=>{setLanguage(event.target.checked);reset()}}/> Model English-language barrier</span></label></div>
 {language&&<p className="note">English-language barrier on: a route with no language support stated in its city record is treated as unusable for limited-English households (PopSim: no household member 14+ speaks English very well, ACS LNGI). This is a modeling assumption, not a measured outcome; use the counterfactual below to test adding language support.</p>}
 {!Object.keys(selected.channels).length&&<p>Channel evidence is missing in this record. Route coverage is unknown.</p>}<a href={source+'?unique_id_number='+encodeURIComponent(id)}>Full city record ↗</a></section>
 {<section><h2>Test a population</h2><p>{filename} · {population.length} households</p><div className="bar"><button className="primary" onClick={()=>setRun(true)}>Run access scenario →</button><button onClick={async()=>{const response=await fetch('/popsim/directory_population.json');if(response.ok)void upload(new File([await response.text()],'PopSim sample (synthetic households).json'))}}>Use PopSim sample</button><label className="upload">Import population JSON<input type="file" accept=".json" onChange={event=>{if(event.target.files?.[0])void upload(event.target.files[0]);event.target.value=''}}/></label></div>{error&&<p role="alert">{error}</p>}<details><summary>Population format and assumptions</summary><p>Each row describes one household’s ability to complete each selected route for this program. Omitted channels are unknown. One available route is enough in this model. The result measures modeled route access; eligibility and enrollment require separate evidence.</p><pre>{JSON.stringify(fixture[1],null,2)}</pre><p>Upload a JSON array of rows like this one.</p></details></section>}
 {run&&<section aria-live="polite"><h2>Where do households get stuck?</h2><div className="flow">{(['Available','Blocked','Unknown'] as Answer[]).map(status=><article key={status}><b>{results.filter(row=>row.before===status).length}</b>{status}</article>)}</div><p>Baseline across {results.length} households, using {enabled.join(' or ')}.</p>
 <label>Test one change<select value={patch} onChange={event=>setPatch(event.target.value)}><option value="">Choose a change</option>{enabled.map(key=><option key={key} value={key}>Make {key} available to every household</option>)}{language&&selected.graph.routes.checks.filter(node=>enabled.includes(node.key)&&!node.language).map(node=><option key={'lang'+node.key} value={LANGUAGE_PATCH+node.key}>Add language support to {node.key}</option>)}</select></label>
 {patch&&<p><b>{results.filter(row=>row.before==='Blocked'&&row.after==='Available').length} blocked households gain a route.</b> {results.filter(row=>row.before==='Unknown'&&row.after==='Available').length} previously unknown households have a modeled route under this assumption.</p>}
 <details><summary>Inspect household results</summary>{results.map((row,index)=><p key={row.id}><b>{row.id}</b> · {row.before}{patch?' → '+row.after:''}<br/><small>{'First confirmed blocker: '+(row.first||'undetermined or none')+' · All blocked stages: '+(row.blockers.join(', ')||'none')+' · '}{[...enabled,...(language?[ENGLISH]:[])].map(key=>key+' · '+(population[index].access[key]||'Unknown')).join(' / ')}</small></p>)}</details></section>}
 {run&&<CounterfactualMap graph={selected.graph} enabled={enabled} patch={patch} program={selected.name} language={language}/>}</>}
 <p><a href="?view=snap">SNAP case analysis, SDGs and 311 evidence</a> · <a href="http://127.0.0.1:5188/graph.html">Graph lab</a></p></main></>
}

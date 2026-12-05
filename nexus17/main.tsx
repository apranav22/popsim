import React,{useState,useEffect} from 'react'
import {createRoot} from 'react-dom/client'
import './style.css'
import {Directory} from './Directory'
import {Ibx} from './Ibx'
import {RouteBuilder} from './RouteBuilder'
import {SnapGap} from './SnapGap'
import {FareFree} from './FareFree'

const goals='No Poverty|Zero Hunger|Good Health and Well-being|Quality Education|Gender Equality|Clean Water and Sanitation|Affordable and Clean Energy|Decent Work and Economic Growth|Industry, Innovation and Infrastructure|Reduced Inequalities|Sustainable Cities and Communities|Responsible Consumption and Production|Climate Action|Life Below Water|Life on Land|Peace, Justice and Strong Institutions|Partnerships for the Goals'.split('|')
const colors='#e5243b #dda63a #4c9f38 #c5192d #ff3a21 #26bde2 #fcc30b #a21942 #fd6925 #dd1367 #fd9d24 #bf8b2e #3f7e44 #0a97d9 #56c02b #00689d #19486a'.split(' ')
const hra='https://www.nyc.gov/site/hra/help/snap-application-frequently-asked-questions.page'
const endpoint='https://data.cityofnewyork.us/resource/erm2-nwe9.json'
type Case={id:string,source:string,borough?:string,age_band?:string} & Record<string,unknown>
type Trace={steps:Record<string,boolean|null>,routes:Record<string,boolean|null>,first:string|null,blockers:string[],status:boolean|null,time_ok:boolean|null}
type Result={baseline:Trace,scenario:Trace}
type Report={unique_key:string,created_date:string,borough:string,complaint_type:string,agency:string}
const state=(value:unknown)=>value===true?'Pass':value===false?'Blocked':'Unknown'
async function api(path:string,body?:unknown){
 const response=await fetch('/api/'+path,body?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}:{})
 const data=await response.json()
 if(!response.ok)throw Error(typeof data.detail==='string'?data.detail:'Invalid request')
 return data
}
function App(){
 const [cases,setCases]=useState<Case[]>([]),[name,setName]=useState(''),[goal,setGoal]=useState(1)
 const [borough,setBorough]=useState(''),[age,setAge]=useState(''),[id,setId]=useState('')
 const [result,setResult]=useState<Result|null>(null),[error,setError]=useState(''),[field,setField]=useState('available_minutes'),[value,setValue]=useState('45')
 const [applied,setApplied]=useState(''),[feed,setFeed]=useState<{mode:string,rows:Report[]}>({mode:'Loading NYC Open Data…',rows:[]})
 const [busy,setBusy]=useState(false)
 const matches=cases.filter(row=>(!borough||row.borough===borough)&&(!age||row.age_band===age))
 const selected=matches.find(row=>row.id===id)||matches[0]
 function reset(){setResult(null);setApplied('');setError('')}
 async function ingest(file?:File){
 setBusy(true);reset()
 try{const content=file?await file.text():await (await fetch('/fixture.csv')).text()
 const rows=await api('import',{content,format:file?file.name.split('.').pop()?.toLowerCase():'csv'})
 setCases(rows);setName(file?.name||'Illustrative fixture');setBorough('');setAge('');setId('')
 }catch(err){setError(String(err))}finally{setBusy(false)}
 }
 useEffect(()=>{void ingest();api('reports').then(setFeed).catch(()=>setFeed({mode:'Feed unavailable',rows:[]}))},[])
 async function run(patched=false){
 setBusy(true);setError('')
 try{const override=field.endsWith('minutes')?Number(value):value==='true'
 if(patched && field.endsWith('minutes') && (!value.trim()||!Number.isFinite(override)))throw Error('Enter a duration in minutes.')
 setResult(await api('simulate',{record:selected,patch:patched?{[field]:override}:{}}));setApplied(patched?field+' = '+override:'')
 }catch(err){setError(String(err))}finally{setBusy(false)}
 }
 return <><header><strong><i/> Nexus<span>17</span></strong><small>NYC / SERVICE OBSERVATORY</small></header><main><p className="eyebrow">POLICY SIMULATION WORKSPACE</p><h1>Service pathways</h1><p className="intro">Trace an application through NYC services and test how a change in access affects its path.</p>
 <section><div className="heading"><h2>Case intake</h2><a href="/fixture.csv" download>Download sample CSV ↓</a></div><div className="bar"><label className="upload">Import CSV / JSON<input disabled={busy} type="file" accept=".csv,.json" onChange={event=>{if(event.target.files?.[0])void ingest(event.target.files[0]);event.target.value=''}}/></label><button disabled={busy} onClick={()=>ingest()}>Use fixture</button><button disabled={busy} onClick={async()=>{const text=await (await fetch('/popsim/snap_cases.csv')).text();void ingest(new File([text],'PopSim SNAP cases.csv'))}}>Use PopSim cases</button><span>{name} · {cases.length} cases</span></div>
 <details><summary>Import contract</summary><p>Use a UTF-8 CSV with headers or a JSON array of flat objects. Each case needs a unique text id and a text source. Optional borough and age_band support filtering. Use the sample headers for all fields. Flags accept true, false or missing (JSON null or an empty CSV cell). available_minutes and visit_minutes are nonnegative minutes for the center route. Each route flag describes feasible access. proof_ready covers the requested documents. decision_received records receipt of HRA’s decision.</p></details></section>
 <section><label>SDG coverage<select disabled={busy} value={goal} onChange={event=>{setGoal(+event.target.value);reset()}}>{goals.map((title,index)=><option key={title} value={index}>{index+1} · {title} — {index===1?'SNAP pathway':'Unknown'}</option>)}</select></label>
 <div className="spectrum">{goals.map((title,index)=><button disabled={busy} aria-label={title} aria-pressed={goal===index} title={title} key={title} style={{background:colors[index]}} onClick={()=>{setGoal(index);reset()}}>{index+1}</button>)}</div>
 {goal!==1?<p>Coverage unknown for {goals[goal]}. Select Zero Hunger to explore SNAP.</p>:<><h2>SNAP application pathway</h2><div className="bar">{[['Borough','borough',borough,setBorough],['Age band','age_band',age,setAge]].map(([label,key,current,update]:any)=><label key={key}>{label}<select disabled={busy} value={current} onChange={event=>{update(event.target.value);reset()}}><option value="">All</option>{Array.from(new Set(cases.map(row=>String(row[key]||'')).filter(Boolean))).map(option=><option key={option}>{option}</option>)}</select></label>)}<label>Case<select disabled={busy} value={selected?.id||''} onChange={event=>{setId(event.target.value);reset()}}>{matches.map(row=><option key={row.id}>{row.id}</option>)}</select></label><button className="primary" disabled={!selected||busy} onClick={()=>run()}>Simulate pathway →</button></div><p>{matches.length} matching cases · {selected?.source}</p></>}</section>
 {goal===1&&<SnapGap/>}
 {error&&<p role="alert">{error}</p>}
 {result&&<section><p className="eyebrow">MODEL TRACE / {selected.id}</p><h2>{applied?'Patched pathway':'Baseline pathway'} · {state(result.scenario.status)}</h2><div className="flow">{Object.entries(result.scenario.steps).map(([label,status])=><article key={label}><small>{state(status)}</small><b>{label}</b></article>)}</div><p>First known failure in model order · <b>{result.scenario.first||'None'}</b></p><p>All blocked stages · {result.scenario.blockers.join(', ')||'None'}</p><details open><summary>Proof delivery alternatives</summary><p>When documents are requested, proof must be ready and at least one route feasible. Center visits also require sufficient time under the scenario assumption.</p><p>Proof ready · {state(selected.proof_ready)} (baseline). Center time · {state(result.scenario.time_ok)}. Imported budget / visit · {String(selected.available_minutes??'?')} / {String(selected.visit_minutes??'?')} minutes.</p>{Object.entries(result.scenario.routes).map(([route,status])=><span className="chip" key={route}>{route} · {state(status)}</span>)}</details>
 <h3>Counterfactual patch</h3><div className="bar"><label>Change one assumption<select value={field} onChange={event=>{setField(event.target.value);setValue(event.target.value.endsWith('minutes')?'45':'true')}}>{'available_minutes visit_minutes application interview docs_required proof_ready mobile fax center cbo mail decision_received'.split(' ').map(key=><option key={key}>{key}</option>)}</select></label><label>New value{field.endsWith('minutes')?<input type="number" min="0" value={value} onChange={event=>setValue(event.target.value)}/>:<select value={value} onChange={event=>setValue(event.target.value)}><option>true</option><option>false</option></select>}</label><button disabled={busy} onClick={()=>run(true)}>Rerun scenario →</button></div>{applied&&<p>{applied} · Baseline {state(result.baseline.status)} → Scenario {state(result.scenario.status)}. Modeled change only.</p>}</section>}
 <div className="columns"><section><p className="eyebrow">PROVENANCE / 05 DEC 2026</p><h2>Policy evidence</h2><p>HRA specifies an interview and household-specific proof. Its FAQ lists mobile upload, fax, a SNAP center, a community organization and mail.</p><blockquote>“Your application will be reviewed by an HRA worker.”</blockquote><a href={hra}>HRA application procedure ↗</a><p>ACCESS NYC explains who decides eligibility. The final stage tracks notice receipt and requires case evidence.</p><blockquote>“The administering agency will determine final eligibility”</blockquote><a href="https://access.nyc.gov/eligibility/">Official benefits screener ↗</a></section>
 <section><p className="eyebrow">OBSERVED / CITYWIDE</p><h2>311 service requests</h2><small>{feed.mode}</small>{feed.rows.map(row=><p className="report" key={row.unique_key}><b>{row.complaint_type}</b><br/>{row.created_date.slice(0,10)} · {row.borough} · {row.agency} · #{row.unique_key}</p>)}<p>Reports describe citywide complaints. Individual SNAP traces use only imported case inputs.</p><a href={endpoint}>Public records ↗</a> · <a href="https://data.cityofnewyork.us/api/views/erm2-nwe9">Dataset metadata ↗</a></section></div></main></>
}
const view=new URLSearchParams(location.search).get('view')
createRoot(document.getElementById('root')!).render(view==='snap'?<><a className="backlink" href="/">← Program directory</a><App/></>:view==='ibx'?<><a className="backlink" href="/">← Program directory</a><Ibx/></>:view==='farefree'?<><a className="backlink" href="/">← Program directory</a><FareFree/></>:view==='route'?<><a className="backlink" href="/">← Program directory</a><RouteBuilder/></>:<Directory/>)


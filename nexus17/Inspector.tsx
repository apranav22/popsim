import React,{useEffect,useState} from 'react'
import {usePolicies,type Program} from './usePolicies'
type Result={program:Program,branches:Record<string,string>,stages:Record<string,string>,blockers:string[],first:string|null,status:string}
export function Inspector(){
 const {programs,status,refresh}=usePolicies()
 const [id,select]=useState(''),[raw,setRaw]=useState(''),[facts,setFacts]=useState<Record<string,string>>({}),[result,setResult]=useState<Result>(),[error,setError]=useState(''),[language,setLanguage]=useState(false)
 useEffect(()=>{
  let active=true
  async function inspect(){
   setResult(undefined);setError('')
   if(!id&&!raw)return
   try{
    let record
    if(raw){record=JSON.parse(raw)}else{
      const response=await fetch('https://data.cityofnewyork.us/resource/kvhd-5fmu.json?unique_id_number='+encodeURIComponent(id))
      if(!response.ok)throw Error('City record unavailable')
      ;[record]=await response.json()
    }
    const response=await fetch('/api/inspect-policy',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({record,facts,language})})
    if(!response.ok)throw Error('Check the NYC record fields.')
    const data=await response.json()
    if(active)setResult(data)
   }catch(reason){if(active)setError(String(reason))}
  }
  void inspect()
  return ()=>{active=false}
 },[id,raw,facts,language])
 return <section><h2>Inspect a generated policy</h2><p>City record → source fields → possible routes and required checks → household trace.</p><label>NYC source record<select value={id} onChange={event=>{select(event.target.value);setRaw('');setFacts({})}}><option value="">Choose a program</option>{programs.map(program=><option key={program.id} value={program.id}>{program.name}</option>)}</select></label><small>{status} </small><button onClick={refresh}>Refresh directory</button>
 <details><summary>Try a new NYC-format record</summary><textarea aria-label="New policy JSON" rows={5} placeholder='{"unique_id_number":"demo","program_name":"Example","how_to_apply_or_enroll_online":"Apply online."}' value={raw} onChange={event=>{setRaw(event.target.value);select('');setFacts({})}}/></details>
 {error&&<p role="alert">{error}</p>}
 {result&&<><h3>{result.program.name}</h3><small>{raw?'User-provided record':'Fetched NYC record'} · revision {result.program.revision}</small>
 <p>Model order · {Object.keys(result.stages).join(' → ')}</p>
 <div className="flow">{[...result.program.graph.checks,...result.program.graph.routes.checks].map(node=><article key={node.key}><b>{node.key}</b><label>Household evidence<select value={facts[node.key]||'Unknown'} onChange={event=>setFacts({...facts,[node.key]:event.target.value})}>{['Unknown','Available','Blocked'].map(value=><option key={value}>{value}</option>)}</select></label>{'language' in node&&<small>{node.language?'Language support stated':'No language support stated'}</small>}<details><summary>Source field</summary><small>{node.field}</small><p>{node.evidence}</p></details></article>)}</div>
 <label><span><input type="checkbox" checked={language} onChange={event=>setLanguage(event.target.checked)}/> Model English-language barrier (routes without stated language support need English)</span></label>{language&&<label>Household English<select value={facts.English||'Unknown'} onChange={event=>setFacts({...facts,English:event.target.value})}>{['Unknown','Available','Blocked'].map(value=><option key={value}>{value}</option>)}</select></label>}
 <h3>Access result · {result.status}</h3><p>{Object.entries(result.stages).map(([name,value])=>name+' · '+value).join(' / ')}</p><p>First confirmed blocker · {result.first||'Undetermined or none'}. All blocked stages · {result.blockers.join(', ')||'None'}.</p></>}
 </section>
}

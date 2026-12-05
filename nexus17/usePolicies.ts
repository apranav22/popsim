import {useEffect,useState} from 'react'
import snapshot from './directory.json'
import {LANGUAGE_SUPPORT,type Graph} from './policyGraph'

export type Program={id:string,name:string,alias:string,category:string,agency:string,summary:string,updated:string,channels:Record<string,string>,graph:Graph,revision:string,proof:string}
const saved: Omit<Program,'graph'|'revision'|'proof'>[]=snapshot as Omit<Program,'graph'|'revision'|'proof'>[]
const offline:Program[]=saved.map(row=>({...row,proof:'',revision:'snapshot',graph:{op:'all',checks:[],unresolved:true,routes:{op:'any',checks:Object.entries(row.channels).map(([key,evidence])=>({key,field:'snapshot channel',evidence,language:LANGUAGE_SUPPORT.test(evidence)}))}}}))
export function usePolicies(){
 const [programs,setPrograms]=useState(offline),[status,setStatus]=useState('Loading current city records…')
 async function refresh(){
  setStatus('Loading current city records…')
  try{
   const response=await fetch('/api/policies')
   if(!response.ok)throw Error()
   const records:Program[]=await response.json()
   if(!Array.isArray(records)||!records.length)throw Error()
   setPrograms(records);setStatus('Fetched from NYC Open Data')
  }catch{setStatus('Refresh unavailable · showing last loaded directory')}
 }
 useEffect(()=>{void refresh()},[])
 return {programs,status,refresh}
}
